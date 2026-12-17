// Wakes up, downloads a pre-rendered frame, draws it, and goes back to deep sleep.
#include <Arduino.h>
#include <HTTPClient.h>
#include <TFT_eSPI.h>
#include <WiFi.h>
#include <driver/gpio.h>
#include <esp_sleep.h>
#include <esp_timer.h>

#include "config.h"

constexpr int FRAME_BYTES = 800 * 480 / 8;
constexpr uint32_t DEFAULT_SLEEP_SECS = 600;
constexpr uint32_t MIN_SLEEP_SECS = 60;
constexpr uint32_t MAX_SLEEP_SECS = 24 * 60 * 60;
constexpr uint64_t MAX_AWAKE_SECS = 45;
constexpr gpio_num_t PANEL_POWER = static_cast<gpio_num_t>(TFT_ENABLE);

// RTC memory survives deep sleep. A reset clears it, which forces a full scan and a redraw.
RTC_DATA_ATTR uint8_t apBssid[6];
RTC_DATA_ATTR int32_t apChannel = 0; // 0 = no access point cached
RTC_DATA_ATTR char lastModified[40];

static uint32_t sleepSecs = DEFAULT_SLEEP_SECS;
static EPaper epaper;

static void goToSleep() {
  // Hold the panel's power switch off, otherwise the pin floats during deep sleep.
  pinMode(PANEL_POWER, OUTPUT);
  digitalWrite(PANEL_POWER, LOW);
  gpio_hold_en(PANEL_POWER);
  gpio_deep_sleep_hold_en();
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
  IPAddress ip, gateway, netmask;
  if (!ip.fromString(STATIC_IP) || !gateway.fromString(GATEWAY_IP) || !netmask.fromString(NETMASK)) {
    Serial.println("Invalid IP address in config.h");
    return false;
  }
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.config(ip, gateway, netmask);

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
  http.setTimeout(5000);
  http.collectHeaders(headers, 2);
  http.begin(FRAME_URL);
  if (lastModified[0] != '\0') http.addHeader("If-Modified-Since", lastModified);

  const int status = http.GET();
  const long requested = http.header("X-Sleep-Seconds").toInt();
  if (requested >= MIN_SLEEP_SECS && requested <= MAX_SLEEP_SECS) sleepSecs = requested;

  Serial.printf("HTTP %d, %d bytes\n", status, http.getSize());
  if (status != HTTP_CODE_OK || http.getSize() != FRAME_BYTES) return false;

  modified = http.header("Last-Modified");
  const size_t received = http.getStream().readBytes(static_cast<uint8_t *>(epaper.getPointer()), FRAME_BYTES);
  return received == FRAME_BYTES;
}

void setup() {
  gpio_deep_sleep_hold_dis();
  gpio_hold_dis(PANEL_POWER);

  Serial.begin(115200);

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
