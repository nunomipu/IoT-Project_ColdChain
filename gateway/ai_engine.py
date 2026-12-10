#!/usr/bin/env python3
"""edge-gateway ai engine: 15-sample sliding window, thermal slope, random forest classifier, and safety rules."""

import os
import math
import time
from collections import deque
import joblib
import numpy as np

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_MODEL_PATH = os.path.join(BASE_DIR, "models", "coldchain_rf.joblib")

CLASS_LABELS = {
    -1: "SENSOR_FAULT",
    0: "NORMAL_OPERATION",
    1: "VALID_CARGO_LOADING",
    2: "ALARM_DOOR_AJAR_LEAK",
    3: "ALARM_COMPRESSOR_DEGRADATION",
}


def compute_dew_point_c(temp_c: float, humidity_pct: float) -> float:
    rh = max(1.0, min(100.0, float(humidity_pct)))
    t = float(temp_c)
    gamma = math.log(rh / 100.0) + (17.62 * t) / (243.12 + t)
    return round((243.12 * gamma) / (17.62 - gamma), 2)


class GatewayAIEngine:
    def __init__(
        self,
        model_path: str = DEFAULT_MODEL_PATH,
        window_size: int = 15,
        sample_interval_sec: float = 2.0,
        enable_safety_guardrail: bool = True,
        confirmation_samples: int = 3,
        critical_temp_threshold_c: float = 8.0,
        door_open_cm_threshold: float = 10.0,
        door_ajar_sec: float = 15.0,
        door_max_loading_sec: float = 30.0,
        slope_warning_deg_min: float = 0.35,
    ):
        self.window_size = window_size
        self.sample_interval_sec = sample_interval_sec
        self.enable_safety_guardrail = bool(enable_safety_guardrail)
        self.confirmation_samples = max(1, int(confirmation_samples))
        self.critical_temp_threshold_c = float(critical_temp_threshold_c)
        self.door_open_cm_threshold = float(door_open_cm_threshold)
        self.door_ajar_sec = float(door_ajar_sec)
        self.door_max_loading_sec = float(door_max_loading_sec)
        self.slope_warning_deg_min = float(slope_warning_deg_min)
        self.temp_window: deque[float] = deque(maxlen=window_size)
        self.hum_window: deque[float] = deque(maxlen=window_size)
        self.door_open_sec: float = 0.0
        self.consecutive_candidate_code: int = 0
        self.consecutive_candidate_count: int = 0
        self.consecutive_normal_count: int = 0
        self.latched_rf_code: int = 0
        self.thermal_guard_consec: int = 0
        self.model_bundle = None
        self.model_loaded = False
        if os.path.exists(model_path):
            self.model_bundle = joblib.load(model_path)
            self.model_loaded = True
            rf = self.model_bundle["model"]
            dummy_x = np.array([[3.0, 0.0, 80.0, 0.0, 0.0, 0.14]], dtype=float)
            for _ in range(5):
                rf.predict(dummy_x)
        else:
            print(f"[GatewayAIEngine WARNING] Model file not found at {model_path}; using deterministic fallback rules.")

    def reset_window(self):
        self.temp_window.clear()
        self.hum_window.clear()
        self.door_open_sec = 0.0
        self.consecutive_candidate_code = 0
        self.consecutive_candidate_count = 0
        self.consecutive_normal_count = 0
        self.latched_rf_code = 0
        self.thermal_guard_consec = 0

    def _compute_slope_deg_min(self, override_slope: float | None = None) -> float:
        if override_slope is not None:
            return round(float(override_slope), 3)
        n = len(self.temp_window)
        if n < 3:
            return 0.0
        t_min = np.arange(n, dtype=float) * (self.sample_interval_sec / 60.0)
        y = np.array(self.temp_window, dtype=float)
        if n >= 5:
            # 3-point moving average
            y_smooth = np.copy(y)
            y_smooth[1:-1] = (y[:-2] + y[1:-1] + y[2:]) / 3.0
            y = y_smooth
        slope = float(np.polyfit(t_min, y, 1)[0])
        return round(slope, 3)

    def _apply_hysteresis_debounce(self, raw_rf_code: int) -> int:
        """Hysteresis filter for RF predictions."""
        if len(self.temp_window) <= 1:
            self.latched_rf_code = raw_rf_code
            self.consecutive_candidate_code = raw_rf_code
            self.consecutive_candidate_count = 1
            self.consecutive_normal_count = 1 if raw_rf_code == 0 else 0
            return self.latched_rf_code

        if self.latched_rf_code == 0:
            if raw_rf_code == 0:
                self.consecutive_candidate_code = 0
                self.consecutive_candidate_count = 0
            elif raw_rf_code == 1:
                self.latched_rf_code = 1
                self.consecutive_candidate_code = 1
                self.consecutive_candidate_count = 1
            else:
                if raw_rf_code == self.consecutive_candidate_code:
                    self.consecutive_candidate_count += 1
                else:
                    self.consecutive_candidate_code = raw_rf_code
                    self.consecutive_candidate_count = 1
                if self.consecutive_candidate_count >= self.confirmation_samples:
                    self.latched_rf_code = raw_rf_code
                    self.consecutive_normal_count = 0
        elif self.latched_rf_code in (2, 3):
            if raw_rf_code == 0:
                self.consecutive_normal_count += 1
                self.consecutive_candidate_count = 0
                if self.consecutive_normal_count >= 2:
                    self.latched_rf_code = 0
            elif raw_rf_code == self.latched_rf_code:
                self.consecutive_normal_count = 0
                self.consecutive_candidate_code = raw_rf_code
                self.consecutive_candidate_count = self.confirmation_samples
            elif raw_rf_code == 1:
                self.consecutive_normal_count = 0
                self.latched_rf_code = 1
            else:
                self.consecutive_normal_count = 0
                if raw_rf_code == self.consecutive_candidate_code:
                    self.consecutive_candidate_count += 1
                else:
                    self.consecutive_candidate_code = raw_rf_code
                    self.consecutive_candidate_count = 1
                if self.consecutive_candidate_count >= self.confirmation_samples:
                    self.latched_rf_code = raw_rf_code
        else:
            if raw_rf_code in (2, 3):
                if raw_rf_code == self.consecutive_candidate_code:
                    self.consecutive_candidate_count += 1
                else:
                    self.consecutive_candidate_code = raw_rf_code
                    self.consecutive_candidate_count = 1
                if self.consecutive_candidate_count >= self.confirmation_samples:
                    self.latched_rf_code = raw_rf_code
            else:
                self.latched_rf_code = raw_rf_code

        return self.latched_rf_code

    def analyze_packet(self, pkt: dict) -> dict:
        temp_c = float(pkt.get("temp_c", 3.2))
        humidity_pct = float(pkt.get("humidity_pct", 80.0))
        door_dist_cm = float(pkt.get("door_dist_cm", 4.5))
        light_lux = float(pkt.get("light_lux", 10.0))
        pir_motion = int(pkt.get("pir_motion", 0))
        vib_rms = float(pkt.get("compressor_vib_rms", pkt.get("vib_rms", 0.14)))

        dht20_ok = int(pkt.get("dht20_ok", 1))
        ultrasonic_ok = int(pkt.get("ultrasonic_ok", 1))
        imu_hw_ok = int(pkt.get("imu_hw_ok", 1))
        vib_peer = int(pkt.get("vib_peer", 1))
        fault_injected = int(pkt.get("fault_injected", 0))

        # Check primary sensors
        primary_faults = []
        if dht20_ok == 0:
            primary_faults.append("DHT20_I2C_READ_ERROR")
        if ultrasonic_ok == 0 or door_dist_cm < 0.0:
            primary_faults.append("ULTRASONIC_DISCONNECTED")

        imu_offline = (vib_peer == 1 and imu_hw_ok == 0 and fault_injected == 0 and vib_rms <= 0.0)

        if primary_faults:
            fault_reasons = list(primary_faults)
            if imu_offline:
                fault_reasons.append("IMU_I2C_OFFLINE")
            reason_str = "+".join(fault_reasons)
            temp_mean = round(float(np.mean(self.temp_window)), 2) if self.temp_window else 3.0
            humidity_mean = round(float(np.mean(self.hum_window)), 2) if self.hum_window else 80.0
            temp_slope = self._compute_slope_deg_min() if len(self.temp_window) >= 3 else 0.0
            dew_point_c = compute_dew_point_c(temp_mean, humidity_mean)

            enriched = dict(pkt)
            enriched.update({
                "temp_mean": temp_mean,
                "humidity_mean": humidity_mean,
                "dew_point_c": dew_point_c,
                "temp_slope_deg_min": temp_slope,
                "door_open_sec": self.door_open_sec,
                "compressor_vib_rms": round(vib_rms, 3),
                "raw_rf_code": -1,
                "rf_pred_code": -1,
                "rf_diagnosis": "SENSOR_FAULT",
                "safety_override_code": -1,
                "guardrail_triggered": False,
                "ai_status_code": -1,
                "ai_diagnosis": "SENSOR_FAULT",
                "sensor_fault_reason": reason_str,
                "model_loaded": self.model_loaded,
                "gateway_ai_infer_ms": 0.0,
                "ettt_min": -1.0,
            })
            return enriched

        # Update sliding windows
        self.temp_window.append(temp_c)
        self.hum_window.append(humidity_pct)

        door_is_open = (
            door_dist_cm > self.door_open_cm_threshold
            or (light_lux > 80.0 and door_dist_cm > max(8.0, self.door_open_cm_threshold - 2.0))
        )
        if door_is_open:
            if "door_open_sec" in pkt:
                self.door_open_sec = float(pkt["door_open_sec"])
            else:
                self.door_open_sec = round(self.door_open_sec + self.sample_interval_sec, 1)
        else:
            self.door_open_sec = 0.0

        temp_mean = round(float(np.mean(self.temp_window)), 2)
        humidity_mean = round(float(np.mean(self.hum_window)), 2)
        temp_slope = self._compute_slope_deg_min(pkt.get("temp_slope_deg_min"))
        dew_point_c = compute_dew_point_c(temp_c, humidity_pct)

        thermal_or_door_active = (
            door_dist_cm > self.door_open_cm_threshold
            or temp_c >= 4.0
            or temp_slope >= self.slope_warning_deg_min
        )
        if imu_offline and not thermal_or_door_active:
            enriched = dict(pkt)
            enriched.update({
                "temp_mean": temp_mean,
                "humidity_mean": humidity_mean,
                "dew_point_c": dew_point_c,
                "temp_slope_deg_min": temp_slope,
                "door_open_sec": self.door_open_sec,
                "compressor_vib_rms": round(vib_rms, 3),
                "raw_rf_code": -1,
                "rf_pred_code": -1,
                "rf_diagnosis": "SENSOR_FAULT",
                "safety_override_code": -1,
                "guardrail_triggered": False,
                "ai_status_code": -1,
                "ai_diagnosis": "SENSOR_FAULT",
                "sensor_fault_reason": "IMU_I2C_OFFLINE",
                "model_loaded": self.model_loaded,
                "gateway_ai_infer_ms": 0.0,
                "ettt_min": -1.0,
            })
            return enriched

        # rf prediction + debounce
        t0 = time.perf_counter()
        if self.model_bundle is not None:
            rf = self.model_bundle["model"]
            X = np.array([[
                temp_mean,
                temp_slope,
                humidity_mean,
                self.door_open_sec,
                pir_motion,
                vib_rms,
            ]], dtype=float)
            raw_rf_code = int(rf.predict(X)[0])
        else:
            if self.door_open_sec >= self.door_ajar_sec and pir_motion == 0:
                raw_rf_code = 2
            elif self.door_open_sec > 0.0 and pir_motion == 1:
                raw_rf_code = 1
            elif temp_slope > self.slope_warning_deg_min or vib_rms >= 0.38:
                raw_rf_code = 3
            else:
                raw_rf_code = 0

        rf_pred_code = self._apply_hysteresis_debounce(raw_rf_code)
        infer_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        # Safety guardrail rules
        door_closed = door_dist_cm <= self.door_open_cm_threshold
        thermal_creep_hit = (
            door_closed
            and temp_c >= 4.2
            and temp_slope >= self.slope_warning_deg_min
        )
        if thermal_creep_hit:
            self.thermal_guard_consec += 1
        else:
            self.thermal_guard_consec = 0

        safety_override_code: int | None = None
        if (
            vib_rms >= 0.38
            or (door_closed and temp_c >= self.critical_temp_threshold_c)
            or self.thermal_guard_consec >= self.confirmation_samples
        ):
            safety_override_code = 3
        elif (not door_closed) and (
            (self.door_open_sec >= self.door_ajar_sec and pir_motion == 0)
            or self.door_open_sec >= self.door_max_loading_sec
        ):
            safety_override_code = 2
        elif (not door_closed) and pir_motion == 1 and self.door_open_sec < self.door_max_loading_sec:
            safety_override_code = 1

        ai_status_code = rf_pred_code
        guardrail_triggered = False
        if self.enable_safety_guardrail:
            if safety_override_code is not None:
                if safety_override_code != rf_pred_code:
                    guardrail_triggered = True
                ai_status_code = safety_override_code

            if ai_status_code == 2 and self.door_open_sec < self.door_ajar_sec:
                ai_status_code = 1 if ((not door_closed) and pir_motion == 1) else 0
                if ai_status_code != rf_pred_code:
                    guardrail_triggered = True

            if ai_status_code == 1 and (
                (door_closed and self.door_open_sec <= 0.0)
                or ((not door_closed) and pir_motion == 0)
            ):
                ai_status_code = 0
                if ai_status_code != rf_pred_code:
                    guardrail_triggered = True

            if (
                ai_status_code == 3
                and vib_rms < 0.30
                and fault_injected == 0
                and temp_c < self.critical_temp_threshold_c
                and (
                    temp_slope <= 0.05
                    or (temp_c < 4.5 and temp_slope < self.slope_warning_deg_min)
                )
            ):
                ai_status_code = 0
                if ai_status_code != rf_pred_code:
                    guardrail_triggered = True

        # Estimated time to threshold (min)
        if temp_c >= self.critical_temp_threshold_c:
            ettt_min = 0.0
        elif temp_slope > 0.05:
            ettt_min = round((self.critical_temp_threshold_c - temp_c) / temp_slope, 1)
        else:
            ettt_min = 999.0

        enriched = dict(pkt)
        enriched.update({
            "temp_mean": temp_mean,
            "humidity_mean": humidity_mean,
            "dew_point_c": dew_point_c,
            "temp_slope_deg_min": temp_slope,
            "door_open_sec": self.door_open_sec,
            "compressor_vib_rms": round(vib_rms, 3),
            "raw_rf_code": raw_rf_code,
            "rf_pred_code": rf_pred_code,
            "rf_diagnosis": CLASS_LABELS.get(rf_pred_code, "NORMAL_OPERATION"),
            "safety_override_code": safety_override_code if safety_override_code is not None else -1,
            "guardrail_triggered": guardrail_triggered,
            "ai_status_code": ai_status_code,
            "ai_diagnosis": CLASS_LABELS.get(ai_status_code, "NORMAL_OPERATION"),
            "sensor_fault_reason": "IMU_DEGRADED_FALLBACK" if imu_offline else "NONE",
            "model_loaded": self.model_loaded,
            "gateway_ai_infer_ms": infer_ms,
            "ettt_min": ettt_min,
        })
        return enriched


