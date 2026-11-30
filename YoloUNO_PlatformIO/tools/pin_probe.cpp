#include <Arduino.h>
#include <Wire.h>
#include <math.h>
#include <Adafruit_NeoPixel.h>

// Hardware pin & I2C probe tool

#if defined(PROBE_YOLOBIT) || !defined(CONFIG_IDF_TARGET_ESP32S3)
#define PROBE_BOARD_NAME "OhStem Yolo:Bit S3 (ESP32-S3)"
static int g_probe_sda = 11;
static int g_probe_scl = 12;
#define PROBE_SDA_PIN    g_probe_sda
#define PROBE_SCL_PIN    g_probe_scl
#define PROBE_NEO_PIN    45
#define PROBE_NEO_COUNT  25
static const int CANDIDATE_BTNS[] = {0, 47, 14, 27, 35, 38};
static const int NUM_CANDIDATE_BTNS = sizeof(CANDIDATE_BTNS) / sizeof(CANDIDATE_BTNS[0]);
static int g_btn_prev[NUM_CANDIDATE_BTNS];
struct I2CPair { int sda; int scl; };
static const I2CPair YOLOBIT_I2C_CANDIDATES[] = {{11, 12}, {21, 22}, {4, 5}, {8, 9}};
#else
#define PROBE_BOARD_NAME "YoloUNO (ESP32-S3)"
#define PROBE_SDA_PIN    11
#define PROBE_SCL_PIN    12
#define PROBE_NEO_PIN    45
#define PROBE_NEO_COUNT  1
#define PROBE_LED_PIN    48
#define PROBE_TRIG_PIN   18
#define PROBE_ECHO_PIN   21
#define PROBE_LIGHT_PIN  1
#define PROBE_PIR_PIN    2
#define PROBE_COND_PIN   3
#endif

static Adafruit_NeoPixel g_strip(PROBE_NEO_COUNT, PROBE_NEO_PIN, NEO_GRB + NEO_KHZ800);
static bool g_has_lis3dh = false;
static bool g_has_msa301 = false;
static bool g_has_mpu6050 = false;
static uint32_t g_last_report_ms = 0;
static bool g_led_toggle = false;

static const char* identify_i2c_addr(uint8_t addr) {
    switch (addr) {
        case 0x12: return "QMA7981 IMU (possible alt accelerometer)";
        case 0x18:
        case 0x19: return "LIS3DH Accelerometer (Yolo:Bit S3 Onboard IMU)";
        case 0x21: return "OhStem LCD 16x2 (decimal 33)";
        case 0x26: return "MSA301 Accelerometer (Yolo:Bit IMU)";
        case 0x27: return "PCF8574 LCD 16x2 (alt addr 0x27)";
        case 0x38: return "DHT20 Temp/Humidity Sensor";
        case 0x3F: return "PCF8574A LCD 16x2 (alt addr 0x3F)";
        case 0x68: return "MPU6050 IMU (Yolo:Bit IMU)";
        default:   return "Unknown I2C device";
    }
}

static void scan_i2c_bus() {
    Serial.printf("\n[I2C Scan] Bus SDA=GPIO%d, SCL=GPIO%d ...\n", PROBE_SDA_PIN, PROBE_SCL_PIN);
    int found = 0;
    g_has_lis3dh = false;
    g_has_msa301 = false;
    g_has_mpu6050 = false;

    for (uint8_t addr = 1; addr < 127; ++addr) {
        Wire.beginTransmission(addr);
        uint8_t err = Wire.endTransmission();
        if (err == 0) {
            Serial.printf("  -> FOUND 0x%02X (dec %d): %s\n", addr, addr, identify_i2c_addr(addr));
            if (addr == 0x19 || addr == 0x18) g_has_lis3dh = true;
            if (addr == 0x26) g_has_msa301 = true;
            if (addr == 0x68) g_has_mpu6050 = true;
            found++;
        }
    }
    if (found == 0) {
        Serial.println("  -> NO I2C DEVICES FOUND! Check SDA/SCL wiring and 3.3V power.");
    }
}

