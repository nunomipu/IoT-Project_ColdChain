#include <Arduino.h>
#include <Wire.h>
#include <math.h>
#include <Adafruit_NeoPixel.h>

#include "global.h"
#include "temp_humi_monitor.h"
#include "config.h"
#include "tinyml_model.h"
#include "espnow_comm.h"
#include "local_webserver.h"
#include "ota_updater.h"

extern DHT20 dht20;
extern LiquidCrystal_I2C lcd;

#if defined(NODE_ROLE_YOLOBIT_VIB)
Adafruit_NeoPixel strip(YOLOBIT_LED_COUNT, YOLOBIT_LED_PIN, NEO_GRB + NEO_KHZ800);
#else
Adafruit_NeoPixel strip(LED_COUNT, NEO_PIN, NEO_GRB + NEO_KHZ800);
#endif

static ColdChainState g_state = {
    0,      // seq
    3.0f,   // temp_c
    3.0f,   // raw_temp_c
    0.0f,   // temp_offset_c
    80.5f,  // humidity_pct
    0.0f,   // dew_point_c
    -1.0f,  // door_dist_cm (-1 when disconnected)
    10.0f,  // light_lux
    0,      // pir_motion
    12.0f,  // condensation_leak
    0.0f,   // compressor_vib_rms
    0,      // dht20_ok
    0,      // ultrasonic_ok
    0,      // imu_hw_ok
    0,      // fault_injected
    ENABLE_BENCHTOP_CALIBRATION ? 1 : 0, // demo_calib_active
    0,      // tinyml_code
    "NORMAL_OPERATION",
    0,      // tinyml_100x_us
    0.0f,   // tinyml_infer_us
    0.0f,   // espnow_loss_pct
    0,      // fan_relay (0 = off, 1 = on)
    0       // door_servo_angle (0 deg = closed)
};

// benchtop calibration and button state
static const uint32_t FAST_UI_POLL_MS = 250;
static bool     g_calibrated = false;
static float    g_ambient_temp_offset = 0.0f;
static bool     g_door_is_open = false;
static uint32_t g_door_open_start_ms = 0;
static uint32_t g_door_open_ms = 0;
static bool     g_yolobit_fault_injected = false;
static bool     g_yolobit_force_tx = false;

static uint32_t g_last_telemetry_ms = 0;
static uint32_t g_last_fast_poll_ms = 0;
static uint32_t g_last_local_dht_ms = 0;
static String   g_serial_rx_buffer = "";
static int      g_last_servo_written = -1;
static bool     g_servo_pwm_active = false;
static uint32_t g_servo_move_ms = 0;
static bool     g_fan_auto_latched = false;
static bool     g_clear_fault_pending = false;
static uint32_t g_clear_fault_start_ms = 0;
static char     g_prev_lcd_row0[17] = "";
static char     g_prev_lcd_row1[17] = "";
static int      g_prev_neo_code = -99;

static void reset_lcd_cache() {
    g_prev_lcd_row0[0] = '\0';
    g_prev_lcd_row1[0] = '\0';
    g_prev_neo_code = -99;
}

// Servo PWM (50 Hz)
static void set_servo_angle(int angle_deg, bool force_drive = false) {
    angle_deg = constrain(angle_deg, 0, 180);
    g_state.door_servo_angle = angle_deg;
#if !defined(NODE_ROLE_YOLOBIT_VIB)
    if (!force_drive && angle_deg == g_last_servo_written) {
        return;
    }
    g_last_servo_written = angle_deg;
    // Calibrated so 0 deg = 0.70ms (574), 90 deg = 1.86ms (1520, equivalent to 130 deg on 574..1884 scale), 180 deg = 2.50ms (2048)
    uint32_t duty = (angle_deg <= 90)
        ? map(angle_deg, 0, 90, 574, 1520)
        : map(angle_deg, 90, 180, 1520, 2048);
#if ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcWrite(DOOR_SERVO_PIN, duty);
#else
    ledcWrite(0, duty);
#endif
    g_servo_pwm_active = true;
    g_servo_move_ms = millis();
#endif
}

static void poll_servo_idle(uint32_t now_ms) {
#if !defined(NODE_ROLE_YOLOBIT_VIB)
    if (g_servo_pwm_active && (now_ms - g_servo_move_ms >= 700)) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcWrite(DOOR_SERVO_PIN, 0);
#else
        ledcWrite(0, 0);
#endif
        g_servo_pwm_active = false;
    }
#else
    (void)now_ms;
#endif
}

static void apply_hardware_actuation_ex(int fan_relay, int door_servo_angle, bool is_manual, bool force_servo = false) {
    int prev_fan = g_state.fan_relay;
    g_state.fan_relay = fan_relay ? 1 : 0;
    if (is_manual) {
        g_fan_auto_latched = false;
        g_clear_fault_pending = false;
    }
#if !defined(NODE_ROLE_YOLOBIT_VIB)
    digitalWrite(FAN_RELAY_PIN, g_state.fan_relay ? HIGH : LOW);
    digitalWrite(LED_PIN, g_state.fan_relay ? HIGH : LOW);
    if (g_state.fan_relay != prev_fan && (is_manual || force_servo || door_servo_angle != g_last_servo_written)) {
        delay(60);
    }
    set_servo_angle(door_servo_angle, is_manual || force_servo);
#endif
}

