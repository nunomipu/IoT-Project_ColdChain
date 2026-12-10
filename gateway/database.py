#!/usr/bin/env python3
"""sqlite storage and csv export for gateway telemetry and anomaly events."""

import os
import csv
import sqlite3
from contextlib import closing
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "coldchain_events.db")


class EventDatabase:
    def __init__(self, db_path: str = DB_PATH, max_telemetry_rows: int = 5000):
        self.db_path = db_path
        self.max_telemetry_rows = max_telemetry_rows
        self.insert_counter = 0
        self.last_status_code = 0
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def _init_db(self):
        with closing(self._get_conn()) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("""
                CREATE TABLE IF NOT EXISTS telemetry_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp TEXT NOT NULL,
                    node_id TEXT,
                    seq INTEGER,
                    temp_c REAL,
                    humidity_pct REAL,
                    dew_point_c REAL,
                    temp_slope_deg_min REAL,
                    door_dist_cm REAL,
                    door_open_sec REAL,
                    light_lux REAL,
                    pir_motion INTEGER,
                    vib_rms REAL,
                    ai_status_code INTEGER,
                    ai_diagnosis TEXT,
                    gateway_ai_infer_ms REAL,
                    espnow_loss_pct REAL
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS anomaly_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_time TEXT NOT NULL,
                    node_id TEXT NOT NULL,
                    status_code INTEGER NOT NULL,
                    root_cause TEXT NOT NULL,
                    peak_temp_c REAL NOT NULL,
                    temp_slope_deg_min REAL NOT NULL,
                    humidity_pct REAL NOT NULL,
                    door_open_sec REAL NOT NULL,
                    recommended_action TEXT NOT NULL
                )
            """)
            conn.commit()

    def record_telemetry(self, pkt: dict) -> dict | None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        status_code = int(pkt.get("ai_status_code", 0))
        diagnosis = str(pkt.get("ai_diagnosis", "NORMAL_OPERATION"))
        fault_reason = str(pkt.get("sensor_fault_reason", "NONE"))

        with closing(self._get_conn()) as conn:
            conn.execute("""
                INSERT INTO telemetry_log (
                    timestamp, node_id, seq, temp_c, humidity_pct, dew_point_c,
                    temp_slope_deg_min, door_dist_cm, door_open_sec, light_lux,
                    pir_motion, vib_rms, ai_status_code, ai_diagnosis,
                    gateway_ai_infer_ms, espnow_loss_pct
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                now_str,
                pkt.get("node_id", "COLD_ROOM_01"),
                int(pkt.get("seq", 0)),
                float(pkt.get("temp_c", 0.0)),
                float(pkt.get("humidity_pct", 0.0)),
                float(pkt.get("dew_point_c", 0.0)),
                float(pkt.get("temp_slope_deg_min", 0.0)),
                float(pkt.get("door_dist_cm", 0.0)),
                float(pkt.get("door_open_sec", 0.0)),
                float(pkt.get("light_lux", 0.0)),
                int(pkt.get("pir_motion", 0)),
                float(pkt.get("compressor_vib_rms", 0.14)),
                status_code,
                diagnosis,
                float(pkt.get("gateway_ai_infer_ms", 0.0)),
                float(pkt.get("espnow_loss_pct", 0.0)),
            ))

            event_created = None
            if (status_code >= 2 or status_code == -1) and self.last_status_code != status_code:
                if status_code == -1:
                    root_cause_str = f"SENSOR_FAULT ({fault_reason})"
                    action = "Inspect I2C/GPIO sensor wiring (DHT20 / Ultrasonic / Yolo:Bit IMU)"
                elif status_code == 2:
                    root_cause_str = diagnosis
                    action = "Auto-close Door Servo (0 deg) & set RGB NeoPixel RED alarm"
                else:
                    root_cause_str = diagnosis
                    action = "Activate auxiliary cooling fan relay (ON) & schedule compressor inspection"

                cur = conn.execute("""
                    INSERT INTO anomaly_events (
                        event_time, node_id, status_code, root_cause,
                        peak_temp_c, temp_slope_deg_min, humidity_pct,
                        door_open_sec, recommended_action
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    now_str,
                    pkt.get("node_id", "COLD_ROOM_01"),
                    status_code,
                    root_cause_str,
                    float(pkt.get("temp_c", 0.0)),
                    float(pkt.get("temp_slope_deg_min", 0.0)),
                    float(pkt.get("humidity_pct", 0.0)),
                    float(pkt.get("door_open_sec", 0.0)),
                    action,
                ))
                event_created = {
                    "id": cur.lastrowid,
                    "event_time": now_str,
                    "node_id": pkt.get("node_id", "COLD_ROOM_01"),
                    "status_code": status_code,
                    "root_cause": root_cause_str,
                    "peak_temp_c": float(pkt.get("temp_c", 0.0)),
                    "temp_slope_deg_min": float(pkt.get("temp_slope_deg_min", 0.0)),
                    "humidity_pct": float(pkt.get("humidity_pct", 0.0)),
                    "door_open_sec": float(pkt.get("door_open_sec", 0.0)),
                    "recommended_action": action,
                }

            self.insert_counter += 1
            if self.insert_counter % 100 == 0:
                conn.execute("""
                    DELETE FROM telemetry_log
                    WHERE id NOT IN (
                        SELECT id FROM telemetry_log ORDER BY id DESC LIMIT ?
                    )
                """, (self.max_telemetry_rows,))
            conn.commit()

        self.last_status_code = status_code
        return event_created

    def get_recent_events(self, limit: int = 30) -> list[dict]:
        with closing(self._get_conn()) as conn:
            rows = conn.execute(
                "SELECT * FROM anomaly_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return [dict(r) for r in rows]

    def get_recent_telemetry(self, limit: int = 40) -> list[dict]:
        with closing(self._get_conn()) as conn:
            rows = conn.execute(
                "SELECT * FROM telemetry_log ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
            return list(reversed([dict(r) for r in rows]))

    def export_events_to_csv(self, out_csv_path: str) -> str:
        events = self.get_recent_events(limit=500)
        os.makedirs(os.path.dirname(out_csv_path), exist_ok=True)
        fieldnames = [
            "id", "event_time", "node_id", "status_code", "root_cause",
            "peak_temp_c", "temp_slope_deg_min", "humidity_pct",
            "door_open_sec", "recommended_action"
        ]
        with open(out_csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            for ev in events:
                writer.writerow(ev)
        return out_csv_path