#if defined(PROBE_YOLOBIT) || !defined(CONFIG_IDF_TARGET_ESP32S3)
static void wake_imu() {
    if (g_has_lis3dh) {
        Wire.beginTransmission(0x19);
        Wire.write(0x20);
        Wire.write(0x57);
        Wire.endTransmission();
        Wire.beginTransmission(0x19);
        Wire.write(0x23);
        Wire.write(0x08);
        Wire.endTransmission();
        Serial.println("[IMU] Woke LIS3DH (0x19) -> 100Hz High-Res +/-2g.");
    }
    if (g_has_msa301) {
        Wire.beginTransmission(0x26);
        Wire.write(0x11);
        Wire.write(0x00);
        Wire.endTransmission();
        Wire.beginTransmission(0x26);
        Wire.write(0x0F);
        Wire.write(0x00);
        Wire.endTransmission();
        Serial.println("[IMU] Woke MSA301 (0x26) -> normal mode, +/-2g.");
    }
    if (g_has_mpu6050) {
        Wire.beginTransmission(0x68);
        Wire.write(0x6B);
        Wire.write(0x00);
        Wire.endTransmission();
        Serial.println("[IMU] Woke MPU6050 (0x68) -> normal mode.");
    }
}

static bool read_probe_imu(float* ax, float* ay, float* az) {
    if (g_has_lis3dh) {
        Wire.beginTransmission(0x19);
        Wire.write(0x28 | 0x80);
        if (Wire.endTransmission(false) == 0 && Wire.requestFrom(static_cast<uint8_t>(0x19), static_cast<size_t>(6)) == 6) {
            uint8_t xl = Wire.read(), xm = Wire.read();
            uint8_t yl = Wire.read(), ym = Wire.read();
            uint8_t zl = Wire.read(), zm = Wire.read();
            *ax = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(xm) << 8) | xl)) / 16384.0f;
            *ay = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(ym) << 8) | yl)) / 16384.0f;
            *az = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(zm) << 8) | zl)) / 16384.0f;
            return true;
        }
    }
    if (g_has_msa301) {
        Wire.beginTransmission(0x26);
        Wire.write(0x02);
        if (Wire.endTransmission(false) == 0 && Wire.requestFrom(static_cast<uint8_t>(0x26), static_cast<size_t>(6)) == 6) {
            uint8_t xl = Wire.read(), xm = Wire.read();
            uint8_t yl = Wire.read(), ym = Wire.read();
            uint8_t zl = Wire.read(), zm = Wire.read();
            *ax = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(xm) << 8) | xl) >> 2) / 4096.0f;
            *ay = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(ym) << 8) | yl) >> 2) / 4096.0f;
            *az = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(zm) << 8) | zl) >> 2) / 4096.0f;
            return true;
        }
    }
    if (g_has_mpu6050) {
        Wire.beginTransmission(0x68);
        Wire.write(0x3B);
        if (Wire.endTransmission(false) == 0 && Wire.requestFrom(static_cast<uint8_t>(0x68), static_cast<size_t>(6)) == 6) {
            uint8_t xm = Wire.read(), xl = Wire.read();
            uint8_t ym = Wire.read(), yl = Wire.read();
            uint8_t zm = Wire.read(), zl = Wire.read();
            *ax = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(xm) << 8) | xl)) / 16384.0f;
            *ay = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(ym) << 8) | yl)) / 16384.0f;
            *az = static_cast<float>(static_cast<int16_t>((static_cast<uint16_t>(zm) << 8) | zl)) / 16384.0f;
            return true;
        }
    }
    return false;
}
#else
static float probe_ultrasonic_pair(int trig_pin, int echo_pin) {
    pinMode(trig_pin, OUTPUT);
    pinMode(echo_pin, INPUT_PULLDOWN);
    digitalWrite(trig_pin, LOW);
    delayMicroseconds(2);
    digitalWrite(trig_pin, HIGH);
    delayMicroseconds(10);
    digitalWrite(trig_pin, LOW);

    uint32_t t0 = micros();
    while (digitalRead(echo_pin) == LOW) {
        if ((micros() - t0) > 2500) return -1.0f;
    }
    uint32_t tr = micros();
    while (digitalRead(echo_pin) == HIGH) {
        if ((micros() - tr) > 15000) return 150.0f;
    }
    return constrain((micros() - tr) * 0.0343f * 0.5f, 2.0f, 150.0f);
}