static void apply_hardware_actuation(int fan_relay, int door_servo_angle) {
    apply_hardware_actuation_ex(fan_relay, door_servo_angle, true);
}

static float compute_dew_point_c(float temp_c, float humidity_pct) {
    float rh = constrain(humidity_pct, 1.0f, 100.0f);
    float gamma = logf(rh / 100.0f) + (17.62f * temp_c) / (243.12f + temp_c);
    return (243.12f * gamma) / (17.62f - gamma);
}

static float read_ultrasonic_cm() {
    digitalWrite(ULTRASONIC_TRIG_PIN, LOW);
    delayMicroseconds(2);
    digitalWrite(ULTRASONIC_TRIG_PIN, HIGH);
    delayMicroseconds(10);
    digitalWrite(ULTRASONIC_TRIG_PIN, LOW);

    // Return -1 if echo wire is disconnected
    uint32_t t0 = micros();
    while (digitalRead(ULTRASONIC_ECHO_PIN) == LOW) {
        if ((micros() - t0) > 2500) {
            g_state.ultrasonic_ok = 0;
            return -1.0f;
        }
    }
    uint32_t t_rise = micros();
    while (digitalRead(ULTRASONIC_ECHO_PIN) == HIGH) {
        if ((micros() - t_rise) > 15000) {
            g_state.ultrasonic_ok = 1;
            return 150.0f;
        }
    }
    uint32_t duration_us = micros() - t_rise;
    g_state.ultrasonic_ok = 1;
    return constrain(duration_us * 0.0343f * 0.5f, 2.0f, 150.0f);
}

static void read_calibrated_dht20() {
    if (!dht20.isConnected()) {
        g_state.dht20_ok = 0;
        return;
    }
    int status = dht20.read();
    if (status == DHT20_OK) {
        float raw_temp_c = dht20.getTemperature();
        float raw_hum_pct = dht20.getHumidity();
        if (!isnan(raw_temp_c) && !isnan(raw_hum_pct) && raw_temp_c > -40.0f && raw_temp_c < 85.0f) {
            if (!g_calibrated) {
#if ENABLE_BENCHTOP_CALIBRATION
                if (raw_temp_c > 12.0f) {
                    g_ambient_temp_offset = raw_temp_c - COLDROOM_BASELINE_TEMP_C;
                } else {
                    g_ambient_temp_offset = 0.0f;
                }
#else
                g_ambient_temp_offset = 0.0f;
#endif
                g_calibrated = true;
#if ENABLE_BENCHTOP_CALIBRATION
                Serial.printf("[Benchtop Calibration] Raw Ambient=%.2fC -> Offset=-%.2fC (Baseline=%.2fC)\n",
                              raw_temp_c, g_ambient_temp_offset, COLDROOM_BASELINE_TEMP_C);
#else
                Serial.printf("[Real Cooler Mode] Raw DHT20=%.2fC -> Offset=0.00C (Direct Physical Temp)\n",
                              raw_temp_c);
#endif
            }
            float calibrated_temp_c = raw_temp_c - g_ambient_temp_offset;
            glob_temperature = calibrated_temp_c;
            glob_humidity = constrain(raw_hum_pct, 0.0f, 100.0f);
            g_state.dht20_ok = 1;
            g_state.raw_temp_c = raw_temp_c;
            g_state.temp_offset_c = g_ambient_temp_offset;
            g_state.demo_calib_active = (ENABLE_BENCHTOP_CALIBRATION && fabsf(g_ambient_temp_offset) > 0.01f) ? 1 : 0;
            return;
        }
    }
    g_state.dht20_ok = 0;
}

#if defined(NODE_ROLE_YOLOBIT_VIB)
static void init_yolobit_imu_registers() {
    // LIS3DH setup (0x19 / 0x18)
    for (uint8_t addr : {static_cast<uint8_t>(0x19), static_cast<uint8_t>(0x18)}) {
        Wire.beginTransmission(addr);
        if (Wire.endTransmission() == 0) {
            Wire.beginTransmission(addr);
            Wire.write(0x20);
            Wire.write(0x57);
            Wire.endTransmission();

            Wire.beginTransmission(addr);
            Wire.write(0x23);
            Wire.write(0x08);
            Wire.endTransmission();
        }
    }
    // MSA301 setup (0x26)
    Wire.beginTransmission(0x26);
    if (Wire.endTransmission() == 0) {
        Wire.beginTransmission(0x26);
        Wire.write(0x11);
        Wire.write(0x00);
        Wire.endTransmission();

        Wire.beginTransmission(0x26);
        Wire.write(0x0F);
        Wire.write(0x00);
        Wire.endTransmission();
    }
    // MPU6050 setup (0x68)
    Wire.beginTransmission(0x68);
    if (Wire.endTransmission() == 0) {
        Wire.beginTransmission(0x68);
        Wire.write(0x6B);
        Wire.write(0x00);
        Wire.endTransmission();
    }
}

