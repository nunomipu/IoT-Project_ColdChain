#ifndef __OTA_UPDATER_H__
#define __OTA_UPDATER_H__

// CoreIOT OTA updater

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <esp_wifi.h>
#include <HTTPClient.h>
#include <HTTPUpdate.h>
#include <Update.h>
#include "config.h"
#include "espnow_comm.h"

static inline void log_ota_boot_status() {
    Serial.print("[OTA] Current Firmware: ");
    Serial.print(FIRMWARE_TITLE);
    Serial.print(" v");
    Serial.print(FIRMWARE_VERSION);
    Serial.println(" | CoreIOT HTTP/HTTPS OTA Updater Ready (/api/v1/<TOKEN>/firmware)");
}

static inline void restore_espnow_channel_1() {
    WiFi.disconnect(false);
    WiFi.mode(WIFI_AP_STA);
    WiFi.setTxPower(WIFI_POWER_11dBm);
    WiFi.softAP(SOFTAP_SSID, SOFTAP_PASSWORD, ESPNOW_WIFI_CHANNEL);
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(ESPNOW_WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);
    esp_now_deinit();
    init_espnow_comm(false);
    Serial.printf("[OTA] Restored radio & ESP-NOW to Wi-Fi Channel %d.\n",
                  ESPNOW_WIFI_CHANNEL);
}

static inline t_httpUpdate_return run_http_or_https_ota(const String& url) {
    httpUpdate.rebootOnUpdate(false);
    httpUpdate.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);
    if (url.startsWith("https://")) {
        WiFiClientSecure secureClient;
        secureClient.setInsecure();
        return httpUpdate.update(secureClient, url, FIRMWARE_VERSION);
    }
    WiFiClient plainClient;
    return httpUpdate.update(plainClient, url, FIRMWARE_VERSION);
}

static inline bool trigger_coreiot_ota_update(const char* firmware_url = OTA_FIRMWARE_URL) {
    Serial.println("[OTA] Checking firmware update from CoreIOT OTA endpoint...");

    bool switched_from_espnow = false;
    if (WiFi.status() != WL_CONNECTED) {
        switched_from_espnow = true;
        Serial.println("[OTA] Temporarily switching radio from Channel-1 ESP-NOW to WIFI_STA for OTA download...");
        WiFi.mode(WIFI_STA);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        uint32_t t0 = millis();
        while (WiFi.status() != WL_CONNECTED && (millis() - t0) < (WIFI_CONNECT_TIMEOUT_MS * 2)) {
            delay(200);
        }
        if (WiFi.status() != WL_CONNECTED) {
            Serial.println("[OTA] Wi-Fi STA connection timed out; restoring Channel-1 ESP-NOW.");
            restore_espnow_channel_1();
            return false;
        }
        Serial.printf("[OTA] Connected to Wi-Fi STA (Ch %d, IP %s)\n",
                      static_cast<int>(WiFi.channel()),
                      WiFi.localIP().toString().c_str());
    }

    String target_url(firmware_url);
    t_httpUpdate_return ret = run_http_or_https_ota(target_url);

    // automatic https fallback if http:// endpoint redirects or rejects plain http
    if (ret == HTTP_UPDATE_FAILED && target_url.startsWith("http://")) {
        String https_url = "https://" + target_url.substring(7);
        Serial.println("[OTA] Plain HTTP failed; retrying over HTTPS...");
        ret = run_http_or_https_ota(https_url);
    }

    switch (ret) {
        case HTTP_UPDATE_FAILED:
            Serial.printf("[OTA] Update failed (%d): %s\n",
                          httpUpdate.getLastError(),
                          httpUpdate.getLastErrorString().c_str());
            if (switched_from_espnow) {
                restore_espnow_channel_1();
            }
            return false;
        case HTTP_UPDATE_NO_UPDATES:
            Serial.println("[OTA] Device already running latest firmware.");
            if (switched_from_espnow) {
                restore_espnow_channel_1();
            }
            return true;
        case HTTP_UPDATE_OK:
            Serial.println("[OTA] Firmware update successful! Rebooting into Channel-1 ESP-NOW...");
            ESP.restart();
            return true;
    }
    if (switched_from_espnow) {
        restore_espnow_channel_1();
    }
    return false;
}

#endif // __OTA_UPDATER_H__