static float probe_ultrasonic_cm(const char** polarity_out) {
    float d = probe_ultrasonic_pair(PROBE_TRIG_PIN, PROBE_ECHO_PIN);
    if (d >= 0.0f) {
        *polarity_out = "OK: TRIG=18, ECHO=21";
        return d;
    }
    delay(25);
    d = probe_ultrasonic_pair(PROBE_ECHO_PIN, PROBE_TRIG_PIN);
    if (d >= 0.0f) {
        *polarity_out = "OK (SWAPPED!): TRIG=21, ECHO=18 -> swap in config.h";
        return d;
    }
    *polarity_out = "NO ECHO on D10-D9 (18/21)";
    return -1.0f;
}
#endif

void setup() {
    Serial.begin(115200);
    delay(600);
    Serial.println("\n====================================================");
    Serial.printf("  COLD-CHAIN HARDWARE PIN PROBE: %s\n", PROBE_BOARD_NAME);
    Serial.println("====================================================");

    Wire.begin(PROBE_SDA_PIN, PROBE_SCL_PIN);
#if defined(PROBE_YOLOBIT)
    bool found_any = false;
    for (size_t k = 0; k < sizeof(YOLOBIT_I2C_CANDIDATES) / sizeof(YOLOBIT_I2C_CANDIDATES[0]); ++k) {
        Wire.end();
        g_probe_sda = YOLOBIT_I2C_CANDIDATES[k].sda;
        g_probe_scl = YOLOBIT_I2C_CANDIDATES[k].scl;
        Wire.begin(g_probe_sda, g_probe_scl);
        delay(20);
        int hits = 0;
        for (uint8_t a = 1; a < 127; ++a) {
            Wire.beginTransmission(a);
            if (Wire.endTransmission() == 0) hits++;
        }
        if (hits > 0) {
            found_any = true;
            break;
        }
    }
    if (!found_any) {
        g_probe_sda = 11;
        g_probe_scl = 12;
        Wire.end();
        Wire.begin(g_probe_sda, g_probe_scl);
    }
#endif
    scan_i2c_bus();

    g_strip.begin();
    g_strip.setBrightness(30);
    g_strip.clear();
    g_strip.show();
    Serial.printf("[LED] Testing NeoPixel on GPIO %d (%d LEDs)\n", PROBE_NEO_PIN, PROBE_NEO_COUNT);

#if defined(PROBE_YOLOBIT) || !defined(CONFIG_IDF_TARGET_ESP32S3)
    wake_imu();
    Serial.println("[BTN] Press Button A / Button B now — monitoring candidate GPIOs...");
    for (int i = 0; i < NUM_CANDIDATE_BTNS; ++i) {
        int pin = CANDIDATE_BTNS[i];
        if (pin == g_probe_sda || pin == g_probe_scl || pin == PROBE_NEO_PIN) {
            g_btn_prev[i] = -1;
            continue;
        }
        pinMode(pin, INPUT_PULLUP);
        g_btn_prev[i] = digitalRead(pin);
        if (g_btn_prev[i] == LOW) {
            Serial.printf("  -> Note: GPIO %2d starts LOW\n", pin);
        }
    }
#else
    pinMode(PROBE_LED_PIN, OUTPUT);
    pinMode(PROBE_TRIG_PIN, OUTPUT);
    pinMode(PROBE_ECHO_PIN, INPUT_PULLDOWN);
    pinMode(PROBE_PIR_PIN, INPUT_PULLDOWN);
    pinMode(PROBE_LIGHT_PIN, INPUT);
    pinMode(PROBE_COND_PIN, INPUT);
    Serial.println("[GPIO] YoloUNO sensor probe initialized (Ultrasonic Grove D10-D9: 18/21 auto-polarity, PIR 2, Light 1, Cond 3).");
#endif
}