static bool read_single_imu_accel_g(float* ax_g, float* ay_g, float* az_g) {
    // LIS3DH (0x19 / 0x18)
    for (uint8_t addr : {static_cast<uint8_t>(0x19), static_cast<uint8_t>(0x18)}) {
        Wire.beginTransmission(addr);
        Wire.write(0x28 | 0x80);
        if (Wire.endTransmission(false) == 0 && Wire.requestFrom(addr, static_cast<size_t>(6)) == 6) {
            uint8_t x_lsb = Wire.read();
            uint8_t x_msb = Wire.read();
            uint8_t y_lsb = Wire.read();
            uint8_t y_msb = Wire.read();
            uint8_t z_lsb = Wire.read();
            uint8_t z_msb = Wire.read();
            int16_t raw_x = static_cast<int16_t>((static_cast<uint16_t>(x_msb) << 8) | x_lsb);
            int16_t raw_y = static_cast<int16_t>((static_cast<uint16_t>(y_msb) << 8) | y_lsb);
            int16_t raw_z = static_cast<int16_t>((static_cast<uint16_t>(z_msb) << 8) | z_lsb);
            *ax_g = static_cast<float>(raw_x) / 16384.0f;
            *ay_g = static_cast<float>(raw_y) / 16384.0f;
            *az_g = static_cast<float>(raw_z) / 16384.0f;
            return true;
        }
    }

    // MSA301 (0x26)
    Wire.beginTransmission(0x26);
    Wire.write(0x02);
    if (Wire.endTransmission(false) == 0 && Wire.requestFrom(static_cast<uint8_t>(0x26), static_cast<size_t>(6)) == 6) {
        uint8_t x_lsb = Wire.read();
        uint8_t x_msb = Wire.read();
        uint8_t y_lsb = Wire.read();
        uint8_t y_msb = Wire.read();
        uint8_t z_lsb = Wire.read();
        uint8_t z_msb = Wire.read();
        int16_t raw_x = static_cast<int16_t>((static_cast<uint16_t>(x_msb) << 8) | x_lsb) >> 2;
        int16_t raw_y = static_cast<int16_t>((static_cast<uint16_t>(y_msb) << 8) | y_lsb) >> 2;
        int16_t raw_z = static_cast<int16_t>((static_cast<uint16_t>(z_msb) << 8) | z_lsb) >> 2;
        *ax_g = static_cast<float>(raw_x) / 4096.0f;
        *ay_g = static_cast<float>(raw_y) / 4096.0f;
        *az_g = static_cast<float>(raw_z) / 4096.0f;
        return true;
    }

    // MPU6050 (0x68)
    Wire.beginTransmission(0x68);
    Wire.write(0x3B);
    if (Wire.endTransmission(false) == 0 && Wire.requestFrom(static_cast<uint8_t>(0x68), static_cast<size_t>(6)) == 6) {
        uint8_t x_msb = Wire.read();
        uint8_t x_lsb = Wire.read();
        uint8_t y_msb = Wire.read();
        uint8_t y_lsb = Wire.read();
        uint8_t z_msb = Wire.read();
        uint8_t z_lsb = Wire.read();
        int16_t raw_x = static_cast<int16_t>((static_cast<uint16_t>(x_msb) << 8) | x_lsb);
        int16_t raw_y = static_cast<int16_t>((static_cast<uint16_t>(y_msb) << 8) | y_lsb);
        int16_t raw_z = static_cast<int16_t>((static_cast<uint16_t>(z_msb) << 8) | z_lsb);
        *ax_g = static_cast<float>(raw_x) / 16384.0f;
        *ay_g = static_cast<float>(raw_y) / 16384.0f;
        *az_g = static_cast<float>(raw_z) / 16384.0f;
        return true;
    }

    return false;
}

static void configure_yolobit_button_pin(int pin) {
    pinMode(pin, (pin >= 34) ? INPUT : INPUT_PULLUP);
}

static void poll_yolobit_buttons() {
    if (digitalRead(YOLOBIT_BTN_A_PIN) == LOW) {
        if (!g_yolobit_fault_injected) {
            g_yolobit_fault_injected = true;
            g_yolobit_force_tx = true;
            Serial.println("[NODE_COMPRESSOR (Yolo:Bit)] Button A Pressed -> INJECTING COMPRESSOR VIBRATION FAULT (vib_rms = 0.58 g)!");
        }
    }
    if (digitalRead(YOLOBIT_BTN_B_PIN) == LOW) {
        if (g_yolobit_fault_injected) {
            g_yolobit_fault_injected = false;
            g_yolobit_force_tx = true;
            Serial.println("[NODE_COMPRESSOR (Yolo:Bit)] Button B Pressed -> RESETTING COMPRESSOR VIBRATION TO HARDWARE STATE.");
        }
    }
}

static float read_yolobit_imu_vib_rms() {
    g_state.fault_injected = g_yolobit_fault_injected ? 1 : 0;

    // 10-sample vibration AC RMS
    float mags[10];
    float sum_mag = 0.0f;
    int valid_samples = 0;

    for (int i = 0; i < 10; ++i) {
        float ax = 0.0f, ay = 0.0f, az = 0.0f;
        if (read_single_imu_accel_g(&ax, &ay, &az)) {
            float mag_g = sqrtf(ax * ax + ay * ay + az * az);
            mags[valid_samples] = mag_g;
            sum_mag += mag_g;
            valid_samples++;
        } else {
            break;
        }
        if (i < 9) {
            delay(2);
        }
    }

    float hw_vib_rms = 0.0f;
    if (valid_samples > 1) {
        g_state.imu_hw_ok = 1;
        float mean_mag = sum_mag / static_cast<float>(valid_samples);
        float sum_sq_dyn = 0.0f;
        for (int i = 0; i < valid_samples; ++i) {
            float dyn_g = mags[i] - mean_mag;
            sum_sq_dyn += (dyn_g * dyn_g);
        }
        hw_vib_rms = sqrtf(sum_sq_dyn / static_cast<float>(valid_samples));
    } else if (valid_samples == 1) {
        g_state.imu_hw_ok = 1;
        hw_vib_rms = fabsf(mags[0] - 1.0f);
    } else {
        g_state.imu_hw_ok = 0;
        hw_vib_rms = 0.0f;
    }

    if (g_yolobit_fault_injected) {
        return (hw_vib_rms > 0.58f) ? hw_vib_rms : 0.58f;
    }
    return hw_vib_rms;
}
#endif

