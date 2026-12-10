#!/usr/bin/env python3
"""
local iot gateway: serial/sim ingestion, ai inference, rpc bridge, coreiot sync, and telegram alerts.
  - hardware serial:   python gateway/main.py --port COM3
  - hardware measure:  python gateway/main.py --port COM3 --measure-hardware 50
  - simulator:         python gateway/main.py --simulate
  - benchmark:         python gateway/main.py --benchmark
"""

import os
import sys
import json
import time
import argparse
import threading
import requests
import yaml

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from database import EventDatabase
from ai_engine import GatewayAIEngine
from simulator import (
    ColdChainSimulator,
    run_chapter4_benchmark,
    run_real_hardware_measurement,
)
from web_dashboard import create_dashboard_app

try:
    import serial
except ImportError:
    serial = None

try:
    import paho.mqtt.client as mqtt
except ImportError:
    mqtt = None


def load_gateway_config(config_path: str) -> dict:
    """load gateway config"""
    example_path = os.path.join(BASE_DIR, "config.example.yaml")
    if os.path.exists(config_path):
        target_path = config_path
    else:
        print(f"[Gateway Config Warning] {config_path} not found -> Using template {example_path} (set env vars or copy config.example.yaml to config.yaml)")
        target_path = example_path
    with open(target_path, "r", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)

    if os.environ.get("COREIOT_ACCESS_TOKEN"):
        cfg.setdefault("coreiot", {})["access_token"] = os.environ["COREIOT_ACCESS_TOKEN"]
    if os.environ.get("TELEGRAM_BOT_TOKEN"):
        cfg.setdefault("telegram", {})["bot_token"] = os.environ["TELEGRAM_BOT_TOKEN"]
    if os.environ.get("TELEGRAM_CHAT_ID"):
        cfg.setdefault("telegram", {})["chat_id"] = os.environ["TELEGRAM_CHAT_ID"]
    if os.environ.get("TELEGRAM_CHAT_IDS"):
        raw_ids = [x.strip() for x in os.environ["TELEGRAM_CHAT_IDS"].split(",") if x.strip()]
        cfg.setdefault("telegram", {})["chat_ids"] = raw_ids
    return cfg


def _parse_telegram_chat_ids(tg_cfg: dict) -> list[str]:
    """get unique chat ids from config"""
    raw_sources = []
    if tg_cfg.get("chat_ids") is not None:
        raw_sources.append(tg_cfg.get("chat_ids"))
    if tg_cfg.get("chat_id") is not None:
        raw_sources.append(tg_cfg.get("chat_id"))

    chat_ids: list[str] = []
    seen: set[str] = set()
    for src in raw_sources:
        items = src if isinstance(src, (list, tuple)) else [src]
        for item in items:
            for part in str(item).split(","):
                cid = part.strip()
                if not cid or cid == "None" or "YOUR_TELEGRAM" in cid:
                    continue
                if cid not in seen:
                    seen.add(cid)
                    chat_ids.append(cid)
    return chat_ids


ALLOWED_RPC_METHODS = {"setFanRelay", "setDoorServo", "triggerOTA"}


def _normalize_rpc_param(method: str, params) -> int:
    if isinstance(params, dict):
        for key in ("value", "state", "enabled", "angle", "params"):
            if key in params:
                params = params[key]
                break
        else:
            params = 0

    if isinstance(params, bool):
        if method == "setDoorServo":
            return 90 if params else 0
        return 1 if params else 0
    if isinstance(params, str):
        s = params.strip().lower()
        if s in ("true", "on", "open"):
            return 90 if method == "setDoorServo" else 1
        if s in ("false", "off", "close", "closed", ""):
            return 0
        try:
            val = int(float(s))
        except ValueError:
            return 0
    else:
        try:
            val = int(params)
        except (TypeError, ValueError):
            return 0

    if method == "setDoorServo":
        if val == 1:
            return 90
        return max(0, min(180, val))
    return 1 if val else 0


