// Wakes up on a timer or a button, downloads a pre-rendered frame, draws it, and goes back to deep sleep.
// The last frame of each screen stays in flash, so a button press can show it before the download.
#include <Arduino.h>
#include <HTTPClient.h>
#include <LittleFS.h>
#include <TFT_eSPI.h>
#include <WiFi.h>
#include <driver/gpio.h>
#include <driver/rtc_io.h>
#include <esp_sleep.h>
#include <esp_timer.h>
#include <soc/rtc.h>
#include <soc/rtc_cntl_reg.h>
#include <soc/rtc_io_reg.h>
#include <soc/timer_group_reg.h>

#include <atomic>

#include "config.h"

constexpr int FRAME_BYTES = 800 * 480 / 8;
constexpr int SCREEN_COUNT = 4; // must match SCREENS in server.py
constexpr int WEATHER_SCREEN = 0;
constexpr time_t WEATHER_MAX_AGE_SECS = 600; // don't show older readings before the download
constexpr uint32_t DEFAULT_SLEEP_SECS = 600;
constexpr uint32_t MIN_SLEEP_SECS = 60;
constexpr uint32_t MAX_SLEEP_SECS = 24 * 60 * 60;
constexpr uint64_t MAX_AWAKE_SECS = 45; // per refresh
constexpr uint32_t DEBOUNCE_MS = 30;
constexpr int BOOT_AFTER_MS = 450;  // the chip starts this long after the last press
constexpr int MAX_STUB_MS = 2000;
constexpr uint32_t WATCHDOG_KEY = 0x50D83AA1; // unlocks both watchdogs
constexpr uint32_t NEXT_PRESS_MS = 500; // wait this long for another press before loading a screen
constexpr gpio_num_t PANEL_POWER = static_cast<gpio_num_t>(TFT_ENABLE);

// The board has a pull-up resistor on each button, so a pressed button reads low.
constexpr int BUTTON_COUNT = 3;
RTC_DATA_ATTR int buttonPins[BUTTON_COUNT] = {2, 3, 5}; // previous screen, next screen, next photo
enum { PREVIOUS, NEXT, ITEM };

struct Button {
  std::atomic<int> presses; // not handled yet
  volatile uint32_t lastEdgeMs;
};
static Button buttons[BUTTON_COUNT];

// Written by the wake stub.
RTC_DATA_ATTR int stubPresses[BUTTON_COUNT];
RTC_DATA_ATTR bool stubHeld[BUTTON_COUNT];
RTC_DATA_ATTR int stubChangedMs[BUTTON_COUNT];

// RTC memory survives deep sleep. A reset clears it, which forces a full scan and a redraw.
RTC_DATA_ATTR uint8_t apBssid[6];
RTC_DATA_ATTR int32_t apChannel = 0; // 0 = no access point cached
RTC_DATA_ATTR char lastModified[40]; // of the frame on the panel, empty if the panel shows another screen
RTC_DATA_ATTR int screen = 0;
RTC_DATA_ATTR int items[SCREEN_COUNT]; // the server wraps these around
RTC_DATA_ATTR time_t weatherCheckedAt = 0; // seconds since the last reset, 0 = never

static uint32_t sleepSecs = DEFAULT_SLEEP_SECS;
static EPaper epaper;