static void read_node_sensors(uint32_t now_ms, bool allow_local_dht = true) {
#if defined(NODE_ROLE_YOLOBIT_VIB)
    (void)now_ms;
    (void)allow_local_dht;
    g_state.compressor_vib_rms = read_yolobit_imu_vib_rms();
    g_state.temp_c = COLDROOM_BASELINE_TEMP_C;
    g_state.humidity_pct = 80.0f;
#elif defined(NODE_ROLE_CHAMBER)
    (void)now_ms;
    (void)allow_local_dht;
    read_calibrated_dht20();
    g_state.temp_c = glob_temperature;
    g_state.humidity_pct = glob_humidity;
    g_state.dew_point_c = compute_dew_point_c(g_state.temp_c, g_state.humidity_pct);

    int raw_light = analogRead(LIGHT_SENSOR_PIN);
    g_state.light_lux = (raw_light > 10)
        ? map(constrain(raw_light, 0, 4095), 0, 4095, 5, 350)
        : 10.0f;

    int raw_cond = analogRead(CONDENSATION_PIN);
    g_state.condensation_leak = (raw_cond > 10)
        ? (raw_cond * 100.0f / 4095.0f)
        : 12.0f;
#else
    // door bridge node
    g_state.door_dist_cm = read_ultrasonic_cm();
    g_state.pir_motion = digitalRead(PIR_SENSOR_PIN) ? 1 : 0;

    if (is_chamber_peer_active(now_ms)) {
        espnow_telemetry_pkt_t ch_pkt;
        copy_chamber_latest_pkt(&ch_pkt);
        g_state.temp_c = ch_pkt.temp_c;
        g_state.raw_temp_c = ch_pkt.raw_temp_c;
        g_state.temp_offset_c = ch_pkt.temp_offset_c;
        g_state.humidity_pct = ch_pkt.humidity_pct;
        g_state.light_lux = ch_pkt.light_lux;
        g_state.condensation_leak = ch_pkt.condensation_leak;
        g_state.dht20_ok = ch_pkt.hw_ok;
        g_state.demo_calib_active = (fabsf(ch_pkt.temp_offset_c) > 0.01f) ? 1 : 0;
        glob_temperature = g_state.temp_c;
        glob_humidity = g_state.humidity_pct;
    } else if (allow_local_dht || g_last_local_dht_ms == 0 || (now_ms - g_last_local_dht_ms >= TELEMETRY_INTERVAL_MS)) {
        g_last_local_dht_ms = now_ms;
        read_calibrated_dht20();
        g_state.temp_c = glob_temperature;
        g_state.humidity_pct = glob_humidity;

        int raw_light = analogRead(LIGHT_SENSOR_PIN);
        g_state.light_lux = (raw_light > 10)
            ? map(constrain(raw_light, 0, 4095), 0, 4095, 5, 350)
            : ((g_state.door_dist_cm > 10.0f) ? 115.0f : 10.0f);

        int raw_cond = analogRead(CONDENSATION_PIN);
        g_state.condensation_leak = (raw_cond > 10)
            ? (raw_cond * 100.0f / 4095.0f)
            : 12.0f;
    }

#if ENABLE_BENCHTOP_LIGHT_CLAMP
    if (g_state.door_dist_cm <= 10.0f) {
        if (g_state.light_lux > 12.0f) {
            g_state.light_lux = 12.0f;
        }
    } else {
        if (g_state.light_lux < 115.0f) {
            g_state.light_lux = 115.0f;
        }
    }
#endif

    g_state.dew_point_c = compute_dew_point_c(g_state.temp_c, g_state.humidity_pct);

    if (is_vib_peer_active(now_ms)) {
        espnow_telemetry_pkt_t vib_pkt;
        copy_vib_latest_pkt(&vib_pkt);
        g_state.compressor_vib_rms = vib_pkt.vib_rms;
        g_state.imu_hw_ok = vib_pkt.hw_ok;
        g_state.fault_injected = vib_pkt.fault_injected;
    } else {
        g_state.compressor_vib_rms = 0.0f;
        g_state.imu_hw_ok = 0;
        g_state.fault_injected = 0;
    }
#endif
}

