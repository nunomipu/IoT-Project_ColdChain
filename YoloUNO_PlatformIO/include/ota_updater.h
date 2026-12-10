#ifndef __OTA_UPDATER_H__
#define __OTA_UPDATER_H__

// CoreIOT OTA updater

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_wifi.h>
#include <esp_system.h>
#include <HTTPClient.h>
#include <HTTPUpdate.h>
#include <Update.h>
#include <memory>
#include "config.h"
#include "espnow_comm.h"

static inline const char* ota_reset_reason_str() {
    switch (esp_reset_reason()) {
        case ESP_RST_POWERON:  return "POWERON";
        case ESP_RST_SW:       return "SW_REBOOT";
        case ESP_RST_PANIC:    return "PANIC";
        case ESP_RST_INT_WDT:  return "INT_WDT";
        case ESP_RST_TASK_WDT: return "TASK_WDT";
        case ESP_RST_WDT:      return "WDT";
        case ESP_RST_BROWNOUT: return "BROWNOUT";
        default:               return "OTHER";
    }
}

static inline void log_ota_boot_status() {
    Serial.print("[OTA] Current Firmware: ");
    Serial.print(FIRMWARE_TITLE);
    Serial.print(" v");
    Serial.print(FIRMWARE_VERSION);
    Serial.print(" | Reset=");
    Serial.print(ota_reset_reason_str());
    Serial.println(" | CoreIOT HTTP/HTTPS OTA Updater Ready (/api/v1/<TOKEN>/firmware)");
    Serial.flush();
}

static inline void restore_espnow_channel_1() {
    WiFi.disconnect(false);
    delay(80);
    setCpuFrequencyMhz(240);
    WiFi.mode(WIFI_AP_STA);
    WiFi.setSleep(false);
    WiFi.setTxPower(WIFI_POWER_11dBm);
    WiFi.softAP(SOFTAP_SSID, SOFTAP_PASSWORD, ESPNOW_WIFI_CHANNEL);
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(ESPNOW_WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);
    esp_now_deinit();
    init_espnow_comm(false);
    Serial.printf("[OTA] Restored radio & ESP-NOW to Wi-Fi Channel %d.\n",
                  ESPNOW_WIFI_CHANNEL);
    Serial.flush();
}

static inline int run_chunked_ota_download(const String& url) {
    // Declare clients BEFORE HTTPClient so HTTPClient is destroyed first (avoids dangling client pointer)
    std::unique_ptr<WiFiClientSecure> secureClient;
    std::unique_ptr<WiFiClient> plainClient;
    HTTPClient http;

    http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);
    http.setConnectTimeout(12000);
    http.setTimeout(15000);

    bool begun = false;
    if (url.startsWith("https://")) {
        secureClient.reset(new WiFiClientSecure());
        secureClient->setInsecure();
        secureClient->setTimeout(15000);
        begun = http.begin(*secureClient, url);
    } else {
        plainClient.reset(new WiFiClient());
        plainClient->setTimeout(15000);
        begun = http.begin(*plainClient, url);
    }
    if (!begun) {
        Serial.println("[OTA] HTTP begin() failed.");
        Serial.flush();
        return -1;
    }

    int httpCode = http.GET();
    if (httpCode != HTTP_CODE_OK) {
        Serial.printf("[OTA] HTTP error: %d (%s)\n", httpCode, http.errorToString(httpCode).c_str());
        Serial.flush();
        http.end();
        return httpCode;
    }

    int contentLen = http.getSize();
    Serial.printf("[OTA] HTTP 200 OK | Firmware size=%d bytes | Starting low-power flash...\n", contentLen);
    Serial.flush();
    delay(40);

    size_t updateSize = (contentLen > 0) ? static_cast<size_t>(contentLen) : UPDATE_SIZE_UNKNOWN;
    if (!Update.begin(updateSize)) {
        Serial.printf("[OTA] Update.begin() failed: %s\n", Update.errorString());
        Serial.flush();
        http.end();
        return -2;
    }

    WiFiClient* stream = http.getStreamPtr();
    static uint8_t buf[1024];
    size_t written = 0;
    int lastPct = -1;
    uint32_t lastDataMs = millis();

    while (http.connected() && (contentLen <= 0 || written < static_cast<size_t>(contentLen))) {
        size_t avail = stream->available();
        if (avail > 0) {
            size_t toRead = (avail > sizeof(buf)) ? sizeof(buf) : avail;
            int n = stream->readBytes(buf, toRead);
            if (n > 0) {
                size_t w = Update.write(buf, static_cast<size_t>(n));
                if (w != static_cast<size_t>(n)) {
                    Serial.printf("[OTA] Flash write mismatch at %lu bytes: %s\n",
                                  static_cast<unsigned long>(written), Update.errorString());
                    Serial.flush();
                    Update.abort();
                    http.end();
                    return -3;
                }
                written += w;
                lastDataMs = millis();
                if (contentLen > 0) {
                    int pct = static_cast<int>((written * 100ULL) / static_cast<size_t>(contentLen));
                    if (pct >= lastPct + 25 || pct == 100) {
                        lastPct = (pct / 25) * 25;
                        Serial.printf("[OTA] Progress: %d%% (%lu / %d bytes)\n",
                                      pct, static_cast<unsigned long>(written), contentLen);
                        Serial.flush();
                    }
                }
                // Pace flash writes to reduce peak USB current draw on ESP32-S3
                delay(2);
            }
        } else {
            if (millis() - lastDataMs > 12000) {
                Serial.printf("[OTA] Stream stalled at %lu bytes.\n", static_cast<unsigned long>(written));
                Serial.flush();
                Update.abort();
                http.end();
                return -4;
            }
            delay(5);
        }
    }

    http.end();
    if (!Update.end(true)) {
        Serial.printf("[OTA] Update.end() failed: %s\n", Update.errorString());
        Serial.flush();
        return -5;
    }
    return 200;
}