// The chip runs this right after a wake-up. Booting takes a few hundred ms, and a quick second press would get lost.
// Flash isn't available here, so everything must be in RTC memory or ROM.
void RTC_IRAM_ATTR esp_wake_deep_sleep() {
  esp_default_wake_deep_sleep();
  const bool byButton = REG_GET_FIELD(RTC_CNTL_SLP_WAKEUP_CAUSE_REG, RTC_CNTL_WAKEUP_CAUSE) & RTC_EXT1_TRIG_EN;
  const uint32_t wokenBy = REG_GET_FIELD(RTC_CNTL_EXT_WAKEUP1_STATUS_REG, RTC_CNTL_EXT_WAKEUP1_STATUS);
  for (int i = 0; i < BUTTON_COUNT; i++) {
    stubHeld[i] = byButton && (wokenBy >> buttonPins[i] & 1);
    stubPresses[i] = stubHeld[i];
    stubChangedMs[i] = 0;
  }
  if (!byButton) return;

  int quietMs = 0;
  for (int ms = 0; ms < MAX_STUB_MS && quietMs < BOOT_AFTER_MS; ms++) {
    ets_delay_us(1000);
    REG_WRITE(TIMG_WDTWPROTECT_REG(0), WATCHDOG_KEY);
    REG_WRITE(TIMG_WDTFEED_REG(0), 1);
    REG_WRITE(RTC_CNTL_WDTWPROTECT_REG, WATCHDOG_KEY);
    REG_SET_BIT(RTC_CNTL_WDTFEED_REG, RTC_CNTL_WDT_FEED);

    quietMs++;
    const uint32_t levels = REG_GET_FIELD(RTC_GPIO_IN_REG, RTC_GPIO_IN_NEXT);
    for (int i = 0; i < BUTTON_COUNT; i++) {
      const bool held = !(levels >> buttonPins[i] & 1);
      stubChangedMs[i] = held == stubHeld[i] ? 0 : stubChangedMs[i] + 1;
      if (stubChangedMs[i] >= 5) { // the contacts bounce
        stubHeld[i] = held;
        stubPresses[i] += held;
      }
      if (stubHeld[i]) quietMs = 0;
    }
  }

  // From here until the app runs, the hardware remembers a falling edge on each pin.
  for (int i = 0; i < BUTTON_COUNT; i++) {
    REG_SET_FIELD(RTC_GPIO_PIN0_REG + 4 * buttonPins[i], RTC_GPIO_PIN0_INT_TYPE, GPIO_INTR_NEGEDGE);
  }
  REG_WRITE(RTC_GPIO_STATUS_W1TC_REG, RTC_GPIO_STATUS_INT_W1TC_M);
}

static void ARDUINO_ISR_ATTR onButtonEdge(void *arg) {
  const int i = reinterpret_cast<intptr_t>(arg);
  const uint32_t now = millis();
  // The contacts bounce on press and release, so only an edge after a quiet time counts.
  if (digitalRead(buttonPins[i]) == LOW && now - buttons[i].lastEdgeMs > DEBOUNCE_MS) buttons[i].presses++;
  buttons[i].lastEdgeMs = now;
}

static void startButtons() {
  const bool byButton = esp_sleep_get_wakeup_cause() == ESP_SLEEP_WAKEUP_EXT1;
  // Read this for all pins first, because pinMode() turns off the clock of these registers.
  const uint32_t bootEdges = REG_GET_FIELD(RTC_GPIO_STATUS_REG, RTC_GPIO_STATUS_INT);
  for (int i = 0; i < BUTTON_COUNT; i++) {
    const int pin = buttonPins[i];
    rtc_gpio_hold_dis(static_cast<gpio_num_t>(pin));
    pinMode(pin, INPUT);
    buttons[i].lastEdgeMs = millis() - NEXT_PRESS_MS; // the wake stub already waited for more presses
    if (byButton) {
      const bool duringBoot = (bootEdges >> pin & 1) || (digitalRead(pin) == LOW && !stubHeld[i]);
      buttons[i].presses = stubPresses[i] + duringBoot;
      if (duringBoot) buttons[i].lastEdgeMs = millis();
    }
    attachInterruptArg(pin, onButtonEdge, reinterpret_cast<void *>(i), CHANGE);
  }
}

static bool hasPresses() {
  for (const Button &button : buttons) {
    if (button.presses != 0) return true;
  }
  return false;
}

static void waitForLastPress() {
  for (const Button &button : buttons) {
    while (millis() - button.lastEdgeMs < NEXT_PRESS_MS) delay(10);
  }
}

static void applyPresses() {
  const int steps = buttons[NEXT].presses.exchange(0) - buttons[PREVIOUS].presses.exchange(0);
  if (steps % SCREEN_COUNT != 0) lastModified[0] = '\0';
  screen = ((screen + steps) % SCREEN_COUNT + SCREEN_COUNT) % SCREEN_COUNT;
  items[screen] += buttons[ITEM].presses.exchange(0);
}