static void update_lcd_and_neopixel() {
#if defined(NODE_ROLE_YOLOBIT_VIB)
    int neo_code = g_yolobit_fault_injected ? 3 : 0;
    if (neo_code != g_prev_neo_code) {
        g_prev_neo_code = neo_code;
        uint32_t col = g_yolobit_fault_injected
            ? strip.Color(255, 0, 0)
            : strip.Color(0, 180, 0);
        for (int i = 0; i < YOLOBIT_LED_COUNT; ++i) {
            strip.setPixelColor(i, col);
        }
        strip.show();
    }
#else
    #if defined(NODE_ROLE_DOOR)
    char raw0[17];
    char row0[17];
    snprintf(raw0, sizeof(raw0), "T:%.1fC RH:%.0f%%", g_state.temp_c, g_state.humidity_pct);
    snprintf(row0, sizeof(row0), "%-16.16s", raw0);

    char row1[17];
    if (g_state.tinyml_code == -1) {
        snprintf(row1, sizeof(row1), "%-16.16s", "ERR:SENSOR FAULT");
    } else if (g_state.tinyml_code == 1) {
        snprintf(row1, sizeof(row1), "%-16.16s", "LOAD:CARGO");
    } else if (g_state.tinyml_code == 2) {
        snprintf(row1, sizeof(row1), "%-16.16s", "ALM:DOOR AJAR!");
    } else if (g_state.tinyml_code == 3) {
        snprintf(row1, sizeof(row1), "%-16.16s", "ALM:COMP FAULT!");
    } else if (g_door_is_open && g_state.door_dist_cm > 10.0f) {
        unsigned long open_sec = static_cast<unsigned long>(g_door_open_ms / 1000UL);
        unsigned long ajar_sec = static_cast<unsigned long>(DOOR_AJAR_TIMEOUT_MS / 1000UL);
        snprintf(row1, sizeof(row1), "OPEN:%2lus / %2lus  ", open_sec, ajar_sec);
    } else {
        snprintf(row1, sizeof(row1), "%-16.16s", "OK:NORMAL");
    }

    if (strcmp(row0, g_prev_lcd_row0) != 0) {
        strncpy(g_prev_lcd_row0, row0, sizeof(g_prev_lcd_row0));
        g_prev_lcd_row0[16] = '\0';
        lcd.setCursor(0, 0);
        lcd.print(row0);
    }
    if (strcmp(row1, g_prev_lcd_row1) != 0) {
        strncpy(g_prev_lcd_row1, row1, sizeof(g_prev_lcd_row1));
        g_prev_lcd_row1[16] = '\0';
        lcd.setCursor(0, 1);
        lcd.print(row1);
    }
    #endif

    if (g_state.tinyml_code != g_prev_neo_code) {
        g_prev_neo_code = g_state.tinyml_code;
        if (g_state.tinyml_code == -1) {
            strip.setPixelColor(0, strip.Color(160, 0, 255)); // purple = sensor fault
        } else if (g_state.tinyml_code == 0) {
            strip.setPixelColor(0, strip.Color(0, 255, 0));
        } else if (g_state.tinyml_code == 1) {
            strip.setPixelColor(0, strip.Color(255, 180, 0));
        } else {
            strip.setPixelColor(0, strip.Color(255, 0, 0));
        }
        strip.show();
    }
#endif
}

static void process_serial_rpc_command(const String& line) {
    if (line.indexOf("\"method\"") < 0) {
        return;
    }

    if (line.indexOf("setFanRelay") >= 0) {
        int param_val = parse_json_int_or_bool(line, "\"params\"", 0, 1);
        apply_hardware_actuation(param_val ? 1 : 0, g_state.door_servo_angle);
        Serial.printf("{\"rpc_ack\":\"setFanRelay\",\"fan_relay\":%d,\"status\":\"OK\"}\n", g_state.fan_relay);
    } else if (line.indexOf("setDoorServo") >= 0) {
        int param_val = parse_json_int_or_bool(line, "\"params\"", 0, 90);
        if (param_val == 1) {
            param_val = 90;
        }
        apply_hardware_actuation_ex(g_state.fan_relay, param_val, true);
        Serial.printf("{\"rpc_ack\":\"setDoorServo\",\"door_servo_angle\":%d,\"status\":\"OK\"}\n", g_state.door_servo_angle);
    } else if (line.indexOf("triggerOTA") >= 0) {
        Serial.println("{\"rpc_ack\":\"triggerOTA\",\"status\":\"CHECKING\"}");
        Serial.flush();
        delay(50);
        // Shed peripheral load (LCD backlight, LEDs, fan, servo) during OTA flash write to prevent USB power dip
        digitalWrite(FAN_RELAY_PIN, LOW);
        digitalWrite(LED_PIN, LOW);
        #if ESP_ARDUINO_VERSION_MAJOR >= 3
        ledcWrite(DOOR_SERVO_PIN, 0);
        #else
        ledcWrite(0, 0);
        #endif
        strip.clear();
        strip.show();
        #if defined(NODE_ROLE_DOOR)
        lcd.setCursor(0, 0);
        lcd.print("OTA Updating... ");
        lcd.setCursor(0, 1);
        lcd.print("Downloading bin ");
        delay(200);
        lcd.noBacklight();
        #endif
        bool ota_ok = trigger_coreiot_ota_update();
        #if defined(NODE_ROLE_DOOR)
        if (!ota_ok) {
            lcd.backlight();
            reset_lcd_cache();
        }
        #endif
    }
}

static void poll_serial_rpc() {
    while (Serial.available() > 0) {
        char c = static_cast<char>(Serial.read());
        if (c == '\n' || c == '\r') {
            if (g_serial_rx_buffer.length() > 2) {
                process_serial_rpc_command(g_serial_rx_buffer);
            }
            g_serial_rx_buffer = "";
        } else {
            g_serial_rx_buffer += c;
        }
    }
}

