#!/usr/bin/env python3
"""
4-scenario cold-chain simulator, synthetic pipeline benchmark, and hardware logger.
  - synthetic benchmark -> docs/benchmark_results/simulation_pipeline_verification.*
  - hardware logger (--measure-hardware N) -> docs/benchmark_results/table_4_1_real_metrics.md
"""

import os
import json
import time
import random
import numpy as np
import pandas as pd

SCENARIO_NAMES = {
    0: "NORMAL_OPERATION",
    1: "VALID_CARGO_LOADING",
    2: "ALARM_DOOR_AJAR_LEAK",
    3: "ALARM_COMPRESSOR_DEGRADATION",
    4: "SENSOR_FAULT",
}


class ColdChainSimulator:
    def __init__(self, seed: int = 42):
        self.rng = random.Random(seed)
        self.seq = 100
        self.fan_relay = 0
        self.door_servo_angle = 0
        self._last_scenario = -1
        self._step_in_scenario = 0
        self._running_temp = 3.0

    def next_packet(self, scenario_id: int | None = None) -> dict:
        self.seq += 1
        if scenario_id is None:
            scenario_id = (self.seq // 12) % 4

        if scenario_id != self._last_scenario:
            self._last_scenario = scenario_id
            self._step_in_scenario = 0
            if scenario_id == 0:
                self._running_temp = 2.95
            elif scenario_id == 1:
                self._running_temp = 3.60
            elif scenario_id == 2:
                self._running_temp = 4.60
            elif scenario_id == 3:
                self._running_temp = 4.25
            else:
                self._running_temp = 3.00
        else:
            self._step_in_scenario += 1

        ultrasonic_ok = 1
        dht20_ok = 1
        imu_hw_ok = 1

        if scenario_id == 0:
            self._running_temp = min(3.55, max(2.35, self._running_temp + self.rng.uniform(-0.04, 0.04)))
            temp_c = round(self._running_temp, 2)
            humidity_pct = round(self.rng.uniform(78.0, 83.5), 2)
            door_dist_cm = round(self.rng.uniform(3.2, 5.0), 2)
            light_lux = round(self.rng.uniform(4.0, 14.0), 1)
            door_open_sec = 0.0
            pir_motion = 0
            vib_rms = round(self.rng.uniform(0.11, 0.16), 3)
            condensation_leak = round(self.rng.uniform(8.0, 18.0), 1)
            temp_slope = round(self.rng.uniform(-0.04, 0.05), 3)
        elif scenario_id == 1:
            self._running_temp = min(5.80, self._running_temp + self.rng.uniform(0.02, 0.06))
            temp_c = round(self._running_temp, 2)
            humidity_pct = round(self.rng.uniform(82.0, 86.5), 2)
            door_dist_cm = round(self.rng.uniform(20.0, 48.0), 2)
            light_lux = round(self.rng.uniform(110.0, 220.0), 1)
            door_open_sec = round(min(26.0, 6.0 + self._step_in_scenario * 2.0), 1)
            pir_motion = 1
            vib_rms = round(self.rng.uniform(0.14, 0.22), 3)
            condensation_leak = round(self.rng.uniform(18.0, 30.0), 1)
            temp_slope = round(self.rng.uniform(0.85, 1.40), 3)
        elif scenario_id == 2:
            self._running_temp = min(9.60, self._running_temp + self.rng.uniform(0.06, 0.11))
            temp_c = round(self._running_temp, 2)
            humidity_pct = round(self.rng.uniform(89.0, 95.5), 2)
            door_dist_cm = round(self.rng.uniform(14.0, 42.0), 2)
            light_lux = round(self.rng.uniform(75.0, 190.0), 1)
            door_open_sec = round(34.0 + self._step_in_scenario * 2.0, 1)
            pir_motion = 0
            vib_rms = round(self.rng.uniform(0.12, 0.18), 3)
            condensation_leak = round(self.rng.uniform(45.0, 68.0), 1)
            temp_slope = round(self.rng.uniform(1.95, 3.20), 3)
        elif scenario_id == 4:
            # sensor fault: ultrasonic disconnected (-1.0 cm)
            temp_c = round(self.rng.uniform(2.6, 3.3), 2)
            humidity_pct = round(self.rng.uniform(79.0, 82.0), 2)
            door_dist_cm = -1.0
            light_lux = round(self.rng.uniform(6.0, 12.0), 1)
            door_open_sec = 0.0
            pir_motion = 0
            vib_rms = round(self.rng.uniform(0.12, 0.15), 3)
            condensation_leak = round(self.rng.uniform(10.0, 15.0), 1)
            temp_slope = round(self.rng.uniform(-0.02, 0.03), 3)
            ultrasonic_ok = 0
        else:
            self._running_temp = min(8.60, self._running_temp + self.rng.uniform(0.03, 0.06))
            temp_c = round(self._running_temp, 2)
            humidity_pct = round(self.rng.uniform(83.0, 89.5), 2)
            door_dist_cm = round(self.rng.uniform(3.0, 5.2), 2)
            light_lux = round(self.rng.uniform(5.0, 15.0), 1)
            door_open_sec = 0.0
            pir_motion = 0
            vib_rms = round(self.rng.uniform(0.42, 0.68), 3)
            condensation_leak = round(self.rng.uniform(64.0, 88.0), 1)
            temp_slope = round(self.rng.uniform(0.42, 1.10), 3)

        tinyml_code = -1 if scenario_id == 4 else scenario_id
        return {
            "node_id": "NODE_DOOR",
            "seq": self.seq,
            "temp_c": temp_c,
            "raw_temp_c": round(temp_c + 24.0, 2),
            "temp_offset_c": 24.0,
            "humidity_pct": humidity_pct,
            "door_dist_cm": door_dist_cm,
            "door_open_sec": door_open_sec,
            "light_lux": light_lux,
            "pir_motion": pir_motion,
            "condensation_leak": condensation_leak,
            "compressor_vib_rms": vib_rms,
            "temp_slope_deg_min": temp_slope,
            "dht20_ok": dht20_ok,
            "ultrasonic_ok": ultrasonic_ok,
            "imu_hw_ok": imu_hw_ok,
            "fault_injected": 1 if scenario_id == 3 else 0,
            "demo_calib_active": 1,
            "simulated_input": 1,
            "chamber_peer": 0,
            "vib_peer": 0,
            "tinyml_code": tinyml_code,
            "tinyml_label": SCENARIO_NAMES.get(scenario_id, "NORMAL_OPERATION"),
            "tinyml_100x_us": 0,
            "tinyml_infer_us": 0.0,
            "espnow_loss_pct": 0.0,
            "espnow_rssi": 0,
            "fan_relay": self.fan_relay,
            "door_servo_angle": self.door_servo_angle,
            "fw_version": "1.3.0-sim",
            "ground_truth_class": -1 if scenario_id == 4 else scenario_id,
        }


def run_chapter4_benchmark(ai_engine, db, root_dir: str, num_trials: int = 100) -> dict:
    """Run synthetic benchmark."""
    sim = ColdChainSimulator(seed=101)

    gateway_pipeline_ms_list = []
    gateway_infer_ms_list = []
    raw_rf_correct = 0
    debounced_rf_correct = 0
    guardrail_correct = 0

    for i in range(num_trials):
        scenario_id = (i * 4) // num_trials  # 4 scenario blocks (25 steps each)
        if i == 0 or ((i - 1) * 4) // num_trials != scenario_id:
            ai_engine.reset_window()
        raw_pkt = sim.next_packet(scenario_id=scenario_id)
        raw_pkt.pop("temp_slope_deg_min", None)

        t_start = time.perf_counter()
        enriched = ai_engine.analyze_packet(raw_pkt)
        db.record_telemetry(enriched)
        pipeline_ms = (time.perf_counter() - t_start) * 1000.0

        gateway_pipeline_ms_list.append(round(pipeline_ms, 3))
        gateway_infer_ms_list.append(round(float(enriched["gateway_ai_infer_ms"]), 3))

        if int(enriched["raw_rf_code"]) == scenario_id:
            raw_rf_correct += 1
        if int(enriched["rf_pred_code"]) == scenario_id:
            debounced_rf_correct += 1
        if int(enriched["ai_status_code"]) == scenario_id:
            guardrail_correct += 1

    raw_rf_acc_pct = round((raw_rf_correct / float(num_trials)) * 100.0, 2)
    debounced_rf_acc_pct = round((debounced_rf_correct / float(num_trials)) * 100.0, 2)
    guardrail_acc_pct = round((guardrail_correct / float(num_trials)) * 100.0, 2)

    pipe_mean = round(float(np.mean(gateway_pipeline_ms_list)), 3)
    pipe_min = round(float(np.min(gateway_pipeline_ms_list)), 3)
    pipe_max = round(float(np.max(gateway_pipeline_ms_list)), 3)

    infer_mean = round(float(np.mean(gateway_infer_ms_list)), 3)
    infer_min = round(float(np.min(gateway_infer_ms_list)), 3)
    infer_max = round(float(np.max(gateway_infer_ms_list)), 3)

    metrics_rows = [
        {
            "Metric": "Gateway Software Pipeline Time (AI + SQLite) (ms)",
            "Mean": pipe_mean,
            "Min": pipe_min,
            "Max": pipe_max,
            "Target_Requirement": "Mean < 50 ms (Max < 250 ms incl. SQLite fsync)",
            "Status": "PASS" if (pipe_mean < 50.0 and pipe_max < 250.0) else "WARN",
        },
        {
            "Metric": "Gateway Single-Packet Random Forest Inference Time (ms)",
            "Mean": infer_mean,
            "Min": infer_min,
            "Max": infer_max,
            "Target_Requirement": "Mean < 25 ms (Max < 60 ms)",
            "Status": "PASS" if (infer_mean < 25.0 and infer_max < 60.0) else "WARN",
        },
        {
            "Metric": "Synthetic Pipeline Raw RF Single-Frame Sanity Check (%)",
            "Mean": raw_rf_acc_pct,
            "Min": raw_rf_acc_pct,
            "Max": raw_rf_acc_pct,
            "Target_Requirement": ">= 90.0 % (Pipeline Sanity Check)",
            "Status": "PASS" if raw_rf_acc_pct >= 90.0 else "WARN",
        },
        {
            "Metric": "Simulation Debounced RF (N=3) Check (%)",
            "Mean": debounced_rf_acc_pct,
            "Min": debounced_rf_acc_pct,
            "Max": debounced_rf_acc_pct,
            "Target_Requirement": ">= 94.0 % (Pipeline Sanity Check)",
            "Status": "PASS" if debounced_rf_acc_pct >= 94.0 else "WARN",
        },
        {
            "Metric": "Synthetic Pipeline RF + Debounce + Guardrail Sanity Check (%)",
            "Mean": guardrail_acc_pct,
            "Min": guardrail_acc_pct,
            "Max": guardrail_acc_pct,
            "Target_Requirement": ">= 95.0 % (Pipeline Sanity Check)",
            "Status": "PASS" if guardrail_acc_pct >= 95.0 else "WARN",
        },
    ]

    out_dir = os.path.join(root_dir, "docs", "benchmark_results")
    os.makedirs(out_dir, exist_ok=True)
    csv_path = os.path.join(out_dir, "simulation_pipeline_verification.csv")
    md_path = os.path.join(out_dir, "simulation_pipeline_verification.md")
    events_csv = os.path.join(out_dir, "recorded_anomaly_events.csv")

    df = pd.DataFrame(metrics_rows)
    df.to_csv(csv_path, index=False)
    db.export_events_to_csv(events_csv)

    md_lines = [
        "# Simulation Pipeline Verification (Synthetic Input — NOT Chapter 4 Hardware Measurements)",
        "",
        "> **Note:** Synthetic test results from `ColdChainSimulator`, not hardware measurements. Connect Node 3 via USB Serial and run `python gateway/main.py --port COMx --measure-hardware 50` for real board metrics (`docs/benchmark_results/table_4_1_real_metrics.md`).",
        "",
        f"- **Total Synthetic Trials Executed:** `{num_trials}` (Across all 4 Cold-Chain Scenarios)",
        f"- **Raw RF Single-Frame (`raw_rf_code`) Accuracy:** `{raw_rf_acc_pct}%`",
        f"- **Debounced RF (`N=3` `rf_pred_code`) Accuracy:** `{debounced_rf_acc_pct}%`",
        f"- **RF + Debounce + Safety Guardrail Accuracy:** `{guardrail_acc_pct}%`",
        "",
        "| Metric | Mean | Min | Max | Target Requirement | Status |",
        "|---|---:|---:|---:|---|---|",
    ]
    for r in metrics_rows:
        md_lines.append(
            f"| {r['Metric']} | {r['Mean']} | {r['Min']} | {r['Max']} | {r['Target_Requirement']} | **{r['Status']}** |"
        )

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    return {
        "trials": num_trials,
        "raw_rf_accuracy_pct": raw_rf_acc_pct,
        "debounced_rf_accuracy_pct": debounced_rf_acc_pct,
        "pure_rf_accuracy_pct": debounced_rf_acc_pct,
        "accuracy_pct": guardrail_acc_pct,
        "csv_path": csv_path,
        "md_path": md_path,
        "events_csv": events_csv,
        "metrics": metrics_rows,
    }


def run_real_hardware_measurement(gateway, root_dir: str, num_trials: int = 50) -> dict:
    """Collect live hardware metrics via serial."""
    try:
        import serial
    except ImportError as exc:
        raise RuntimeError("pyserial is required for --measure-hardware") from exc

    ser = serial.Serial(gateway.port_name, gateway.baudrate, timeout=3.0)
    print(f"[Hardware Logger] Connected to physical Serial port {gateway.port_name} @ {gateway.baudrate} bps")
    print(f"[Hardware Logger] Collecting {num_trials} live hardware trials (zero synthetic/rng calls)...")

    raw_rows = []
    trial_idx = 0
    buffered_line: str | None = None

    try:
        while trial_idx < num_trials:
            if buffered_line is not None:
                line = buffered_line
                buffered_line = None
                t_serial_rx = time.perf_counter()
            else:
                ser.timeout = 3.0
                raw_bytes = ser.readline()
                t_serial_rx = time.perf_counter()
                if not raw_bytes:
                    continue
                line = raw_bytes.decode("utf-8", errors="ignore").strip()

            if not (line.startswith("{") and line.endswith("}")):
                continue

            try:
                pkt = json.loads(line)
            except Exception:
                continue

            if "temp_c" not in pkt or "rpc_ack" in pkt:
                continue

            enriched = gateway.ai_engine.analyze_packet(pkt)
            gateway.db.record_telemetry(enriched)
            gateway.latest_packet = enriched
            gateway_proc_ms = round((time.perf_counter() - t_serial_rx) * 1000.0, 3)

            fan_param = int(pkt.get("fan_relay", 0))
            rpc_cmd = json.dumps({"method": "setFanRelay", "params": fan_param}) + "\n"
            t_rpc_send = time.perf_counter()
            ser.write(rpc_cmd.encode("utf-8"))
            ser.flush()

            rpc_roundtrip_ms = -1.0
            deadline = time.perf_counter() + 1.5
            ser.timeout = 0.25
            while time.perf_counter() < deadline:
                ack_bytes = ser.readline()
                t_rpc_ack = time.perf_counter()
                if not ack_bytes:
                    continue
                ack_line = ack_bytes.decode("utf-8", errors="ignore").strip()
                if "\"rpc_ack\"" in ack_line and "setFanRelay" in ack_line:
                    rpc_roundtrip_ms = round((t_rpc_ack - t_rpc_send) * 1000.0, 3)
                    break
                elif ack_line.startswith("{") and "\"temp_c\"" in ack_line:
                    buffered_line = ack_line

            trial_idx += 1
            row = {
                "trial": trial_idx,
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "seq": int(pkt.get("seq", trial_idx)),
                "temp_c": float(pkt.get("temp_c", 0.0)),
                "raw_temp_c": float(pkt.get("raw_temp_c", pkt.get("temp_c", 0.0))),
                "humidity_pct": float(pkt.get("humidity_pct", 0.0)),
                "door_dist_cm": float(pkt.get("door_dist_cm", -1.0)),
                "compressor_vib_rms": float(pkt.get("compressor_vib_rms", 0.0)),
                "dht20_ok": int(pkt.get("dht20_ok", 0)),
                "ultrasonic_ok": int(pkt.get("ultrasonic_ok", 0)),
                "imu_hw_ok": int(pkt.get("imu_hw_ok", 0)),
                "chamber_peer": int(pkt.get("chamber_peer", 0)),
                "vib_peer": int(pkt.get("vib_peer", 0)),
                "tinyml_100x_us": int(pkt.get("tinyml_100x_us", 0)),
                "tinyml_infer_us": float(pkt.get("tinyml_infer_us", 0.0)),
                "espnow_loss_pct": float(pkt.get("espnow_loss_pct", 0.0)),
                "espnow_rssi": int(pkt.get("espnow_rssi", 0)),
                "gateway_ai_infer_ms": float(enriched["gateway_ai_infer_ms"]),
                "gateway_proc_ms": gateway_proc_ms,
                "rpc_roundtrip_ms": rpc_roundtrip_ms,
                "rf_pred_code": int(enriched["rf_pred_code"]),
                "ai_status_code": int(enriched["ai_status_code"]),
            }
            raw_rows.append(row)
            print(
                f"  [Trial {trial_idx}/{num_trials}] seq={row['seq']} | "
                f"TinyML={row['tinyml_infer_us']:.2f}us ({row['tinyml_100x_us']}us/100x) | "
                f"GW_AI={row['gateway_ai_infer_ms']:.3f}ms | "
                f"GW_Proc={row['gateway_proc_ms']:.3f}ms | "
                f"RPC_RTT={row['rpc_roundtrip_ms']:.3f}ms | "
                f"Peers(Ch={row['chamber_peer']},Vib={row['vib_peer']}) | "
                f"ESP-NOW Loss={row['espnow_loss_pct']:.1f}% ({row['espnow_rssi']}dBm)"
            )
    finally:
        ser.close()

    out_dir = os.path.join(root_dir, "docs", "benchmark_results")
    os.makedirs(out_dir, exist_ok=True)
    raw_csv_path = os.path.join(out_dir, "real_hardware_trials_raw.csv")
    md_path = os.path.join(out_dir, "table_4_1_real_metrics.md")

    df_raw = pd.DataFrame(raw_rows)
    df_raw.to_csv(raw_csv_path, index=False)

    valid_rpc = [r["rpc_roundtrip_ms"] for r in raw_rows if r["rpc_roundtrip_ms"] >= 0.0]

    active_peer_rows = [r for r in raw_rows if (r["chamber_peer"] == 1 or r["vib_peer"] == 1)]
    ch_peer_rate = round(100.0 * float(df_raw["chamber_peer"].mean()), 1)
    vib_peer_rate = round(100.0 * float(df_raw["vib_peer"].mean()), 1)

    summary_rows = [
        {
            "Metric": "On-Device TinyML Inference Time (us) [ESP32-S3 micros()]",
            "Mean": round(float(df_raw["tinyml_infer_us"].mean()), 2),
            "Min": round(float(df_raw["tinyml_infer_us"].min()), 2),
            "Max": round(float(df_raw["tinyml_infer_us"].max()), 2),
            "Target": "< 500 us",
        },
        {
            "Metric": "ESP-NOW Active Peer Reception Rate (%) [NODE_CHAMBER / NODE_COMPRESSOR]",
            "Mean": f"Ch: {ch_peer_rate}% / Vib: {vib_peer_rate}%",
            "Min": min(ch_peer_rate, vib_peer_rate),
            "Max": max(ch_peer_rate, vib_peer_rate),
            "Target": "100.0 % (3-Node Star Active)",
        },
        {
            "Metric": "ESP-NOW Cumulative Packet Loss (%) [Active Peer Trials Only]",
            "Mean": round(float(np.mean([r["espnow_loss_pct"] for r in active_peer_rows])), 2) if active_peer_rows else "N/A (0 Peers)",
            "Min": round(float(np.min([r["espnow_loss_pct"] for r in active_peer_rows])), 2) if active_peer_rows else "N/A",
            "Max": round(float(np.max([r["espnow_loss_pct"] for r in active_peer_rows])), 2) if active_peer_rows else "N/A",
            "Target": "< 2.0 %",
        },
        {
            "Metric": "ESP-NOW Received Signal Strength RSSI (dBm) [Active Peer Trials Only]",
            "Mean": round(float(np.mean([r["espnow_rssi"] for r in active_peer_rows])), 1) if active_peer_rows else "N/A (0 Peers)",
            "Min": round(float(np.min([r["espnow_rssi"] for r in active_peer_rows])), 1) if active_peer_rows else "N/A",
            "Max": round(float(np.max([r["espnow_rssi"] for r in active_peer_rows])), 1) if active_peer_rows else "N/A",
            "Target": "> -85 dBm",
        },
        {
            "Metric": "Gateway Single-Sample Random Forest Inference Time (ms) [perf_counter]",
            "Mean": round(float(df_raw["gateway_ai_infer_ms"].mean()), 3),
            "Min": round(float(df_raw["gateway_ai_infer_ms"].min()), 3),
            "Max": round(float(df_raw["gateway_ai_infer_ms"].max()), 3),
            "Target": "< 25 ms",
        },
        {
            "Metric": "Gateway Software Processing Time (AI + SQLite Ingestion) (ms) [Wall-Clock]",
            "Mean": round(float(df_raw["gateway_proc_ms"].mean()), 3),
            "Min": round(float(df_raw["gateway_proc_ms"].min()), 3),
            "Max": round(float(df_raw["gateway_proc_ms"].max()), 3),
            "Target": "< 50 ms",
        },
        {
            "Metric": "Bidirectional USB Serial RPC Round-Trip (ms) [Hardware ACK]",
            "Mean": round(float(np.mean(valid_rpc)), 3) if valid_rpc else "N/A (No ACK)",
            "Min": round(float(np.min(valid_rpc)), 3) if valid_rpc else "N/A",
            "Max": round(float(np.max(valid_rpc)), 3) if valid_rpc else "N/A",
            "Target": "< 150 ms",
        },
    ]

    md_lines = [
        "# Chapter 4 — Real Hardware Measurement Report (`table_4_1_real_metrics.md`)",
        "",
        f"- **Physical Serial Port:** `{gateway.port_name}` (`{gateway.baudrate}` bps)",
        f"- **Total Live Hardware Trials Captured:** `{len(raw_rows)}`",
        f"- **Raw Trial Log CSV:** `docs/benchmark_results/real_hardware_trials_raw.csv`",
        "",
        "| Metric | Mean | Min | Max | Target Requirement |",
        "|---|---:|---:|---:|---|",
    ]
    for s in summary_rows:
        md_lines.append(f"| {s['Metric']} | {s['Mean']} | {s['Min']} | {s['Max']} | {s['Target']} |")

    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    return {
        "trials": len(raw_rows),
        "raw_csv_path": raw_csv_path,
        "md_path": md_path,
        "summary": summary_rows,
    }