static void enableButtonWakeup() {
  uint64_t released = 0;
  for (const int pin : buttonPins) {
    // Skip a button that is held down, otherwise it would wake the board all the time.
    if (digitalRead(pin) == HIGH) {
      released |= BIT64(pin);
    } else {
      sleepSecs = min(sleepSecs, DEFAULT_SLEEP_SECS); // it works again after the next wake-up
    }
  }
  if (released != 0) esp_sleep_enable_ext1_wakeup(released, ESP_EXT1_WAKEUP_ANY_LOW);
  esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON); // the wake stub reads the pins
}

static void goToSleep() {
  // Hold the panel's power switch off, otherwise the pin floats during deep sleep.
  pinMode(PANEL_POWER, OUTPUT);
  digitalWrite(PANEL_POWER, LOW);
  gpio_hold_en(PANEL_POWER);
  gpio_deep_sleep_hold_en();
  enableButtonWakeup();
  esp_deep_sleep(sleepSecs * 1000000ULL);
}

static bool waitForWifi(uint32_t timeoutMs) {
  const uint32_t start = millis();
  while (WiFi.status() != WL_CONNECTED) {
    if (millis() - start > timeoutMs) return false;
    delay(10);
  }
  return true;
}

static bool connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return true;

  IPAddress ip, netmask;
  if (!ip.fromString(STATIC_IP) || !netmask.fromString(NETMASK)) {
    Serial.println("Invalid IP address in config.h");
    return false;
  }
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.config(ip, IPAddress(0, 0, 0, 0), netmask); // no gateway: LAN only

  if (apChannel != 0) {
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD, apChannel, apBssid);
    if (waitForWifi(3000)) return true;
    apChannel = 0;
    WiFi.disconnect();
  }

  // Scan all channels so the strongest access point gets cached, not the first one found.
  WiFi.setScanMethod(WIFI_ALL_CHANNEL_SCAN);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  if (!waitForWifi(15000)) {
    Serial.println("WiFi connection failed");
    return false;
  }
  memcpy(apBssid, WiFi.BSSID(), sizeof(apBssid));
  apChannel = WiFi.channel();
  return true;
}

struct SavedFrame {
  char modified[sizeof(lastModified)];
  int item;
};

static String framePath() { return "/" + String(screen); }

// Returns true if the saved frame of the current screen is in the panel buffer.
static bool loadFrame(String &modified) {
  if (!LittleFS.begin(true)) return false;
  File file = LittleFS.open(framePath(), "r");
  SavedFrame saved;
  if (!file || file.size() != sizeof(saved) + FRAME_BYTES) return false;
  if (file.read(reinterpret_cast<uint8_t *>(&saved), sizeof(saved)) != sizeof(saved)) return false;
  if (saved.item != items[screen]) return false;
  saved.modified[sizeof(saved.modified) - 1] = '\0';
  modified = saved.modified;
  return file.read(static_cast<uint8_t *>(epaper.getPointer()), FRAME_BYTES) == FRAME_BYTES;
}

static void saveFrame() {
  SavedFrame saved = {};
  strlcpy(saved.modified, lastModified, sizeof(saved.modified));
  saved.item = items[screen];
  if (!LittleFS.begin(true)) return;
  File file = LittleFS.open(framePath(), "w");
  if (!file) return;
  // loadFrame() ignores an incomplete file.
  file.write(reinterpret_cast<const uint8_t *>(&saved), sizeof(saved));
  file.write(static_cast<const uint8_t *>(epaper.getPointer()), FRAME_BYTES);
}

static void drawFrame(const String &modified) {
  static bool started = false;
  if (!started) epaper.begin();
  started = true;
  epaper.update();
  strlcpy(lastModified, modified.c_str(), sizeof(lastModified));
}