void setup() {
    Serial.setTxBufferSize(1024);
    Serial.begin(115200);
    delay(200);

#if defined(NODE_ROLE_YOLOBIT_VIB)
    configure_yolobit_button_pin(YOLOBIT_BTN_A_PIN);
    configure_yolobit_button_pin(YOLOBIT_BTN_B_PIN);
    Wire.begin(YOLOBIT_I2C_SDA_PIN, YOLOBIT_I2C_SCL_PIN);
    init_yolobit_imu_registers();
    strip.begin();
    strip.setBrightness(35);
    strip.clear();
    strip.show();
    init_espnow_comm(true);
    Serial.println("[NODE_COMPRESSOR (Yolo:Bit S3)] Compressor Vibration Star Node Ready (I2C LIS3DH 0x19 + Btn A GPIO47 / Btn B GPIO0)");
#else
    // initialize i2c for dht20
    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
    dht20.begin(I2C_SDA_PIN, I2C_SCL_PIN);

    #if defined(NODE_ROLE_DOOR)
    lcd.begin();
    lcd.backlight();
    lcd.clear();
    lcd.setCursor(0, 0);
    lcd.print("ColdChain Star  ");
    lcd.setCursor(0, 1);
    lcd.print("NODE_DOOR v1.3  ");
    #endif

    pinMode(LED_PIN, OUTPUT);
    pinMode(FAN_RELAY_PIN, OUTPUT);
    pinMode(ULTRASONIC_TRIG_PIN, OUTPUT);
    pinMode(ULTRASONIC_ECHO_PIN, INPUT_PULLDOWN);
    pinMode(PIR_SENSOR_PIN, INPUT_PULLDOWN);
    pinMode(LIGHT_SENSOR_PIN, INPUT);
    pinMode(CONDENSATION_PIN, INPUT);

    strip.begin();
    strip.setBrightness(40);
    strip.clear();
    strip.show();

    #if defined(NODE_ROLE_DOOR)
    init_local_webserver(&g_state, apply_hardware_actuation);
    init_espnow_comm(false);
    delay(300);

    #if ESP_ARDUINO_VERSION_MAJOR >= 3
    ledcAttach(DOOR_SERVO_PIN, 50, 14);
    ledcWrite(DOOR_SERVO_PIN, 0);
    #else
    ledcSetup(0, 50, 14);
    ledcAttachPin(DOOR_SERVO_PIN, 0);
    ledcWrite(0, 0);
    #endif
    g_last_servo_written = 0;
    g_state.door_servo_angle = 0;
    digitalWrite(FAN_RELAY_PIN, LOW);
    digitalWrite(LED_PIN, LOW);

    log_ota_boot_status();
    g_last_fast_poll_ms = millis();
    Serial.println("[NODE_DOOR] door bridge & actuator ready");
    #else
    // chamber node locks to channel 1 for esp-now
    init_espnow_comm(true);
#if ENABLE_BENCHTOP_CALIBRATION
    Serial.println("[NODE_CHAMBER (YoloUNO #1)] Inside Cold Chamber Sensing Node Ready (Benchtop Auto-Calibration Active -> 3.0C baseline)");
#else
    Serial.println("[NODE_CHAMBER (YoloUNO #1)] Inside Cold Chamber Sensing Node Ready (REAL COOLER MODE: Raw DHT20 Physical Temp, Offset=0.00C)");
#endif
    #endif
#endif
}