void loop() {
#if defined(PROBE_YOLOBIT) || !defined(CONFIG_IDF_TARGET_ESP32S3)
    for (int i = 0; i < NUM_CANDIDATE_BTNS; ++i) {
        if (g_btn_prev[i] < 0) continue;
        int pin = CANDIDATE_BTNS[i];
        int val = digitalRead(pin);
        if (val != g_btn_prev[i]) {
            g_btn_prev[i] = val;
            Serial.printf("[BTN EVENT] GPIO %2d changed -> %s\n", pin, val == LOW ? "LOW (PRESSED)" : "HIGH (RELEASED)");
        }
    }
#endif

    uint32_t now = millis();
    if (now - g_last_report_ms >= 1000) {
        g_last_report_ms = now;
        g_led_toggle = !g_led_toggle;

        uint32_t col = g_led_toggle ? g_strip.Color(0, 150, 0) : g_strip.Color(0, 60, 180);
        for (int i = 0; i < PROBE_NEO_COUNT; ++i) {
            g_strip.setPixelColor(i, col);
        }
        g_strip.show();

#if defined(PROBE_YOLOBIT) || !defined(CONFIG_IDF_TARGET_ESP32S3)
        float mags[10];
        float sum_mag = 0.0f;
        float last_ax = 0.0f, last_ay = 0.0f, last_az = 0.0f;
        int n_ok = 0;
        for (int i = 0; i < 10; ++i) {
            float ax = 0.0f, ay = 0.0f, az = 0.0f;
            if (read_probe_imu(&ax, &ay, &az)) {
                last_ax = ax; last_ay = ay; last_az = az;
                mags[n_ok] = sqrtf(ax * ax + ay * ay + az * az);
                sum_mag += mags[n_ok];
                n_ok++;
            } else {
                break;
            }
            if (i < 9) delay(2);
        }
        if (n_ok > 1) {
            float mean_mag = sum_mag / static_cast<float>(n_ok);
            float sum_sq = 0.0f;
            for (int i = 0; i < n_ok; ++i) {
                float d = mags[i] - mean_mag;
                sum_sq += d * d;
            }
            float ac_rms = sqrtf(sum_sq / static_cast<float>(n_ok));
            Serial.printf("[IMU LIVE] ax=%.3fg ay=%.3fg az=%.3fg | mean_mag=%.3fg | AC_vib_rms=%.4fg\n",
                          last_ax, last_ay, last_az, mean_mag, ac_rms);
        } else {
            Serial.println("[IMU LIVE] No MSA301 (0x26) or MPU6050 (0x68) response — rescanning I2C...");
            scan_i2c_bus();
            wake_imu();
        }
#else
        digitalWrite(PROBE_LED_PIN, g_led_toggle ? HIGH : LOW);
        const char* us_note = "";
        float dist_cm = probe_ultrasonic_cm(&us_note);
        int pir = digitalRead(PROBE_PIR_PIN);
        int light_adc = analogRead(PROBE_LIGHT_PIN);
        int cond_adc = analogRead(PROBE_COND_PIN);
        Serial.printf("[YOLOUNO LIVE] Ultrasonic=%.1f cm (%s) | PIR=%d | LightADC=%d | CondADC=%d\n",
                      dist_cm, us_note, pir, light_adc, cond_adc);
#endif
    }
    delay(20);
}