// Returns true if a new, complete frame is in the panel buffer. An error message from the server isn't worth saving.
static bool fetchFrame(String &modified, bool pressed, bool &isError) {
  const char *headers[] = {"Last-Modified", "X-Sleep-Seconds"};
  HTTPClient http;
  http.setConnectTimeout(3000);
  http.setTimeout(15000); // the server may have to wait for up to 4 API responses
  http.collectHeaders(headers, 2);
  char url[160];
  snprintf(url, sizeof(url), "%s?screen=%d&item=%d", FRAME_URL, screen, items[screen]);
  http.begin(url);
  if (lastModified[0] != '\0') http.addHeader("If-Modified-Since", lastModified);

  int status = http.GET();
  // Someone is waiting after a button press or a reset, so don't give up after one failed connection.
  for (int retry = 0; retry < 2 && status < 0 && (pressed || lastModified[0] == '\0'); retry++) {
    Serial.printf("HTTP %d, trying again\n", status);
    delay(300);
    status = http.GET();
  }
  const long requested = http.header("X-Sleep-Seconds").toInt();
  isError = requested == 0;
  if (requested >= MIN_SLEEP_SECS && requested <= MAX_SLEEP_SECS) sleepSecs = requested;
  if (screen == WEATHER_SCREEN && !isError) weatherCheckedAt = time(nullptr);

  Serial.printf("Screen %d, item %d: HTTP %d, %d bytes\n", screen, items[screen], status, http.getSize());
  if (status != HTTP_CODE_OK || http.getSize() != FRAME_BYTES) return false;

  modified = http.header("Last-Modified");
  const size_t received = http.getStream().readBytes(static_cast<uint8_t *>(epaper.getPointer()), FRAME_BYTES);
  return received == FRAME_BYTES;
}

static void refresh() {
  sleepSecs = DEFAULT_SLEEP_SECS;
  const bool pressed = hasPresses();
  if (pressed) waitForLastPress();
  applyPresses();

  String modified;
  const bool outdated = screen == WEATHER_SCREEN &&
                        (weatherCheckedAt == 0 || time(nullptr) - weatherCheckedAt > WEATHER_MAX_AGE_SECS);
  if (lastModified[0] == '\0' && !outdated && loadFrame(modified)) {
    Serial.printf("Screen %d from flash after %lu ms\n", screen, millis());
    drawFrame(modified);
    if (hasPresses()) return;
  }

  bool isError = false;
  const bool hasNewFrame = connectWifi() && fetchFrame(modified, pressed, isError);
  if (hasPresses()) return; // drawing takes seconds, so skip this screen
  WiFi.mode(WIFI_OFF);

  if (hasNewFrame) {
    drawFrame(modified);
    if (!isError) saveFrame();
  } else if (lastModified[0] == '\0' && loadFrame(modified)) {
    drawFrame(modified); // better outdated than the wrong screen
  }
}

// Skips the test of the whole PSRAM, which delays every start.
bool testSPIRAM() { return true; }

void setup() {
  startButtons(); // first, so that quick presses count
  gpio_deep_sleep_hold_dis();
  gpio_hold_dis(PANEL_POWER);

  Serial.begin(115200);
  Serial.printf("Presses at start: previous %d, next %d, photo %d\n", buttons[PREVIOUS].presses.load(),
                buttons[NEXT].presses.load(), buttons[ITEM].presses.load());

  // Backstop: the panel driver waits for BUSY without a timeout, which would drain the battery.
  esp_timer_handle_t backstop;
  esp_timer_create_args_t args = {};
  args.callback = [](void *) { goToSleep(); };
  ESP_ERROR_CHECK(esp_timer_create(&args, &backstop));

  do {
    esp_timer_stop(backstop); // fails on the first pass, because it isn't running yet
    ESP_ERROR_CHECK(esp_timer_start_once(backstop, MAX_AWAKE_SECS * 1000000ULL));
    refresh();
    Serial.printf("Awake for %lu ms, sleeping for %lu s\n", millis(), static_cast<unsigned long>(sleepSecs));
    delay(50); // let USB send the last line
  } while (hasPresses());
  goToSleep();
}

void loop() {}