class LocalIoTGateway:
    def __init__(self, config_path: str, serial_port: str | None = None, simulate: bool = False):
        self.cfg = load_gateway_config(config_path)

        self.port_name = serial_port or self.cfg["serial"]["port"]
        self.explicit_serial = serial_port is not None
        self.baudrate = int(self.cfg["serial"]["baudrate"])
        self.simulate = simulate
        self.forced_scenario: int | None = None

        self.db = EventDatabase()
        ai_cfg = self.cfg.get("ai_engine", {})
        self.ai_engine = GatewayAIEngine(
            window_size=int(ai_cfg.get("window_size", 15)),
            sample_interval_sec=float(ai_cfg.get("sample_interval_sec", 2.0)),
            enable_safety_guardrail=bool(ai_cfg.get("enable_safety_guardrail", True)),
            critical_temp_threshold_c=float(ai_cfg.get("critical_temp_threshold_c", 8.0)),
            door_open_cm_threshold=float(ai_cfg.get("door_open_cm_threshold", 10.0)),
            door_ajar_sec=float(ai_cfg.get("door_ajar_sec", 15.0)),
            door_max_loading_sec=float(ai_cfg.get("door_max_loading_sec", 30.0)),
            slope_warning_deg_min=float(ai_cfg.get("slope_warning_deg_min", 0.35)),
        )
        self.simulator = ColdChainSimulator()
        self.device_fan_relay: int = 0
        self.device_door_servo_angle: int = 0
        self.last_rpc_ack: dict | None = None
        self.serial_conn = None
        self._serial_tx_lock = threading.Lock()
        self._last_rpc_sent: dict[str, tuple[int, float]] = {}
        self._reported_fw_version: str | None = None
        self.mqtt_client = None
        self.mqtt_connected = False
        self.last_cloud_pub_ts = 0.0
        self.last_published_status_code: int | None = None
        self.last_telegram_by_code: dict[int, float] = {}
        self.latest_packet: dict = {}
        self.running = True

    def init_mqtt(self):
        if mqtt is None:
            return
        broker = self.cfg["coreiot"]["broker"]
        port = int(self.cfg["coreiot"]["port"])
        token = self.cfg["coreiot"]["access_token"]

        try:
            self.mqtt_client = mqtt.Client(
                mqtt.CallbackAPIVersion.VERSION2,
                client_id=f"COLDCHAIN_EDGE_GATEWAY_{os.getpid()}",
            )
            self.mqtt_client.username_pw_set(token)
            self.mqtt_client.on_connect = self._on_mqtt_connect
            self.mqtt_client.on_disconnect = self._on_mqtt_disconnect
            self.mqtt_client.on_message = self._on_mqtt_message
            self.mqtt_client.connect_async(broker, port, keepalive=60)
            self.mqtt_client.loop_start()
            print(f"[Gateway] Connecting to CoreIOT ({broker}:{port})...")
        except Exception as exc:
            print(f"[Gateway] CoreIOT offline mode ({type(exc).__name__})")

    def _on_mqtt_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code == 0:
            self.mqtt_connected = True
            self.last_cloud_pub_ts = 0.0
            print("[Gateway] Connected to CoreIOT (app.coreiot.io)")
            client.subscribe("v1/devices/me/rpc/request/+")
            client.subscribe("v1/gateway/rpc")
            client.publish(
                "v1/gateway/connect",
                json.dumps({"device": self.cfg["coreiot"]["device_name"]}),
            )

    def _on_mqtt_disconnect(self, client, userdata, flags, reason_code, properties):
        self.mqtt_connected = False
        print(f"[Gateway] Disconnected from CoreIOT (reason={reason_code})")

    def _dispatch_coreiot_rpc(self, method: str, params):
        """Handle CoreIOT RPC query/control methods uniformly for device and gateway topics."""
        norm_method = method.strip()
        norm_lower = norm_method.lower()
        if norm_lower in ("getstatefan", "getfan", "getfanrelay"):
            return bool(self.device_fan_relay)
        if norm_lower in ("getstatedoor", "getdoor", "getdoorservo", "getservo"):
            return bool(self.device_door_servo_angle > 0)

        alias_map = {
            "setfanrelay": "setFanRelay",
            "setstatefan": "setFanRelay",
            "setfan": "setFanRelay",
            "setdoorservo": "setDoorServo",
            "setstatedoor": "setDoorServo",
            "setdoor": "setDoorServo",
            "setservo": "setDoorServo",
            "triggerota": "triggerOTA",
        }
        mapped_method = alias_map.get(norm_lower, norm_method)
        resp_data = self.send_rpc_to_device(mapped_method, params, deduplicate=False)
        if resp_data.get("status") == "REJECTED_METHOD":
            print(f"[CoreIOT RPC WARNING] Unsupported method {method!r} (expected setFanRelay / setDoorServo / triggerOTA)")
        return resp_data

    def _on_mqtt_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            return

        if msg.topic.startswith("v1/devices/me/rpc/request/"):
            req_id = msg.topic.split("/")[-1]
            method = str(payload.get("method", ""))
            params = payload.get("params", 0)
            print(f"[CoreIOT RPC RX] topic={msg.topic} method={method!r} params={params!r}")
            resp_data = self._dispatch_coreiot_rpc(method, params)
            client.publish(f"v1/devices/me/rpc/response/{req_id}", json.dumps(resp_data), qos=1)
        elif msg.topic == "v1/gateway/rpc":
            dev_name = payload.get("device", self.cfg["coreiot"].get("device_name", "COLD_ROOM_01"))
            data = payload.get("data", {})
            req_id = data.get("id")
            method = str(data.get("method", ""))
            params = data.get("params", 0)
            print(f"[CoreIOT RPC RX] topic=v1/gateway/rpc device={dev_name!r} method={method!r} params={params!r}")
            resp_data = self._dispatch_coreiot_rpc(method, params)
            if req_id is not None:
                client.publish(
                    "v1/gateway/rpc",
                    json.dumps({"device": dev_name, "id": req_id, "data": resp_data}),
                    qos=1,
                )

    def send_rpc_to_device(self, method: str, params, deduplicate: bool = False) -> dict:
        if method not in ALLOWED_RPC_METHODS:
            return {"method": method, "status": "REJECTED_METHOD"}

        norm_param = _normalize_rpc_param(method, params)
        now = time.time()
        if deduplicate and method in self._last_rpc_sent:
            prev_param, prev_ts = self._last_rpc_sent[method]
            if prev_param == norm_param and (now - prev_ts) < 3.0:
                return {"method": method, "params": norm_param, "status": "DEDUP_SKIPPED"}
        self._last_rpc_sent[method] = (norm_param, now)
        cmd_obj = {"method": method, "params": norm_param}

        if method == "setFanRelay":
            self.simulator.fan_relay = norm_param
            self.device_fan_relay = norm_param
            if self.latest_packet:
                self.latest_packet["fan_relay"] = norm_param
        elif method == "setDoorServo":
            self.simulator.door_servo_angle = norm_param
            self.device_door_servo_angle = norm_param
            if self.latest_packet:
                self.latest_packet["door_servo_angle"] = norm_param

        with self._serial_tx_lock:
            conn = self.serial_conn
            delivery_status = "SIMULATED_OK" if (self.simulate or conn is None) else "DISPATCHED_SERIAL"
            if conn and conn.is_open:
                try:
                    line = json.dumps(cmd_obj) + "\n"
                    conn.write(line.encode("utf-8"))
                    conn.flush()
                except Exception as exc:
                    delivery_status = f"SERIAL_ERROR ({type(exc).__name__})"
                    print(f"[Gateway RPC] Serial write error: {type(exc).__name__}")

        if self.mqtt_client and self.mqtt_connected:
            attr_values = {
                "fan_relay": self.device_fan_relay,
                "door_servo_angle": self.device_door_servo_angle,
            }
            publish_mode = str(self.cfg["coreiot"].get("publish_mode", "gateway")).lower()
            dev_name = str(self.cfg["coreiot"].get("device_name", "COLD_ROOM_01"))
            if publish_mode in ("device", "both"):
                self.mqtt_client.publish("v1/devices/me/attributes", json.dumps(attr_values), qos=1)
            if publish_mode in ("gateway", "both"):
                self.mqtt_client.publish("v1/gateway/attributes", json.dumps({dev_name: attr_values}), qos=1)
            self.last_cloud_pub_ts = 0.0
        print(f"[Gateway RPC] Dispatched -> {cmd_obj} ({delivery_status})")
        return {"method": method, "params": norm_param, "status": delivery_status}

    def send_telegram_alert(self, event: dict, pkt: dict, force: bool = False):
        """send telegram alert with cooldown"""
        tg_cfg = self.cfg.get("telegram", {})
        if not tg_cfg.get("enabled", True) and not force:
            return
        if not force and tg_cfg.get("suppress_when_cloud_connected", False) and self.mqtt_connected:
            print("[Telegram] Deferred to CoreIOT Cloud RuleChain (suppress_when_cloud_connected=true)")
            return

        status_code = int(event.get("status_code", pkt.get("ai_status_code", 0)))
        now = time.time()
        cooldown = float(tg_cfg.get("cooldown_sec", 15.0))
        last_ts = self.last_telegram_by_code.get(status_code, 0.0)
        if not force and (now - last_ts) < cooldown:
            return
        self.last_telegram_by_code[status_code] = now

        bot_token = str(tg_cfg.get("bot_token", "YOUR_TELEGRAM_BOT_TOKEN")).strip()
        chat_ids = _parse_telegram_chat_ids(tg_cfg)

        node_id = event.get("node_id", pkt.get("node_id", "COLD_ROOM_01"))
        root_cause = event.get("root_cause", pkt.get("ai_diagnosis", "ANOMALY"))
        temp_c = float(event.get("peak_temp_c", pkt.get("temp_c", 0.0)))
        slope = float(event.get("temp_slope_deg_min", pkt.get("temp_slope_deg_min", 0.0)))
        ettt_min = float(pkt.get("ettt_min", -1.0))
        ettt_str = f"{ettt_min:.1f} min" if ettt_min >= 0.0 else "N/A"
        action = event.get("recommended_action", "Autonomous RPC actuation triggered")

        msg_text = (
            f"*COLD-CHAIN ALERT*\n"
            f"• *Node:* `{node_id}`\n"
            f"• *AI Root Cause:* `{root_cause}`\n"
            f"• *Chamber Temp:* `{temp_c:.2f} °C`\n"
            f"• *Thermal Slope (dT/dt):* `+{slope:.2f} °C/min`\n"
            f"• *Est. Time to 8°C (ETTT):* `{ettt_str}`\n"
            f"• *Mitigation:* _{action}_"
        )

        def _worker():
            if not bot_token or "YOUR_TELEGRAM" in bot_token or not chat_ids:
                print(
                    f"[Telegram] Alert formatted (set real bot_token and chat_ids/chat_id in gateway/config.yaml): "
                    f"{root_cause} | Temp={temp_c:.2f}C | Slope=+{slope:.2f}C/min"
                )
                return

            url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
            for cid in chat_ids:
                try:
                    resp = requests.post(
                        url,
                        json={"chat_id": cid, "text": msg_text, "parse_mode": "Markdown"},
                        timeout=4,
                    )
                    if resp.status_code == 200:
                        print(f"[Telegram] Sent alert to chat {cid} (HTTP 200)")
                    else:
                        err_desc = resp.text[:120]
                        try:
                            err_desc = resp.json().get("description", err_desc)
                        except Exception:
                            pass
                        print(f"[Telegram] Failed for chat {cid} (HTTP {resp.status_code}: {err_desc})")
                except Exception as exc:
                    print(f"[Telegram] Failed HTTP request for chat {cid} ({type(exc).__name__})")

        threading.Thread(target=_worker, daemon=True).start()

    def publish_to_coreiot(self, enriched_pkt: dict):
        """Adaptive publish interval (30s normal / 2s anomaly)."""
        now = time.time()
        status_code = int(enriched_pkt.get("ai_status_code", 0))
        normal_interval = float(self.cfg["coreiot"]["normal_publish_interval_sec"])
        anomaly_interval = float(self.cfg["coreiot"]["anomaly_publish_interval_sec"])
        required_interval = anomaly_interval if (status_code >= 1 or status_code == -1) else normal_interval
        state_changed = (self.last_published_status_code is not None and status_code != self.last_published_status_code)

        if (not state_changed) and (now - self.last_cloud_pub_ts) < required_interval:
            return

        if not (self.mqtt_client and self.mqtt_connected):
            return

        self.last_cloud_pub_ts = now
        self.last_published_status_code = status_code

        # Sync firmware attributes
        fw_ver = str(enriched_pkt.get("fw_version", "")).strip()
        if fw_ver and fw_ver != self._reported_fw_version:
            self._reported_fw_version = fw_ver
            fw_attrs = {
                "current_fw_title": str(enriched_pkt.get("fw_title", "yolo_uno_coldchain")),
                "current_fw_version": fw_ver,
                "fw_state": "UPDATED",
            }
            pub_mode = str(self.cfg["coreiot"].get("publish_mode", "gateway")).lower()
            d_name = str(self.cfg["coreiot"].get("device_name", "COLD_ROOM_01"))
            if pub_mode in ("device", "both"):
                self.mqtt_client.publish("v1/devices/me/attributes", json.dumps(fw_attrs), qos=1)
            if pub_mode in ("gateway", "both"):
                self.mqtt_client.publish("v1/gateway/attributes", json.dumps({d_name: fw_attrs}), qos=1)

        # Use window averages during sensor fault
        safe_temp = enriched_pkt.get("temp_mean", 0.0) if status_code == -1 else enriched_pkt.get("temp_c", 0.0)
        safe_hum = enriched_pkt.get("humidity_mean", 0.0) if status_code == -1 else enriched_pkt.get("humidity_pct", 0.0)

        telemetry_payload = {
            "source_node": enriched_pkt.get("node_id", "NODE_DOOR"),
            "temperature": safe_temp,
            "humidity": safe_hum,
            "dew_point_c": enriched_pkt.get("dew_point_c", 0.0),
            "temp_slope_deg_min": enriched_pkt.get("temp_slope_deg_min", 0.0),
            "door_dist_cm": max(0.0, float(enriched_pkt.get("door_dist_cm", 0.0))),
            "door_open_sec": enriched_pkt.get("door_open_sec", 0.0),
            "light_lux": enriched_pkt.get("light_lux", 0.0),
            "pir_motion": enriched_pkt.get("pir_motion", 0),
            "compressor_vib_rms": enriched_pkt.get("compressor_vib_rms", 0.0),
            "rf_pred_code": enriched_pkt.get("rf_pred_code", status_code),
            "ai_status_code": status_code,
            "ai_diagnosis": enriched_pkt.get("ai_diagnosis", "NORMAL_OPERATION"),
            "sensor_fault_reason": enriched_pkt.get("sensor_fault_reason", "NONE"),
            "ettt_min": enriched_pkt.get("ettt_min", -1.0),
            "fan_relay": self.device_fan_relay,
            "door_servo_angle": self.device_door_servo_angle,
        }

        publish_mode = str(self.cfg["coreiot"].get("publish_mode", "gateway")).lower()
        dev_name = str(self.cfg["coreiot"].get("device_name", "COLD_ROOM_01"))

        if publish_mode in ("device", "both"):
            self.mqtt_client.publish("v1/devices/me/telemetry", json.dumps(telemetry_payload), qos=1)
        if publish_mode in ("gateway", "both"):
            gw_payload = {
                dev_name: [{
                    "ts": int(now * 1000),
                    "values": telemetry_payload,
                }]
            }
            self.mqtt_client.publish("v1/gateway/telemetry", json.dumps(gw_payload), qos=1)

    def handle_incoming_packet(self, raw_pkt: dict):
        if "fan_relay" in raw_pkt:
            self.device_fan_relay = int(raw_pkt["fan_relay"])
        if "door_servo_angle" in raw_pkt:
            self.device_door_servo_angle = int(raw_pkt["door_servo_angle"])

        prev_status_code = self.db.last_status_code
        enriched = self.ai_engine.analyze_packet(raw_pkt)
        event = self.db.record_telemetry(enriched)
        self.latest_packet = enriched

        if event is not None:
            print(f"[ALERT] Recorded Event #{event['id']}: {event['root_cause']} "
                  f"(Temp={event['peak_temp_c']}C, Slope=+{event['temp_slope_deg_min']}C/min)")
            if event["status_code"] == 2 and self.device_door_servo_angle != 0:
                self.send_rpc_to_device("setDoorServo", 0, deduplicate=True)
            elif event["status_code"] == 3 and self.device_fan_relay != 1:
                self.send_rpc_to_device("setFanRelay", 1, deduplicate=True)
            self.send_telegram_alert(event, enriched)
        elif self.simulate and prev_status_code == 3 and int(enriched.get("ai_status_code", 0)) != 3 and self.device_fan_relay == 1:
            self.send_rpc_to_device("setFanRelay", 0, deduplicate=True)

        self.publish_to_coreiot(enriched)

    def ingestion_loop(self):
        if not self.simulate and serial is not None:
            try:
                self.serial_conn = serial.Serial(self.port_name, self.baudrate, timeout=1.0)
                print(f"[Gateway] Opened USB Serial port {self.port_name} @ {self.baudrate} bps")
            except Exception as exc:
                if self.explicit_serial:
                    print(f"[Gateway ERROR] Explicit Serial port {self.port_name} unavailable ({exc}); will retry every 2s...")
                else:
                    print(f"[Gateway WARNING] Default Serial port {self.port_name} unavailable ({exc}) -> Running Simulation mode (pass --port COMx for hardware).")
                    self.simulate = True

        while self.running:
            if self.simulate:
                pkt = self.simulator.next_packet(scenario_id=self.forced_scenario)
                self.handle_incoming_packet(pkt)
                time.sleep(2.0)
            elif self.serial_conn is None or not self.serial_conn.is_open:
                try:
                    self.serial_conn = serial.Serial(self.port_name, self.baudrate, timeout=1.0)
                    print(f"[Gateway] Reconnected USB Serial port {self.port_name}")
                except Exception:
                    time.sleep(2.0)
            else:
                try:
                    raw_line = self.serial_conn.readline().decode("utf-8", errors="ignore").strip()
                    if raw_line.startswith("[OTA]") or "Brownout" in raw_line or "Guru Meditation" in raw_line or "rst:" in raw_line:
                        print(f"[NODE_DOOR] {raw_line}")
                    elif raw_line.startswith("{") and raw_line.endswith("}"):
                        pkt = json.loads(raw_line)
                        if "rpc_ack" in pkt:
                            self.last_rpc_ack = pkt
                            if "fan_relay" in pkt:
                                self.device_fan_relay = int(pkt["fan_relay"])
                            if "door_servo_angle" in pkt:
                                self.device_door_servo_angle = int(pkt["door_servo_angle"])
                            print(f"[Gateway RPC ACK] Hardware confirmed -> {pkt}")
                        elif "temp_c" in pkt:
                            self.handle_incoming_packet(pkt)
                except Exception as exc:
                    print(f"[Gateway] Serial read error ({type(exc).__name__}) -> Attempting reconnect...")
                    with self._serial_tx_lock:
                        try:
                            if self.serial_conn is not None:
                                self.serial_conn.close()
                        except Exception:
                            pass
                        self.serial_conn = None
                    time.sleep(1.0)