#if defined(NODE_ROLE_DOOR)
static void evaluate_door_edge_state(uint32_t now_ms, bool allow_local_dht) {
    read_node_sensors(now_ms, allow_local_dht);
    g_state.espnow_loss_pct = get_espnow_packet_loss_pct();

    static int s_last_edge_tinyml_code = -99;
    static bool s_door_mitigated = false;

    if (g_state.dht20_ok == 0 || g_state.ultrasonic_ok == 0 || g_state.door_dist_cm < 0.0f) {
        g_door_is_open = false;
        g_door_open_ms = 0;
        s_door_mitigated = false;
        s_last_edge_tinyml_code = -1;
        g_state.tinyml_code = -1;
        g_state.tinyml_label = "SENSOR_FAULT";
        g_state.tinyml_100x_us = 0;
        g_state.tinyml_infer_us = 0.0f;
    } else {
        if (g_state.door_dist_cm > 10.0f) {
            if (!g_door_is_open) {
                g_door_is_open = true;
                g_door_open_start_ms = now_ms;
                g_door_open_ms = 0;
                s_door_mitigated = false;
                // Swing door servo to 90 deg on closed->open edge so physical open & auto-close are always visible
                if (g_state.door_servo_angle != 90) {
                    apply_hardware_actuation_ex(g_state.fan_relay, 90, false, true);
                }
            } else {
                g_door_open_ms = now_ms - g_door_open_start_ms;
            }
        } else {
            if (g_door_is_open) {
                g_door_is_open = false;
                g_door_open_ms = 0;
                s_door_mitigated = false;
                // Return door servo to 0 deg when physical door closes
                if (g_state.door_servo_angle != 0) {
                    apply_hardware_actuation_ex(g_state.fan_relay, 0, false, true);
                }
            } else {
                g_door_open_ms = 0;
            }
        }

        uint32_t total_100x_us = 0;
        g_state.tinyml_code = run_tinyml_inference(
            g_state.temp_c,
            g_state.humidity_pct,
            g_state.door_dist_cm,
            g_state.light_lux,
            g_state.pir_motion,
            g_state.compressor_vib_rms,
            &total_100x_us
        );
        // Physical consistency guardrails (aligned with Gateway AI for all 4 classes)
        if (g_state.compressor_vib_rms >= 0.38f || g_state.fault_injected == 1 ||
            (g_state.door_dist_cm <= 10.0f && g_state.temp_c >= 8.0f)) {
            g_state.tinyml_code = 3;
        } else if (g_state.door_dist_cm > 10.0f) {
            if ((g_door_open_ms >= DOOR_AJAR_TIMEOUT_MS && g_state.pir_motion == 0) ||
                g_door_open_ms >= DOOR_MAX_LOADING_TIMEOUT_MS) {
                g_state.tinyml_code = 2;
            } else if (g_state.pir_motion == 1) {
                g_state.tinyml_code = 1;
            } else {
                g_state.tinyml_code = 0;
            }
        } else {
            if (g_state.tinyml_code == 1 || g_state.tinyml_code == 2) {
                g_state.tinyml_code = 0;
            }
            if (g_state.tinyml_code == 3 && g_state.compressor_vib_rms < 0.32f &&
                g_state.fault_injected == 0 && g_state.temp_c < 7.5f) {
                g_state.tinyml_code = 0;
            }
        }
        g_state.tinyml_label = get_tinyml_label(g_state.tinyml_code);
        g_state.tinyml_100x_us = total_100x_us;
        g_state.tinyml_infer_us = static_cast<float>(total_100x_us) / 100.0f;

        // Auto mitigation
        if (g_door_open_ms < DOOR_AJAR_TIMEOUT_MS) {
            s_door_mitigated = false;
        }
        if (((g_door_open_ms >= DOOR_AJAR_TIMEOUT_MS && g_state.pir_motion == 0) ||
             g_door_open_ms >= DOOR_MAX_LOADING_TIMEOUT_MS) && !s_door_mitigated) {
            apply_hardware_actuation_ex(g_state.fan_relay, 0, false, true);
            s_door_mitigated = true;
        }
        if (g_state.tinyml_code == 3) {
            g_clear_fault_pending = false;
            if (s_last_edge_tinyml_code != 3) {
                apply_hardware_actuation_ex(1, g_state.door_servo_angle, false);
                g_fan_auto_latched = true;
            }
        } else if (g_fan_auto_latched) {
            if (!g_clear_fault_pending) {
                g_clear_fault_pending = true;
                g_clear_fault_start_ms = now_ms;
            } else if (now_ms - g_clear_fault_start_ms >= 3500UL) {
                // Require ~3.5s continuous non-fault state before auto fan-off to avoid relay chatter
                apply_hardware_actuation_ex(0, g_state.door_servo_angle, false);
                g_fan_auto_latched = false;
                g_clear_fault_pending = false;
            }
        }
        s_last_edge_tinyml_code = g_state.tinyml_code;
    }

    update_lcd_and_neopixel();
}
#endif

