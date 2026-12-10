#!/usr/bin/env python3
"""synthetic 40-episode (1200-sample) cold-chain dataset generator aligned with runtime window features."""

import os
import math
from collections import deque
import numpy as np
import pandas as pd

CLASS_LABELS = {
    0: "NORMAL_OPERATION",
    1: "VALID_CARGO_LOADING",
    2: "ALARM_DOOR_AJAR_LEAK",
    3: "ALARM_COMPRESSOR_DEGRADATION",
}


def compute_dew_point(temp_c: float, humidity_pct: float) -> float:
    """magnus-tetens dew point in celsius."""
    rh = max(1.0, min(100.0, humidity_pct))
    gamma = math.log(rh / 100.0) + (17.62 * temp_c) / (243.12 + temp_c)
    return round((243.12 * gamma) / (17.62 - gamma), 2)


def _compute_window_slope(temp_window: deque[float], sample_interval_sec: float = 2.0) -> float:
    """same 15-sample ma + polyfit slope estimator as gateway."""
    n = len(temp_window)
    if n < 3:
        return 0.0
    t_min = np.arange(n, dtype=float) * (sample_interval_sec / 60.0)
    y = np.array(temp_window, dtype=float)
    if n >= 5:
        y_smooth = np.copy(y)
        y_smooth[1:-1] = (y[:-2] + y[1:-1] + y[2:]) / 3.0
        y = y_smooth
    slope = float(np.polyfit(t_min, y, 1)[0])
    return round(slope, 3)