static inline bool trigger_coreiot_ota_update(const char* firmware_url = OTA_FIRMWARE_URL) {
    Serial.println("[OTA] Checking firmware update from CoreIOT OTA endpoint...");
    Serial.flush();
    delay(50);

    bool switched_from_espnow = false;
    if (WiFi.status() != WL_CONNECTED) {
        switched_from_espnow = true;
        Serial.printf("[OTA] Switching radio from ESP-NOW to Wi-Fi STA (SSID=%s, CPU=80MHz, TX=7dBm)...\n", WIFI_SSID);
        Serial.flush();
        delay(50);

        esp_now_deinit();
        WiFi.softAPdisconnect(true);
        delay(120);
        setCpuFrequencyMhz(80);
        WiFi.mode(WIFI_STA);
        WiFi.setSleep(false);
        WiFi.setTxPower(WIFI_POWER_7dBm);
        delay(120);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        uint32_t t0 = millis();
        while (WiFi.status() != WL_CONNECTED && (millis() - t0) < (WIFI_CONNECT_TIMEOUT_MS * 3)) {
            delay(200);
        }
        if (WiFi.status() != WL_CONNECTED) {
            Serial.println("[OTA] Wi-Fi STA connection timed out; restoring Channel-1 ESP-NOW.");
            Serial.flush();
            restore_espnow_channel_1();
            return false;
        }
        Serial.printf("[OTA] Connected to Wi-Fi STA (Ch %d, IP %s, Heap %lu)\n",
                      static_cast<int>(WiFi.channel()),
                      WiFi.localIP().toString().c_str(),
                      static_cast<unsigned long>(ESP.getFreeHeap()));
        Serial.flush();
        delay(80);
    }

    String target_url(firmware_url);
    Serial.printf("[OTA] Downloading: %s\n", target_url.c_str());
    Serial.flush();
    delay(50);
    int code = run_chunked_ota_download(target_url);

    // automatic https fallback if http:// endpoint fails or rejects plain http
    if (code != 200 && target_url.startsWith("http://")) {
        String https_url = "https://" + target_url.substring(7);
        Serial.println("[OTA] Plain HTTP did not succeed; retrying over HTTPS...");
        Serial.flush();
        code = run_chunked_ota_download(https_url);
    }

    if (code == 200) {
        Serial.println("[OTA] Firmware update successful! Rebooting into Channel-1 ESP-NOW...");
        Serial.flush();
        delay(300);
        ESP.restart();
        return true;
    }

    if (switched_from_espnow) {
        restore_espnow_channel_1();
    }
    return false;
}

#endif // __OTA_UPDATER_H__
