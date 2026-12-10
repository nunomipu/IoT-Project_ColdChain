#ifndef __ESPNOW_COMM_H__
#define __ESPNOW_COMM_H__

// 3-node esp-now star link (chamber, compressor, door)

#include <Arduino.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <esp_now.h>
#include "config.h"

#define ESPNOW_NODE_CHAMBER     1
#define ESPNOW_NODE_YOLOBIT_VIB 3

typedef struct __attribute__((packed)) {
    uint8_t node_type;        // 1 = chamber, 3 = compressor
    uint32_t seq_id;
    float temp_c;
    float raw_temp_c;
    float temp_offset_c;
    float humidity_pct;
    float light_lux;
    float vib_rms;
    float condensation_leak;
    uint8_t hw_ok;            // 1 = i2c sensor read ok
    uint8_t fault_injected;   // 1 = button a fault active
    uint8_t crc;
} espnow_telemetry_pkt_t;

static portMUX_TYPE g_espnow_mux = portMUX_INITIALIZER_UNLOCKED;
static volatile uint32_t g_espnow_rx_count = 0;
static volatile uint32_t g_espnow_lost_count = 0;
static volatile int8_t   g_espnow_last_rssi = 0;
static volatile bool     g_espnow_new_pkt = false;

// chamber peer (node_type == 1)
static volatile uint32_t g_chamber_last_seq = 0;
static volatile uint32_t g_chamber_last_rx_ms = 0;
static espnow_telemetry_pkt_t g_chamber_latest_pkt = {
    ESPNOW_NODE_CHAMBER, 0, 3.0f, 3.0f, 0.0f, 80.0f, 10.0f, 0.0f, 12.0f, 0, 0, 0
};

// compressor vib peer (node_type == 3)
static volatile uint32_t g_vib_last_seq = 0;
static volatile uint32_t g_vib_last_rx_ms = 0;
static espnow_telemetry_pkt_t g_vib_latest_pkt = {
    ESPNOW_NODE_YOLOBIT_VIB, 0, 3.0f, 3.0f, 0.0f, 80.0f, 10.0f, 0.0f, 12.0f, 0, 0, 0
};