def main():
    parser = argparse.ArgumentParser(description="Cold-Chain Local IoT Gateway")
    parser.add_argument("--port", type=str, default=None, help="Serial COM port (e.g., COM3)")
    parser.add_argument("--simulate", action="store_true", help="Run 4-scenario simulator without hardware")
    parser.add_argument(
        "--benchmark",
        action="store_true",
        help="Run 100-trial Simulation Pipeline Verification (synthetic input) and exit",
    )
    parser.add_argument(
        "--measure-hardware",
        type=int,
        default=0,
        metavar="N",
        help="Collect N live hardware trials from COM port with zero rng calls and export table_4_1_real_metrics.md",
    )
    args = parser.parse_args()

    cfg_path = os.path.join(BASE_DIR, "config.yaml")
    gw = LocalIoTGateway(cfg_path, serial_port=args.port, simulate=args.simulate)

    if args.measure_hardware > 0:
        res = run_real_hardware_measurement(gw, ROOT_DIR, num_trials=args.measure_hardware)
        print(f"[Hardware Logger] Completed {res['trials']} live hardware trials!")
        print(f"[Hardware Logger] Raw trials CSV: {res['raw_csv_path']}")
        print(f"[Hardware Logger] Summary table:  {res['md_path']}")
        return

    if args.benchmark:
        print("[Simulation Verifier] Running 100-trial Simulation Pipeline Verification (Synthetic Input)...")
        sim_db_path = os.path.join(BASE_DIR, "simulation_benchmark.db")
        if os.path.exists(sim_db_path):
            os.remove(sim_db_path)
        sim_db = EventDatabase(db_path=sim_db_path)
        res = run_chapter4_benchmark(gw.ai_engine, sim_db, ROOT_DIR, num_trials=100)
        print(
            f"[Simulation Verifier] Completed {res['trials']} trials | "
            f"Raw RF: {res['raw_rf_accuracy_pct']}% | "
            f"Debounced RF (N=3): {res['debounced_rf_accuracy_pct']}% | "
            f"RF + Debounce + Guardrail: {res['accuracy_pct']}%"
        )
        print(f"[Simulation Verifier] Saved CSV table to: {res['csv_path']}")
        print(f"[Simulation Verifier] Saved Markdown table to: {res['md_path']}")
        print(f"[Simulation Verifier] Saved Anomaly Audit Log to: {res['events_csv']}")
        for m in res["metrics"]:
            print(f"  - {m['Metric']}: Mean={m['Mean']}, Min={m['Min']}, Max={m['Max']} [{m['Status']}]")
        return

    gw.init_mqtt()
    worker = threading.Thread(target=gw.ingestion_loop, daemon=True)
    worker.start()

    app = create_dashboard_app(gw)
    host = gw.cfg["web_dashboard"]["host"]
    port = int(gw.cfg["web_dashboard"]["port"])
    print(f"[Gateway UI] Dashboard running at http://localhost:{port}")
    app.run(host=host, port=port, debug=False)


if __name__ == "__main__":
    main()