def _run_sensor_fault_unit_verification():
    print("[Unit Test] Verifying GatewayAIEngine Sensor Validity Guard...")
    engine = GatewayAIEngine()

    # 1. baseline normal packets
    for seq in range(1, 6):
        res = engine.analyze_packet({
            "seq": seq,
            "temp_c": 3.0,
            "humidity_pct": 80.0,
            "door_dist_cm": 4.2,
            "light_lux": 10.0,
            "pir_motion": 0,
            "compressor_vib_rms": 0.14,
            "dht20_ok": 1,
            "ultrasonic_ok": 1,
            "imu_hw_ok": 1,
            "fault_injected": 0,
        })
        assert res["ai_status_code"] == 0, f"Expected 0, got {res['ai_status_code']}"

    win_len_before = len(engine.temp_window)
    assert win_len_before == 5, f"Expected window length 5, got {win_len_before}"

    # 2. disconnected ultrasonic
    res_us = engine.analyze_packet({
        "seq": 6,
        "temp_c": 3.1,
        "humidity_pct": 80.2,
        "door_dist_cm": -1.0,
        "light_lux": 10.0,
        "pir_motion": 0,
        "compressor_vib_rms": 0.14,
        "dht20_ok": 1,
        "ultrasonic_ok": 0,
        "imu_hw_ok": 1,
        "fault_injected": 0,
    })
    assert res_us["ai_status_code"] == -1 and res_us["ai_diagnosis"] == "SENSOR_FAULT"
    assert len(engine.temp_window) == win_len_before
    print(f"  [PASS] Ultrasonic Disconnected (ultrasonic_ok=0, door_dist_cm=-1.0) -> "
          f"ai_status_code={res_us['ai_status_code']} ({res_us['ai_diagnosis']}: {res_us['sensor_fault_reason']}), "
          f"window_len={len(engine.temp_window)} (preserved)")

    # 3. failed dht20 read
    res_dht = engine.analyze_packet({
        "seq": 7,
        "temp_c": -99.0,
        "humidity_pct": 0.0,
        "door_dist_cm": 4.2,
        "light_lux": 10.0,
        "pir_motion": 0,
        "compressor_vib_rms": 0.14,
        "dht20_ok": 0,
        "ultrasonic_ok": 1,
        "imu_hw_ok": 1,
        "fault_injected": 0,
    })
    assert res_dht["ai_status_code"] == -1 and res_dht["ai_diagnosis"] == "SENSOR_FAULT"
    assert len(engine.temp_window) == win_len_before
    print(f"  [PASS] DHT20 Read Failure (dht20_ok=0, temp_c=-99.0) -> "
          f"ai_status_code={res_dht['ai_status_code']} ({res_dht['ai_diagnosis']}: {res_dht['sensor_fault_reason']}), "
          f"window_len={len(engine.temp_window)} (preserved, temp_mean={res_dht['temp_mean']}C)")

    # 4. offline imu
    res_imu = engine.analyze_packet({
        "seq": 8,
        "temp_c": 3.0,
        "humidity_pct": 80.0,
        "door_dist_cm": 4.2,
        "light_lux": 10.0,
        "pir_motion": 0,
        "compressor_vib_rms": 0.0,
        "dht20_ok": 1,
        "ultrasonic_ok": 1,
        "imu_hw_ok": 0,
        "fault_injected": 0,
    })
    assert res_imu["ai_status_code"] == -1 and res_imu["ai_diagnosis"] == "SENSOR_FAULT"
    assert len(engine.temp_window) == win_len_before + 1
    print(f"  [PASS] IMU I2C Offline (imu_hw_ok=0, vib_rms=0.0) -> "
          f"ai_status_code={res_imu['ai_status_code']} ({res_imu['ai_diagnosis']}: {res_imu['sensor_fault_reason']}), "
          f"window_len={len(engine.temp_window)} (window kept live)")
    # 5. standalone node_door (vib_peer=0) should stay normal
    res_standalone = engine.analyze_packet({
        "seq": 9,
        "temp_c": 3.0,
        "humidity_pct": 80.0,
        "door_dist_cm": 4.2,
        "light_lux": 10.0,
        "pir_motion": 0,
        "compressor_vib_rms": 0.0,
        "dht20_ok": 1,
        "ultrasonic_ok": 1,
        "imu_hw_ok": 0,
        "vib_peer": 0,
        "fault_injected": 0,
    })
    assert res_standalone["ai_status_code"] == 0, f"Expected 0 for standalone NODE_DOOR, got {res_standalone['ai_status_code']}"
    print(f"  [PASS] Standalone NODE_DOOR (vib_peer=0, imu_hw_ok=0) -> ai_status_code={res_standalone['ai_status_code']} ({res_standalone['ai_diagnosis']})")

    # 6. door open < 30s must not trigger class 2
    res_p004 = engine.analyze_packet({
        "seq": 10,
        "temp_c": 4.8,
        "humidity_pct": 85.0,
        "door_dist_cm": 28.0,
        "door_open_sec": 12.0,
        "light_lux": 135.0,
        "pir_motion": 0,
        "compressor_vib_rms": 0.15,
        "dht20_ok": 1,
        "ultrasonic_ok": 1,
        "imu_hw_ok": 1,
        "fault_injected": 0,
    })
    assert res_p004["ai_status_code"] != 2, f"Expected != 2 when door_open_sec < 30s, got {res_p004['ai_status_code']}"
    print(f"  [PASS] Door Open < 30s Guard -> ai_status_code={res_p004['ai_status_code']} ({res_p004['ai_diagnosis']})")

    # 7. high compressor vibration overrides open-door loading
    res_p101 = engine.analyze_packet({
        "seq": 11,
        "temp_c": 4.5,
        "humidity_pct": 84.0,
        "door_dist_cm": 28.0,
        "door_open_sec": 14.0,
        "light_lux": 135.0,
        "pir_motion": 1,
        "compressor_vib_rms": 0.58,
        "dht20_ok": 1,
        "ultrasonic_ok": 1,
        "imu_hw_ok": 1,
        "fault_injected": 1,
    })
    assert res_p101["ai_status_code"] == 3, f"Expected 3 when vib_rms=0.58 during open door, got {res_p101['ai_status_code']}"
    print(f"  [PASS] Open-Door High Vib Priority -> ai_status_code={res_p101['ai_status_code']} ({res_p101['ai_diagnosis']})")

    # 8. closed door cooling down with PIR toggle must stay normal (no false fan chatter)
    for seq_i, pir_val in [(12, 1), (13, 0)]:
        res_cool = engine.analyze_packet({
            "seq": seq_i,
            "temp_c": 4.6,
            "temp_slope_deg_min": -1.5,
            "humidity_pct": 85.0,
            "door_dist_cm": 2.2,
            "door_open_sec": 0.0,
            "light_lux": 325.0,
            "pir_motion": pir_val,
            "compressor_vib_rms": 0.006,
            "dht20_ok": 1,
            "ultrasonic_ok": 1,
            "imu_hw_ok": 1,
            "fault_injected": 0,
        })
        assert res_cool["ai_status_code"] == 0, f"Expected 0 for closed cooling room (pir={pir_val}), got {res_cool['ai_status_code']}"
    print("  [PASS] Closed-Door Cooling + PIR Toggle Guard -> stays NORMAL_OPERATION (no false fan chatter)")
    print("[Unit Test] ALL 8 CHECKS PASSED SUCCESSFULLY!")


if __name__ == "__main__":
    _run_sensor_fault_unit_verification()