static uint8_t g_broadcast_mac[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

static inline uint8_t compute_espnow_crc(const espnow_telemetry_pkt_t* pkt) {
    const uint8_t* bytes = reinterpret_cast<const uint8_t*>(pkt);
    uint8_t crc = 0x5A;
    for (size_t i = 0; i < sizeof(espnow_telemetry_pkt_t) - 1; ++i) {
        crc ^= bytes[i];
    }
    return crc;
}

#if ESP_ARDUINO_VERSION_MAJOR >= 3
static void on_espnow_data_recv(const esp_now_recv_info_t* recv_info, const uint8_t* incoming_data, int len) {
    int8_t rx_rssi = 0;
    if (recv_info && recv_info->rx_ctrl) {
        rx_rssi = recv_info->rx_ctrl->rssi;
    }
#else
static void on_espnow_data_recv(const uint8_t* mac_addr, const uint8_t* incoming_data, int len) {
    (void)mac_addr;
    int8_t rx_rssi = 0;
#endif
    if (len != sizeof(espnow_telemetry_pkt_t)) {
        return;
    }
    espnow_telemetry_pkt_t pkt;
    memcpy(&pkt, incoming_data, sizeof(espnow_telemetry_pkt_t));
    if (compute_espnow_crc(&pkt) != pkt.crc) {
        portENTER_CRITICAL_ISR(&g_espnow_mux);
        g_espnow_lost_count = g_espnow_lost_count + 1;
        portEXIT_CRITICAL_ISR(&g_espnow_mux);
        return;
    }

    uint32_t now_ms = millis();
    portENTER_CRITICAL_ISR(&g_espnow_mux);
    g_espnow_last_rssi = rx_rssi;
    if (pkt.node_type == ESPNOW_NODE_CHAMBER) {
        if (g_chamber_last_seq > 0 && pkt.seq_id > g_chamber_last_seq + 1) {
            g_espnow_lost_count = g_espnow_lost_count + (pkt.seq_id - g_chamber_last_seq - 1);
        }
        g_chamber_last_seq = pkt.seq_id;
        g_chamber_last_rx_ms = now_ms;
        g_chamber_latest_pkt = pkt;
        g_espnow_rx_count = g_espnow_rx_count + 1;
        g_espnow_new_pkt = true;
    } else if (pkt.node_type == ESPNOW_NODE_YOLOBIT_VIB) {
        if (g_vib_last_seq > 0 && pkt.seq_id > g_vib_last_seq + 1) {
            g_espnow_lost_count = g_espnow_lost_count + (pkt.seq_id - g_vib_last_seq - 1);
        }
        g_vib_last_seq = pkt.seq_id;
        g_vib_last_rx_ms = now_ms;
        g_vib_latest_pkt = pkt;
        g_espnow_rx_count = g_espnow_rx_count + 1;
        g_espnow_new_pkt = true;
    }
    portEXIT_CRITICAL_ISR(&g_espnow_mux);
}

static inline bool consume_espnow_new_pkt() {
    bool has_new = false;
    portENTER_CRITICAL(&g_espnow_mux);
    has_new = g_espnow_new_pkt;
    g_espnow_new_pkt = false;
    portEXIT_CRITICAL(&g_espnow_mux);
    return has_new;
}

static inline void copy_chamber_latest_pkt(espnow_telemetry_pkt_t* out_pkt) {
    portENTER_CRITICAL(&g_espnow_mux);
    *out_pkt = g_chamber_latest_pkt;
    portEXIT_CRITICAL(&g_espnow_mux);
}

static inline void copy_vib_latest_pkt(espnow_telemetry_pkt_t* out_pkt) {
    portENTER_CRITICAL(&g_espnow_mux);
    *out_pkt = g_vib_latest_pkt;
    portEXIT_CRITICAL(&g_espnow_mux);
}

static inline bool init_espnow_comm(bool lock_channel_1 = true) {
    if (lock_channel_1) {
        WiFi.mode(WIFI_STA);
        WiFi.setTxPower(WIFI_POWER_11dBm);
        WiFi.disconnect(false);
        esp_wifi_set_promiscuous(true);
        esp_wifi_set_channel(ESPNOW_WIFI_CHANNEL, WIFI_SECOND_CHAN_NONE);
        esp_wifi_set_promiscuous(false);
    }

    if (esp_now_init() != ESP_OK) {
        Serial.println("[ESP-NOW] Initialization failed!");
        return false;
    }
    esp_now_register_recv_cb(on_espnow_data_recv);

    esp_now_peer_info_t peerInfo = {};
    memcpy(peerInfo.peer_addr, g_broadcast_mac, 6);
    peerInfo.channel = 0;
    peerInfo.encrypt = false;
    if (!esp_now_is_peer_exist(g_broadcast_mac)) {
        esp_now_add_peer(&peerInfo);
    }
#ifdef ESP_ARDUINO_VERSION_MAJOR
    Serial.printf(
        "[ESP-NOW] Ready on Wi-Fi Channel %d | Arduino Core v%d (RSSI=%s)\n",
        static_cast<int>(WiFi.channel()),
        ESP_ARDUINO_VERSION_MAJOR,
        (ESP_ARDUINO_VERSION_MAJOR >= 3) ? "LIVE" : "N/A"
    );
#else
    Serial.printf("[ESP-NOW] Ready on Wi-Fi Channel %d (RSSI=N/A)\n", static_cast<int>(WiFi.channel()));
#endif
    return true;
}

static inline void send_espnow_star_packet(
    uint8_t node_type,
    uint32_t seq_id,
    float temp_c,
    float raw_temp_c,
    float temp_offset_c,
    float humidity_pct,
    float light_lux,
    float vib_rms,
    float condensation_leak,
    uint8_t hw_ok,
    uint8_t fault_injected
) {
    espnow_telemetry_pkt_t pkt;
    pkt.node_type = node_type;
    pkt.seq_id = seq_id;
    pkt.temp_c = temp_c;
    pkt.raw_temp_c = raw_temp_c;
    pkt.temp_offset_c = temp_offset_c;
    pkt.humidity_pct = humidity_pct;
    pkt.light_lux = light_lux;
    pkt.vib_rms = vib_rms;
    pkt.condensation_leak = condensation_leak;
    pkt.hw_ok = hw_ok;
    pkt.fault_injected = fault_injected;
    pkt.crc = compute_espnow_crc(&pkt);

    esp_err_t res = esp_now_send(g_broadcast_mac, reinterpret_cast<const uint8_t*>(&pkt), sizeof(pkt));
    if (res == ESP_OK) {
        g_espnow_rx_count = g_espnow_rx_count + 1;
    } else {
        g_espnow_lost_count = g_espnow_lost_count + 1;
    }
}

static inline bool is_chamber_peer_active(uint32_t now_ms) {
    return (g_chamber_last_rx_ms > 0) && ((now_ms - g_chamber_last_rx_ms) <= ESPNOW_PEER_TIMEOUT_MS);
}

static inline bool is_vib_peer_active(uint32_t now_ms) {
    return (g_vib_last_rx_ms > 0) && ((now_ms - g_vib_last_rx_ms) <= ESPNOW_PEER_TIMEOUT_MS);
}

static inline float get_espnow_packet_loss_pct() {
    uint32_t total = g_espnow_rx_count + g_espnow_lost_count;
    if (total == 0) {
        return 0.0f;
    }
    return (100.0f * static_cast<float>(g_espnow_lost_count)) / static_cast<float>(total);
}

#endif // __ESPNOW_COMM_H__
