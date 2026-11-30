#!/usr/bin/env python3
"""data2model studio backend for serial capture, training, and tinyml header export."""

import os
import sys
from collections import deque
from flask import Flask, render_template, request, jsonify
from flask_cors import CORS
import pandas as pd

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
AI_DIR = os.path.dirname(BASE_DIR)
ROOT_DIR = os.path.dirname(AI_DIR)
if AI_DIR not in sys.path:
    sys.path.insert(0, AI_DIR)

from dataset_generator import generate_dataset, CLASS_LABELS, compute_dew_point, _compute_window_slope
from train_tinyml import train_and_export, FEATURES

app = Flask(__name__, template_folder="templates")
CORS(app)

CSV_PATH = os.path.join(AI_DIR, "coldchain_dataset.csv")
HEADER_OUT_PATH = os.path.join(ROOT_DIR, "YoloUNO_PlatformIO", "include", "tinyml_model.h")


def ensure_dataset():
    if not os.path.exists(CSV_PATH):
        df = generate_dataset(episodes_per_class=10, steps_per_episode=30, seed=42)
        df.to_csv(CSV_PATH, index=False)


@app.route("/")
def index():
    ensure_dataset()
    return render_template("index.html")


@app.route("/api/dataset", methods=["GET"])
def get_dataset():
    ensure_dataset()
    df = pd.read_csv(CSV_PATH)
    counts = df["class_label"].value_counts().to_dict()
    preview = df.tail(25).to_dict(orient="records")
    return jsonify({
        "status": "ok",
        "total_samples": len(df),
        "total_episodes": int(df["episode_id"].nunique()) if "episode_id" in df.columns else 0,
        "class_counts": counts,
        "features": FEATURES,
        "preview": preview,
    })


@app.route("/api/dataset/regenerate", methods=["POST"])
def regenerate_sample_dataset():
    df = generate_dataset(episodes_per_class=10, steps_per_episode=30, seed=42)
    df.to_csv(CSV_PATH, index=False)
    return get_dataset()


@app.route("/api/dataset/append", methods=["POST"])
def append_live_sample():
    ensure_dataset()
    payload = request.get_json(silent=True) or {}
    if "rpc_ack" in payload or payload.get("temp_c") is None:
        return jsonify({"status": "skipped", "reason": "non_telemetry_packet"}), 200

    if int(payload.get("dht20_ok", 1)) == 0 or int(payload.get("ultrasonic_ok", 1)) == 0:
        return jsonify({"status": "skipped", "reason": "sensor_fault"}), 200

    class_id = int(payload.get("class_id", 0))
    if class_id not in CLASS_LABELS:
        return jsonify({"status": "error", "message": "Invalid class_id (must be 0..3)"}), 400

    temp_c = float(payload.get("temp_c", 3.2))
    humidity_pct = float(payload.get("humidity_pct", 80.0))
    door_dist_cm = float(payload.get("door_dist_cm", 4.5))
    if door_dist_cm < 0.0:
        return jsonify({"status": "skipped", "reason": "ultrasonic_disconnected"}), 200
    light_lux = float(payload.get("light_lux", 10.0))
    pir_motion = int(payload.get("pir_motion", 0))
    vib_rms = float(payload.get("vib_rms", 0.15))
    condensation_leak = float(payload.get("condensation_leak", 12.0))

    df = pd.read_csv(CSV_PATH)
    if "episode_id" in df.columns and len(df) > 0:
        last_ep = int(df["episode_id"].iloc[-1])
        last_class = int(df["class_id"].iloc[-1])
        ep_rows = df.loc[df["episode_id"] == last_ep]
        ep_len = len(ep_rows)
        if last_class == class_id and ep_len < 30:
            episode_id = last_ep
            step_idx = ep_len
        else:
            episode_id = int(df["episode_id"].max()) + 1
            step_idx = 0
            ep_rows = df.iloc[0:0]
    else:
        episode_id = 0
        step_idx = 0
        ep_rows = df.iloc[0:0]

    # Sliding window stats
    recent_temps = deque(ep_rows["temp_c"].astype(float).tail(14).tolist(), maxlen=15)
    recent_temps.append(temp_c)
    recent_hums = deque(ep_rows["humidity_pct"].astype(float).tail(14).tolist(), maxlen=15)
    recent_hums.append(humidity_pct)

    temp_mean = round(sum(recent_temps) / len(recent_temps), 2)
    humidity_mean = round(sum(recent_hums) / len(recent_hums), 2)
    if "temp_slope_deg_min" in payload and payload["temp_slope_deg_min"] is not None:
        temp_slope = float(payload["temp_slope_deg_min"])
    else:
        temp_slope = _compute_window_slope(recent_temps, sample_interval_sec=2.0)

    if "door_open_sec" in payload and payload["door_open_sec"] is not None:
        door_open_sec = float(payload["door_open_sec"])
    elif door_dist_cm > 10.0:
        prev_open = float(ep_rows["door_open_sec"].iloc[-1]) if len(ep_rows) > 0 else 0.0
        door_open_sec = round(prev_open + 2.0, 1)
    else:
        door_open_sec = 0.0

    new_row = {
        "episode_id": episode_id,
        "step_idx": step_idx,
        "temp_c": temp_c,
        "temp_mean": temp_mean,
        "temp_slope_deg_min": temp_slope,
        "humidity_pct": humidity_pct,
        "humidity_mean": humidity_mean,
        "dew_point_c": compute_dew_point(temp_c, humidity_pct),
        "door_dist_cm": door_dist_cm,
        "light_lux": light_lux,
        "door_open_sec": door_open_sec,
        "pir_motion": pir_motion,
        "vib_rms": vib_rms,
        "condensation_leak": condensation_leak,
        "class_id": class_id,
        "class_label": CLASS_LABELS.get(class_id, "NORMAL_OPERATION"),
    }
    df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)
    df.to_csv(CSV_PATH, index=False)
    return jsonify({"status": "ok", "total_samples": len(df), "added": new_row})


@app.route("/api/train", methods=["POST"])
def train_model_route():
    ensure_dataset()
    payload = request.get_json(silent=True) or {}
    max_depth = max(2, min(10, int(payload.get("max_depth", 5))))
    export_header = bool(payload.get("export_header", True))
    out_path = HEADER_OUT_PATH if export_header else None
    metrics = train_and_export(CSV_PATH, out_path, max_depth=max_depth)
    return jsonify({"status": "ok", "exported": export_header, "metrics": metrics})


if __name__ == "__main__":
    ensure_dataset()
    host = os.environ.get("STUDIO_HOST", "127.0.0.1")
    print(f"[Data2Model Studio] Running on http://{host}:5000")
    app.run(host=host, port=5000, debug=False)