void loop() {
#if defined(NODE_ROLE_YOLOBIT_VIB)
    poll_yolobit_buttons();
#elif defined(NODE_ROLE_DOOR)
    poll_local_webserver();
    poll_serial_rpc();
#endif

    uint32_t now_ms = millis();
    poll_servo_idle(now_ms);

#if defined(NODE_ROLE_YOLOBIT_VIB)
    if (g_yolobit_force_tx || (now_ms - g_last_telemetry_ms >= TELEMETRY_INTERVAL_MS)) {
        bool is_event = g_yolobit_force_tx;
        g_yolobit_force_tx = false;
        g_last_telemetry_ms = now_ms;

        read_node_sensors(now_ms);
        int sends = is_event ? 2 : 1;
        for (int i = 0; i < sends; ++i) {
            g_state.seq++;
            send_espnow_star_packet(
                ESPNOW_NODE_YOLOBIT_VIB,
                g_state.seq,
                g_state.temp_c,
                g_state.temp_c,
                0.0f,
                g_state.humidity_pct,
                0.0f,
                g_state.compressor_vib_rms,
                0.0f,
                static_cast<uint8_t>(g_state.imu_hw_ok),
                static_cast<uint8_t>(g_state.fault_injected)
            );
            if (i + 1 < sends) {
                delay(40);
            }
        }
        update_lcd_and_neopixel();
        Serial.printf(
            "{\"node_id\":\"%s\",\"role\":\"%s\",\"seq\":%lu,"
            "\"compressor_vib_rms\":%.3f,\"imu_hw_ok\":%d,\"fault_injected\":%d}\n",
            NODE_ID,
            NODE_ROLE_NAME,
            static_cast<unsigned long>(g_state.seq),
            g_state.compressor_vib_rms,
            g_state.imu_hw_ok,
            g_state.fault_injected
        );
    }

#elif defined(NODE_ROLE_CHAMBER)
    if (now_ms - g_last_telemetry_ms >= TELEMETRY_INTERVAL_MS) {
        g_last_telemetry_ms = now_ms;
        g_state.seq++;

        read_node_sensors(now_ms);
        if (g_state.dht20_ok == 0) {
            g_state.tinyml_code = -1;
            g_state.tinyml_label = "SENSOR_FAULT";
            g_state.tinyml_100x_us = 0;
            g_state.tinyml_infer_us = 0.0f;
        } else {
            uint32_t total_100x_us = 0;
            float dist_for_tree = (g_state.door_dist_cm >= 0.0f) ? g_state.door_dist_cm : 4.2f;
            g_state.tinyml_code = run_tinyml_inference(
                g_state.temp_c,
                g_state.humidity_pct,
                dist_for_tree,
                g_state.light_lux,
                g_state.pir_motion,
                g_state.compressor_vib_rms,
                &total_100x_us
            );
            g_state.tinyml_label = get_tinyml_label(g_state.tinyml_code);
            g_state.tinyml_100x_us = total_100x_us;
            g_state.tinyml_infer_us = static_cast<float>(total_100x_us) / 100.0f;
        }

        send_espnow_star_packet(
            ESPNOW_NODE_CHAMBER,
            g_state.seq,
            g_state.temp_c,
            g_state.raw_temp_c,
            g_state.temp_offset_c,
            g_state.humidity_pct,
            g_state.light_lux,
            g_state.compressor_vib_rms,
            g_state.condensation_leak,
            static_cast<uint8_t>(g_state.dht20_ok),
            0
        );
        update_lcd_and_neopixel();
        Serial.printf(
            "{\"node_id\":\"%s\",\"role\":\"%s\",\"seq\":%lu,"
            "\"temp_c\":%.2f,\"raw_temp_c\":%.2f,\"temp_offset_c\":%.2f,"
            "\"humidity_pct\":%.2f,\"light_lux\":%.0f,\"condensation_leak\":%.1f,"
            "\"dht20_ok\":%d,\"demo_calib_active\":%d,"
            "\"tinyml_code\":%d,\"tinyml_label\":\"%s\",\"tinyml_100x_us\":%lu,\"tinyml_infer_us\":%.2f}\n",
            NODE_ID,
            NODE_ROLE_NAME,
            static_cast<unsigned long>(g_state.seq),
            g_state.temp_c,
            g_state.raw_temp_c,
            g_state.temp_offset_c,
            g_state.humidity_pct,
            g_state.light_lux,
            g_state.condensation_leak,
            g_state.dht20_ok,
            g_state.demo_calib_active,
            g_state.tinyml_code,
            g_state.tinyml_label,
            static_cast<unsigned long>(g_state.tinyml_100x_us),
            g_state.tinyml_infer_us
        );
    }

#else
    // Door bridge node: fast 250ms UI/LCD refresh + instant ESP-NOW wakeup; 2s serial telemetry cadence
    bool has_new_espnow = consume_espnow_new_pkt();
    bool telemetry_due = (now_ms - g_last_telemetry_ms >= TELEMETRY_INTERVAL_MS);
    bool fast_due = has_new_espnow || (now_ms - g_last_fast_poll_ms >= FAST_UI_POLL_MS);

    if (telemetry_due || fast_due) {
        g_last_fast_poll_ms = now_ms;
        evaluate_door_edge_state(now_ms, telemetry_due);
    }

    if (telemetry_due) {
        g_last_telemetry_ms = now_ms;
        g_state.seq++;

        Serial.printf(
            "{\"node_id\":\"%s\",\"role\":\"%s\",\"seq\":%lu,\"temp_c\":%.2f,\"raw_temp_c\":%.2f,\"temp_offset_c\":%.2f,"
            "\"humidity_pct\":%.2f,\"door_dist_cm\":%.2f,\"light_lux\":%.0f,\"pir_motion\":%d,"
            "\"condensation_leak\":%.1f,\"compressor_vib_rms\":%.3f,"
            "\"dht20_ok\":%d,\"ultrasonic_ok\":%d,\"imu_hw_ok\":%d,\"fault_injected\":%d,\"demo_calib_active\":%d,"
            "\"tinyml_code\":%d,\"tinyml_label\":\"%s\",\"tinyml_100x_us\":%lu,\"tinyml_infer_us\":%.2f,"
            "\"espnow_loss_pct\":%.1f,\"espnow_rssi\":%d,\"chamber_peer\":%d,\"vib_peer\":%d,"
            "\"fan_relay\":%d,\"door_servo_angle\":%d,\"fw_title\":\"%s\",\"fw_version\":\"%s\"}\n",
            NODE_ID,
            NODE_ROLE_NAME,
            static_cast<unsigned long>(g_state.seq),
            g_state.temp_c,
            g_state.raw_temp_c,
            g_state.temp_offset_c,
            g_state.humidity_pct,
            g_state.door_dist_cm,
            g_state.light_lux,
            g_state.pir_motion,
            g_state.condensation_leak,
            g_state.compressor_vib_rms,
            g_state.dht20_ok,
            g_state.ultrasonic_ok,
            g_state.imu_hw_ok,
            g_state.fault_injected,
            g_state.demo_calib_active,
            g_state.tinyml_code,
            g_state.tinyml_label,
            static_cast<unsigned long>(g_state.tinyml_100x_us),
            g_state.tinyml_infer_us,
            g_state.espnow_loss_pct,
            static_cast<int>(g_espnow_last_rssi),
            is_chamber_peer_active(now_ms) ? 1 : 0,
            is_vib_peer_active(now_ms) ? 1 : 0,
            g_state.fan_relay,
            g_state.door_servo_angle,
            FIRMWARE_TITLE,
            FIRMWARE_VERSION
        );
    }
#endif
    delay(2);
}
