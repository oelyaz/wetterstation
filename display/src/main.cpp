// Wakes up on a timer or a button, downloads a pre-rendered frame, draws it, and goes back to deep sleep.
#include <Arduino.h>
#include <HTTPClient.h>
#include <TFT_eSPI.h>
#include <WiFi.h>
#include <driver/gpio.h>
#include <driver/rtc_io.h>
#include <esp_sleep.h>
#include <esp_timer.h>

#include "config.h"

constexpr int FRAME_BYTES = 800 * 480 / 8;
constexpr uint32_t DEFAULT_SLEEP_SECS = 600;
constexpr uint32_t MIN_SLEEP_SECS = 60;
constexpr uint32_t MAX_SLEEP_SECS = 24 * 60 * 60;
constexpr uint64_t MAX_AWAKE_SECS = 45;
constexpr gpio_num_t PANEL_POWER = static_cast<gpio_num_t>(TFT_ENABLE);

// The board has a pull-up resistor on each button, so a pressed button reads low.
constexpr gpio_num_t BUTTON_PREVIOUS = GPIO_NUM_2; // previous screen
constexpr gpio_num_t BUTTON_NEXT = GPIO_NUM_3;     // next screen
constexpr gpio_num_t BUTTON_ITEM = GPIO_NUM_5;     // next photo

// RTC memory survives deep sleep. A reset clears it, which forces a full scan and a redraw.
RTC_DATA_ATTR uint8_t apBssid[6];
RTC_DATA_ATTR int32_t apChannel = 0; // 0 = no access point cached
RTC_DATA_ATTR char lastModified[40];
RTC_DATA_ATTR int screen = 0; // the server wraps both numbers around
RTC_DATA_ATTR int item = 0;

static uint32_t sleepSecs = DEFAULT_SLEEP_SECS;
static EPaper epaper;

static void handleButtons() {
  const uint64_t pressed = esp_sleep_get_ext1_wakeup_status(); // 0 after a timer wake-up
  if (pressed & BIT64(BUTTON_PREVIOUS)) screen--;
  if (pressed & BIT64(BUTTON_NEXT)) screen++;
  if (pressed & BIT64(BUTTON_ITEM)) item++;
  // The new screen can be older than the one on the panel, so request it without a date.
  if (pressed & (BIT64(BUTTON_PREVIOUS) | BIT64(BUTTON_NEXT))) lastModified[0] = '\0';
}

static void enableButtonWakeup() {
  uint64_t released = 0;
  for (const gpio_num_t button : {BUTTON_PREVIOUS, BUTTON_NEXT, BUTTON_ITEM}) {
    rtc_gpio_hold_dis(button); // deep sleep latches the pin
    pinMode(button, INPUT);
    // Skip a button that is stuck, otherwise it would wake the board all the time.
    if (digitalRead(button) == HIGH) released |= BIT64(button);
  }
  if (released != 0) esp_sleep_enable_ext1_wakeup(released, ESP_EXT1_WAKEUP_ANY_LOW);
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

// Returns true if a new, complete frame is in the panel buffer.
static bool fetchFrame(String &modified) {
  const char *headers[] = {"Last-Modified", "X-Sleep-Seconds"};
  HTTPClient http;
  http.setConnectTimeout(3000);
  http.setTimeout(15000); // the server may have to wait for up to 4 API responses
  http.collectHeaders(headers, 2);
  char url[160];
  snprintf(url, sizeof(url), "%s?screen=%d&item=%d", FRAME_URL, screen, item);
  http.begin(url);
  if (lastModified[0] != '\0') http.addHeader("If-Modified-Since", lastModified);

  const int status = http.GET();
  const long requested = http.header("X-Sleep-Seconds").toInt();
  if (requested >= MIN_SLEEP_SECS && requested <= MAX_SLEEP_SECS) sleepSecs = requested;

  Serial.printf("Screen %d, item %d: HTTP %d, %d bytes\n", screen, item, status, http.getSize());
  if (status != HTTP_CODE_OK || http.getSize() != FRAME_BYTES) return false;

  modified = http.header("Last-Modified");
  const size_t received = http.getStream().readBytes(static_cast<uint8_t *>(epaper.getPointer()), FRAME_BYTES);
  return received == FRAME_BYTES;
}

void setup() {
  gpio_deep_sleep_hold_dis();
  gpio_hold_dis(PANEL_POWER);

  Serial.begin(115200);
  handleButtons();

  // Backstop: the panel driver waits for BUSY without a timeout, which would drain the battery.
  esp_timer_handle_t backstop;
  esp_timer_create_args_t args = {};
  args.callback = [](void *) { goToSleep(); };
  ESP_ERROR_CHECK(esp_timer_create(&args, &backstop));
  ESP_ERROR_CHECK(esp_timer_start_once(backstop, MAX_AWAKE_SECS * 1000000ULL));

  String modified;
  const bool hasNewFrame = connectWifi() && fetchFrame(modified);
  WiFi.mode(WIFI_OFF);

  if (hasNewFrame) {
    epaper.begin();
    epaper.update();
    strlcpy(lastModified, modified.c_str(), sizeof(lastModified));
  }

  Serial.printf("Awake for %lu ms, sleeping for %lu s\n", millis(), static_cast<unsigned long>(sleepSecs));
  delay(50); // let USB send the last line
  goToSleep();
}

void loop() {}
