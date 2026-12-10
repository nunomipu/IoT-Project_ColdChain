#ifndef __CONFIG_H__
#define __CONFIG_H__

#include <Arduino.h>

// Local secrets (optional)
#if __has_include("secrets.h")
#include "secrets.h"
#endif

// Node role selection
#if !defined(NODE_ROLE_CHAMBER) && !defined(NODE_ROLE_DOOR) && !defined(NODE_ROLE_YOLOBIT_VIB)
#define NODE_ROLE_DOOR 1
#endif

#if defined(NODE_ROLE_CHAMBER)
#define NODE_ID                 "NODE_CHAMBER"
#define NODE_ROLE_NAME          "NODE_CHAMBER"
#elif defined(NODE_ROLE_YOLOBIT_VIB)
#define NODE_ID                 "NODE_COMPRESSOR"
#define NODE_ROLE_NAME          "NODE_COMPRESSOR"
#else
#define NODE_ID                 "NODE_DOOR"
#define NODE_ROLE_NAME          "NODE_DOOR"
#endif

#define FIRMWARE_TITLE          "yolo_uno_coldchain"
#define FIRMWARE_VERSION        "1.3.0"

// Demo baseline calibration (override with -D ENABLE_BENCHTOP_CALIBRATION=0 for real cold-box)
#ifndef ENABLE_BENCHTOP_CALIBRATION
#define ENABLE_BENCHTOP_CALIBRATION  1
#endif
#ifndef ENABLE_BENCHTOP_LIGHT_CLAMP
#define ENABLE_BENCHTOP_LIGHT_CLAMP  0
#endif
#ifndef COLDROOM_BASELINE_TEMP_C
#define COLDROOM_BASELINE_TEMP_C     3.0f
#endif

// Wi-Fi & ESP-NOW (Channel 1)
#ifndef WIFI_SSID
#define WIFI_SSID               "YOUR_WIFI_SSID"
#endif

#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD           "YOUR_WIFI_PASSWORD"
#endif

#define WIFI_CONNECT_TIMEOUT_MS 4000
#define ESPNOW_WIFI_CHANNEL     1
#define LOCK_ESPNOW_CHANNEL_1   1
#define ESPNOW_PEER_TIMEOUT_MS  12000

#define SOFTAP_SSID             "YoloUNO-ColdChain-AP"
#ifndef SOFTAP_PASSWORD
#define SOFTAP_PASSWORD         "coldchain123"
#endif

// coreiot mqtt & ota settings
#define COREIOT_BROKER          "app.coreiot.io"
#define COREIOT_PORT            1883

#ifndef COREIOT_ACCESS_TOKEN
#define COREIOT_ACCESS_TOKEN    "YOUR_COREIOT_ACCESS_TOKEN"
#endif

#ifndef OTA_FIRMWARE_URL
#define OTA_FIRMWARE_URL        "http://app.coreiot.io/api/v1/YOUR_COREIOT_ACCESS_TOKEN/firmware?title=yolo_uno_coldchain&version=1.3.1"
#endif

// i2c bus (dht20 + 16x2 lcd)
#define I2C_SDA_PIN             11
#define I2C_SCL_PIN             12
#define LCD_I2C_ADDR            33
#define LCD_COLS                16
#define LCD_ROWS                2

// onboard leds
#define LED_PIN                 48
#define NEO_PIN                 45
#define LED_COUNT               1

// Sensors & actuators
#define ULTRASONIC_TRIG_PIN     18  // D9
#define ULTRASONIC_ECHO_PIN     21  // D10
#define LIGHT_SENSOR_PIN        1   // A0
#define PIR_SENSOR_PIN          2   // A1
#define CONDENSATION_PIN        3   // A2
#define FAN_RELAY_PIN           10  // D7
#define DOOR_SERVO_PIN          5   // D2

// Yolo:Bit S3 pins
#define YOLOBIT_I2C_SDA_PIN     11
#define YOLOBIT_I2C_SCL_PIN     12
#define YOLOBIT_BTN_A_PIN       47
#define YOLOBIT_BTN_B_PIN       0
#define YOLOBIT_BOOT_PIN        0
#define YOLOBIT_LED_PIN         45
#define YOLOBIT_LED_COUNT       25

// telemetry & door ajar thresholds
#define TELEMETRY_INTERVAL_MS         2000
#define DOOR_AJAR_TIMEOUT_MS          15000UL  // 15s open with PIR=0 -> ALARM_DOOR_AJAR_LEAK
#define DOOR_MAX_LOADING_TIMEOUT_MS   30000UL  // 30s open even with PIR=1 -> ALARM_DOOR_AJAR_LEAK

#endif // __CONFIG_H__