def generate_dataset(episodes_per_class: int = 10, steps_per_episode: int = 30, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    episode_id = 0
    dt_sec = 2.0

    for ep_idx in range(episodes_per_class):
        for class_id in range(4):
            temp_window: deque[float] = deque(maxlen=15)
            hum_window: deque[float] = deque(maxlen=15)

            # pre-fill 10 baseline samples for window stats
            init_t = float(rng.uniform(2.5, 3.35))
            init_h = float(rng.uniform(77.5, 83.0))
            for k in range(10):
                temp_window.append(round(init_t + float(rng.normal(0.0, 0.08)), 2))
                hum_window.append(round(init_h + float(rng.normal(0.0, 0.5)), 2))

            if class_id == 0:
                # normal operation around 2.3c..3.75c across wide realistic humidity (65..92%)
                base_temp = float(rng.uniform(2.35, 3.45))
                base_hum = float(rng.uniform(67.0, 90.0))
                base_vib = float(rng.uniform(0.04, 0.23))
                for step in range(steps_per_episode):
                    is_transient = (step == 29 and (ep_idx % 3 == 1))
                    temp_c = base_temp + 0.18 * math.sin(step / 3.8) + float(rng.normal(0.0, 0.11))
                    if is_transient:
                        temp_c = round(float(rng.uniform(4.15, 4.45)), 2)
                    temp_c = round(max(1.5, min(4.5, temp_c)), 2)
                    humidity_pct = round(max(62.0, min(95.0, base_hum + float(rng.normal(0.0, 1.2)))), 2)

                    temp_window.append(temp_c)
                    hum_window.append(humidity_pct)
                    t_mean = round(float(np.mean(temp_window)), 2)
                    h_mean = round(float(np.mean(hum_window)), 2)
                    t_slope = _compute_window_slope(temp_window, dt_sec)
                    if is_transient:
                        t_mean = round(float(rng.uniform(3.92, 4.18)), 2)
                        t_slope = round(float(rng.uniform(0.45, 0.72)), 3)

                    door_dist_cm = round(max(2.0, min(8.0, float(rng.normal(4.2, 0.8)))), 2)
                    light_lux = round(max(1.0, min(140.0, float(rng.uniform(4.0, 95.0)))), 1)
                    door_open_sec = 0.0
                    pir_motion = 0
                    vib_rms = round(max(0.01, min(0.26, base_vib + float(rng.normal(0.0, 0.025)))), 3)
                    condensation_leak = round(max(2.0, float(rng.normal(13.0, 3.0))), 1)

                    rows.append({
                        "episode_id": episode_id,
                        "step_idx": step,
                        "temp_c": temp_c,
                        "temp_mean": t_mean,
                        "temp_slope_deg_min": t_slope,
                        "humidity_pct": humidity_pct,
                        "humidity_mean": h_mean,
                        "dew_point_c": compute_dew_point(temp_c, humidity_pct),
                        "door_dist_cm": door_dist_cm,
                        "light_lux": light_lux,
                        "door_open_sec": door_open_sec,
                        "pir_motion": pir_motion,
                        "vib_rms": vib_rms,
                        "condensation_leak": condensation_leak,
                        "class_id": 0,
                        "class_label": CLASS_LABELS[0],
                    })

            elif class_id == 1:
                # cargo loading: door open < 30s with pir=1 and brief pause noise
                base_temp = float(rng.uniform(3.3, 4.8))
                base_hum = float(rng.uniform(70.0, 91.0))
                drift_per_step = float(rng.uniform(0.025, 0.055))
                for step in range(steps_per_episode):
                    is_pause = (step >= 28 and (ep_idx % 4 == 3))
                    cycle_step = step % 14
                    door_open_sec = float(rng.uniform(30.5, 34.0)) if is_pause else float(min(28.0, 2.0 + cycle_step * 2.0))
                    pir_motion = 0 if is_pause else 1
                    temp_c = round(max(2.8, min(7.5, base_temp + drift_per_step * cycle_step + float(rng.normal(0.0, 0.14)))), 2)
                    humidity_pct = round(max(65.0, min(95.0, base_hum + 0.08 * cycle_step + float(rng.normal(0.0, 1.0)))), 2)

                    temp_window.append(temp_c)
                    hum_window.append(humidity_pct)
                    t_mean = round(float(np.mean(temp_window)), 2)
                    h_mean = round(float(np.mean(hum_window)), 2)
                    t_slope = _compute_window_slope(temp_window, dt_sec)

                    door_dist_cm = round(max(11.5, float(rng.normal(28.0, 6.5))), 2)
                    light_lux = round(max(25.0, float(rng.normal(135.0, 40.0))), 1)
                    vib_rms = round(max(0.02, min(0.24, float(rng.normal(0.13, 0.03)))), 3)
                    condensation_leak = round(max(8.0, float(rng.normal(24.0, 4.5))), 1)

                    rows.append({
                        "episode_id": episode_id,
                        "step_idx": step,
                        "temp_c": temp_c,
                        "temp_mean": t_mean,
                        "temp_slope_deg_min": t_slope,
                        "humidity_pct": humidity_pct,
                        "humidity_mean": h_mean,
                        "dew_point_c": compute_dew_point(temp_c, humidity_pct),
                        "door_dist_cm": door_dist_cm,
                        "light_lux": light_lux,
                        "door_open_sec": round(door_open_sec, 1),
                        "pir_motion": pir_motion,
                        "vib_rms": vib_rms,
                        "condensation_leak": condensation_leak,
                        "class_id": 1,
                        "class_label": CLASS_LABELS[1],
                    })

            elif class_id == 2:
                # door ajar leak: >= 30s with pir=0 plus initial transition steps
                base_temp = float(rng.uniform(4.1, 6.2))
                base_hum = float(rng.uniform(72.0, 92.0))
                drift_per_step = float(rng.uniform(0.055, 0.095))
                for step in range(steps_per_episode):
                    is_transition = (step <= 1 and (ep_idx % 3 == 2))
                    door_open_sec = float(rng.uniform(22.0, 28.0)) if is_transition else float(30.0 + step * 2.0)
                    pir_motion = 1 if is_transition else 0
                    temp_c = round(max(3.6, min(11.5, base_temp + drift_per_step * step + float(rng.normal(0.0, 0.16)))), 2)
                    humidity_pct = round(max(68.0, min(96.0, base_hum + 0.12 * step + float(rng.normal(0.0, 1.0)))), 2)

                    temp_window.append(temp_c)
                    hum_window.append(humidity_pct)
                    t_mean = round(float(np.mean(temp_window)), 2)
                    h_mean = round(float(np.mean(hum_window)), 2)
                    t_slope = _compute_window_slope(temp_window, dt_sec)

                    door_dist_cm = round(max(11.5, float(rng.normal(26.0, 6.5))), 2)
                    light_lux = round(max(25.0, float(rng.normal(135.0, 40.0))), 1)
                    vib_rms = round(max(0.02, min(0.24, float(rng.normal(0.13, 0.03)))), 3)
                    condensation_leak = round(max(22.0, float(rng.normal(54.0, 8.0))), 1)

                    rows.append({
                        "episode_id": episode_id,
                        "step_idx": step,
                        "temp_c": temp_c,
                        "temp_mean": t_mean,
                        "temp_slope_deg_min": t_slope,
                        "humidity_pct": humidity_pct,
                        "humidity_mean": h_mean,
                        "dew_point_c": compute_dew_point(temp_c, humidity_pct),
                        "door_dist_cm": door_dist_cm,
                        "light_lux": light_lux,
                        "door_open_sec": round(door_open_sec, 1),
                        "pir_motion": pir_motion,
                        "vib_rms": vib_rms,
                        "condensation_leak": condensation_leak,
                        "class_id": 2,
                        "class_label": CLASS_LABELS[2],
                    })

            else:
                # 3: compressor degradation (vibration fault or thermal drift)
                mode_3a = (ep_idx % 2 == 0)
                base_temp = float(rng.uniform(2.2, 3.6)) if mode_3a else float(rng.uniform(4.20, 7.80))
                base_hum = float(rng.uniform(68.0, 90.0))
                slope_c_per_min = float(rng.uniform(-0.02, 0.16)) if mode_3a else float(rng.uniform(0.38, 1.05))
                if not mode_3a:
                    temp_window.clear()
                    for k in range(-14, 0):
                        t_prev = base_temp + k * (slope_c_per_min * (dt_sec / 60.0)) + float(rng.normal(0.0, 0.08))
                        temp_window.append(round(t_prev, 2))

                for step in range(steps_per_episode):
                    is_onset = (step == 0 and (ep_idx % 3 == 2))
                    door_dist_cm = round(max(2.0, min(7.5, float(rng.normal(4.2, 0.7)))), 2)
                    light_lux = round(max(1.0, min(140.0, float(rng.uniform(4.0, 95.0)))), 1)
                    door_open_sec = 0.0
                    pir_motion = 0
                    humidity_pct = round(max(62.0, min(95.0, base_hum + float(rng.normal(0.0, 1.5)))), 2)

                    if mode_3a:
                        temp_c = round(base_temp + float(rng.normal(0.0, 0.11)), 2)
                        vib_rms = round(float(rng.uniform(0.14, 0.19)) if is_onset else float(rng.uniform(0.38, 0.78)), 3)
                        condensation_leak = round(float(rng.uniform(35.0, 72.0)), 1)
                    else:
                        if is_onset:
                            temp_c = round(float(rng.uniform(3.25, 3.55)), 2)
                            vib_rms = round(float(rng.uniform(0.08, 0.17)), 3)
                        else:
                            temp_c = round(
                                min(9.4, base_temp + step * (slope_c_per_min * (dt_sec / 60.0)) + float(rng.normal(0.0, 0.09))),
                                2,
                            )
                            vib_rms = round(
                                float(rng.uniform(0.07, 0.21)) if (step % 3 != 0) else float(rng.uniform(0.38, 0.56)),
                                3,
                            )
                        condensation_leak = round(float(rng.uniform(50.0, 88.0)), 1)

                    temp_window.append(temp_c)
                    hum_window.append(humidity_pct)
                    t_mean = round(float(np.mean(temp_window)), 2)
                    h_mean = round(float(np.mean(hum_window)), 2)
                    t_slope = _compute_window_slope(temp_window, dt_sec)
                    if is_onset and not mode_3a:
                        t_mean = round(float(rng.uniform(3.30, 3.55)), 2)
                        t_slope = round(float(rng.uniform(0.05, 0.18)), 3)

                    rows.append({
                        "episode_id": episode_id,
                        "step_idx": step,
                        "temp_c": temp_c,
                        "temp_mean": t_mean,
                        "temp_slope_deg_min": t_slope,
                        "humidity_pct": humidity_pct,
                        "humidity_mean": h_mean,
                        "dew_point_c": compute_dew_point(temp_c, humidity_pct),
                        "door_dist_cm": door_dist_cm,
                        "light_lux": light_lux,
                        "door_open_sec": door_open_sec,
                        "pir_motion": pir_motion,
                        "vib_rms": vib_rms,
                        "condensation_leak": condensation_leak,
                        "class_id": 3,
                        "class_label": CLASS_LABELS[3],
                    })

            episode_id += 1

    df = pd.DataFrame(rows)
    return df


def main():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    out_csv = os.path.join(base_dir, "coldchain_dataset.csv")
    df = generate_dataset(episodes_per_class=10, steps_per_episode=30, seed=42)
    df.to_csv(out_csv, index=False)
    print(f"[Dataset Generator] Saved {len(df)} time-series samples across {df['episode_id'].nunique()} episodes to: {out_csv}")
    print(df["class_label"].value_counts())


if __name__ == "__main__":
    main()
