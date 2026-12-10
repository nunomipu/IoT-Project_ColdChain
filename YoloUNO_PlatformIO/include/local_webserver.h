#ifndef __LOCAL_WEBSERVER_H__
#define __LOCAL_WEBSERVER_H__

// on-device web dashboard and control api on port 80

#include <Arduino.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <WebServer.h>
#include "config.h"

struct ColdChainState {
    uint32_t seq;
    float temp_c;
    float raw_temp_c;
    float temp_offset_c;
    float humidity_pct;
    float dew_point_c;
    float door_dist_cm;
    float light_lux;
    int pir_motion;
    float condensation_leak;
    float compressor_vib_rms;
    int dht20_ok;
    int ultrasonic_ok;
    int imu_hw_ok;
    int fault_injected;
    int demo_calib_active;
    int tinyml_code;
    const char* tinyml_label;
    uint32_t tinyml_100x_us;
    float tinyml_infer_us;
    float espnow_loss_pct;
    int fan_relay;
    int door_servo_angle;
};

static WebServer g_web_server(80);
static ColdChainState* g_state_ptr = nullptr;
static void (*g_actuate_callback)(int fan_relay, int door_servo_angle) = nullptr;

static const char LOCAL_WEB_HTML[] PROGMEM = R"rawliteral(
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>YoloUNO Cold-Chain Web UI</title>
  <style>
    body{font-family:system-ui,sans-serif;background:#0f172a;color:#f8fafc;margin:0;padding:16px}
    h1{font-size:1.25rem;color:#38bdf8;margin:0 0 6px}
    .sub{font-size:0.85rem;color:#94a3b8;margin-bottom:14px}
    .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
    .card{background:#1e293b;border:1px solid #334155;border-radius:8px;padding:12px}
    .lbl{font-size:0.75rem;color:#94a3b8}
    .val{font-size:1.35rem;font-weight:700;margin-top:4px;color:#e2e8f0}
    .ctrl{margin-top:16px;background:#1e293b;border:1px solid #334155;border-radius:8px;padding:14px}
    button{background:#38bdf8;color:#0f172a;border:none;padding:9px 14px;border-radius:6px;font-weight:700;cursor:pointer;margin-right:8px;margin-top:6px}
    button.warn{background:#f59e0b}
  </style>
</head>
<body>
  <h1>YoloUNO Cold-Chain Edge Node (COLD_ROOM_01)</h1>
  <div class="sub">On-Device Web Server &amp; TinyML Monitor</div>
  <div class="grid">
    <div class="card"><div class="lbl">Temperature (Calibrated)</div><div class="val" id="temp">-- °C</div></div>
    <div class="card"><div class="lbl">Raw DHT20 / Offset</div><div class="val" id="rawtemp">-- °C</div></div>
    <div class="card"><div class="lbl">Humidity</div><div class="val" id="hum">-- %</div></div>
    <div class="card"><div class="lbl">Dew Point</div><div class="val" id="dew">-- °C</div></div>
    <div class="card"><div class="lbl">Door Distance</div><div class="val" id="door">-- cm</div></div>
    <div class="card"><div class="lbl">Ambient Light</div><div class="val" id="light">-- lx</div></div>
    <div class="card"><div class="lbl">TinyML Status</div><div class="val" id="tinyml" style="font-size:0.95rem;color:#4ade80">--</div></div>
    <div class="card"><div class="lbl">TinyML Speed (1x / 100x)</div><div class="val" id="infer">-- us</div></div>
  </div>
  <div class="ctrl">
    <div class="lbl">Direct Hardware Actuation (POST /api/control)</div>
    <button onclick="sendCtrl(1, null)">Fan Relay ON</button>
    <button class="warn" onclick="sendCtrl(0, null)">Fan Relay OFF</button>
    <button onclick="sendCtrl(null, 0)">Close Door (0°)</button>
    <button class="warn" onclick="sendCtrl(null, 90)">Open Door (90°)</button>
  </div>
  <script>
    let refreshBusy = false;
    async function refresh(){
      if(refreshBusy) return;
      refreshBusy = true;
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 1800);
      try{
        const r = await fetch('/api/telemetry', {signal: ctrl.signal, cache: 'no-store'});
        const d = await r.json();
        document.getElementById('temp').textContent = d.temp_c.toFixed(1)+' °C';
        document.getElementById('rawtemp').textContent = d.raw_temp_c.toFixed(1)+' °C (-'+d.temp_offset_c.toFixed(1)+')';
        document.getElementById('hum').textContent = d.humidity_pct.toFixed(1)+' %';
        document.getElementById('dew').textContent = d.dew_point_c.toFixed(1)+' °C';
        document.getElementById('door').textContent = d.ultrasonic_ok ? (d.door_dist_cm.toFixed(1)+' cm') : 'N/A (Disconnected)';
        document.getElementById('light').textContent = d.light_lux.toFixed(0)+' lx';
        document.getElementById('tinyml').textContent = d.tinyml_label;
        document.getElementById('infer').textContent = d.tinyml_infer_us.toFixed(2)+' us ('+d.tinyml_100x_us+' us/100x)';
      }catch(e){}
      finally{
        clearTimeout(timer);
        refreshBusy = false;
      }
    }
    async function sendCtrl(fan, servo){
      const body = {};
      if(fan !== null) body.fan_relay = fan;
      if(servo !== null) body.door_servo_angle = servo;
      try{
        await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
      }catch(e){}
      setTimeout(refresh, 150);
    }
    setInterval(refresh, 2000);
    refresh();
  </script>
</body>
</html>
)rawliteral";

static inline void handle_root_page() {
    g_web_server.sendHeader("Connection", "close");
    g_web_server.send_P(200, "text/html", LOCAL_WEB_HTML);
}

static inline void handle_api_telemetry() {
    if (!g_state_ptr) {
        g_web_server.sendHeader("Connection", "close");
        g_web_server.send(500, "application/json", "{\"error\":\"no_state\"}");
        return;
    }
    char buf[768];
    snprintf(
        buf, sizeof(buf),
        "{\"node_id\":\"%s\",\"role\":\"%s\",\"seq\":%lu,\"temp_c\":%.2f,\"raw_temp_c\":%.2f,\"temp_offset_c\":%.2f,"
        "\"humidity_pct\":%.2f,\"dew_point_c\":%.2f,\"door_dist_cm\":%.2f,\"light_lux\":%.1f,"
        "\"pir_motion\":%d,\"condensation_leak\":%.1f,\"compressor_vib_rms\":%.3f,"
        "\"dht20_ok\":%d,\"ultrasonic_ok\":%d,\"imu_hw_ok\":%d,\"fault_injected\":%d,\"demo_calib_active\":%d,"
        "\"tinyml_code\":%d,\"tinyml_label\":\"%s\",\"tinyml_100x_us\":%lu,\"tinyml_infer_us\":%.2f,"
        "\"espnow_loss_pct\":%.2f,\"fan_relay\":%d,\"door_servo_angle\":%d,\"fw_version\":\"%s\"}",
        NODE_ID,
        NODE_ROLE_NAME,
        static_cast<unsigned long>(g_state_ptr->seq),
        g_state_ptr->temp_c,
        g_state_ptr->raw_temp_c,
        g_state_ptr->temp_offset_c,
        g_state_ptr->humidity_pct,
        g_state_ptr->dew_point_c,
        g_state_ptr->door_dist_cm,
        g_state_ptr->light_lux,
        g_state_ptr->pir_motion,
        g_state_ptr->condensation_leak,
        g_state_ptr->compressor_vib_rms,
        g_state_ptr->dht20_ok,
        g_state_ptr->ultrasonic_ok,
        g_state_ptr->imu_hw_ok,
        g_state_ptr->fault_injected,
        g_state_ptr->demo_calib_active,
        g_state_ptr->tinyml_code,
        g_state_ptr->tinyml_label,
        static_cast<unsigned long>(g_state_ptr->tinyml_100x_us),
        g_state_ptr->tinyml_infer_us,
        g_state_ptr->espnow_loss_pct,
        g_state_ptr->fan_relay,
        g_state_ptr->door_servo_angle,
        FIRMWARE_VERSION
    );
    g_web_server.sendHeader("Connection", "close");
    g_web_server.send(200, "application/json", buf);
}

static inline int parse_json_int_or_bool(const String& body, const char* key, int default_val, int true_val = 1) {
    int key_idx = body.indexOf(key);
    if (key_idx < 0) {
        return default_val;
    }
    int colon = body.indexOf(':', key_idx);
    if (colon < 0) {
        return default_val;
    }
    String tail = body.substring(colon + 1);
    tail.trim();
    if (tail.startsWith("true") || tail.startsWith("TRUE")) {
        return true_val;
    }
    if (tail.startsWith("false") || tail.startsWith("FALSE")) {
        return 0;
    }
    return tail.toInt();
}

static inline void handle_api_control() {
    if (!g_state_ptr) {
        g_web_server.sendHeader("Connection", "close");
        g_web_server.send(500, "application/json", "{\"error\":\"no_state\"}");
        return;
    }
    String body = g_web_server.arg("plain");
    int new_fan = parse_json_int_or_bool(body, "\"fan_relay\"", g_state_ptr->fan_relay, 1);
    int new_servo = constrain(parse_json_int_or_bool(body, "\"door_servo_angle\"", g_state_ptr->door_servo_angle, 90), 0, 180);

    if (g_actuate_callback) {
        g_actuate_callback(new_fan, new_servo);
    }
    g_web_server.sendHeader("Connection", "close");
    g_web_server.send(200, "application/json", "{\"status\":\"ok\"}");
}

static inline void init_local_webserver(
    ColdChainState* state_ptr,
    void (*actuate_cb)(int fan_relay, int door_servo_angle)
) {
    g_state_ptr = state_ptr;
    g_actuate_callback = actuate_cb;

    WiFi.mode(WIFI_AP_STA);
    WiFi.setSleep(false);
    WiFi.setTxPower(WIFI_POWER_11dBm);
#if LOCK_ESPNOW_CHANNEL_1
    // Lock SoftAP to channel 1 for ESP-NOW
    WiFi.disconnect(false);
    WiFi.softAP(SOFTAP_SSID, SOFTAP_PASSWORD, ESPNOW_WIFI_CHANNEL);
    esp_wifi_set_promiscuous(true);
    esp_wifi_set_channel(ESPNOW_WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
    esp_wifi_set_promiscuous(false);
    Serial.print("[WebServer] Channel-1 Locked SoftAP Active (");
    Serial.print(SOFTAP_SSID);
    Serial.print(") IP: ");
    Serial.println(WiFi.softAPIP());
#else
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    uint32_t t0 = millis();
    while (WiFi.status() != WL_CONNECTED && (millis() - t0) < WIFI_CONNECT_TIMEOUT_MS) {
        delay(200);
    }

    if (WiFi.status() == WL_CONNECTED && WiFi.channel() == ESPNOW_WIFI_CHANNEL) {
        Serial.print("[WebServer] Connected STA on Ch 1 IP: ");
        Serial.println(WiFi.localIP());
    } else {
        WiFi.disconnect(false);
        WiFi.softAP(SOFTAP_SSID, SOFTAP_PASSWORD, ESPNOW_WIFI_CHANNEL);
        esp_wifi_set_channel(ESPNOW_WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
        Serial.print("[WebServer] SoftAP Active on Ch 1 (");
        Serial.print(SOFTAP_SSID);
        Serial.print(") IP: ");
        Serial.println(WiFi.softAPIP());
    }
#endif

    g_web_server.on("/", HTTP_GET, handle_root_page);
    g_web_server.on("/api/telemetry", HTTP_GET, handle_api_telemetry);
    g_web_server.on("/api/control", HTTP_POST, handle_api_control);
    g_web_server.enableDelay(false);
    g_web_server.begin();
}

static inline void poll_local_webserver() {
    g_web_server.handleClient();
}

#endif // __LOCAL_WEBSERVER_H__
