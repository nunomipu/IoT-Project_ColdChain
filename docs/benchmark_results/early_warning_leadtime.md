# Early-Warning & False-Alarm Evaluation (Debounced RF vs. Baselines)

> **Note:** All trajectories below are **synthetic Monte Carlo simulations** (Gaussian noise $\sigma_T = 0.12^\circ\text{C}, \sigma_{RH} = 0.8\%$), **NOT** physical cold-room measurements.

## 1. Test Protocol
- **No-Fault Control (`0.00 °C/min`):** Evaluated across **10 runs × 60 min** (`18000` noisy normal steps = **`10.0` simulated hours** under stationary Gaussian i.i.d. noise around `3.00 °C`). Because no defrost/door perturbations occur here, the observed event count over `10.0 h` establishes a statistical **95% upper bound of `<= 0.30 FA/hr`** (rule of three), rather than claiming universal zero false alarms.
- **Comparison with `T > 4.0 °C` and Pure `dT/dt >= 0.35 °C/min` Baselines:** While any detector triggered near `~4.0 °C` yields similar thermal-creep lead time, static `T > 4.0 °C` triggers false alarms on **Valid Cargo Loading (`4.35 °C`, `PIR=1`, `<30s`)** and completely misses **Mechanical Bearing Faults (`3.0 °C`, `vib = 0.45 g`)**, whereas pure `dT/dt >= 0.35` suffers noise-induced false alarms on stationary `3.0 °C` baselines (`σ_slope ≈ 0.22 °C/min`). Multi-feature Random Forest suppresses both failure modes.
- **Debounced Thermal Guardrail & Thermal Pocket Test (Steps `94..107`):** The thermal-creep guardrail (`T >= 4.2 °C` & `dT/dt >= 0.35 °C/min`) also requires `N=3` consecutive samples (eliminating single-sample noise flicker), while hard vibration (`>= 0.38 g`) and WHO breach (`>= 8.0 °C`) remain instant. Because `T >= 4.2 °C` is slightly lower than the RF's learned 15-sample window mean boundary, `RF + Guardrail` can still trigger slightly ahead of `Debounced Pure RF` on sustained ramps; steps `94..107` further test guardrail backup during a temporary negative thermal dip before Pure RF re-confirms at Step 120.

## 2. Baseline Comparison

| Condition / Fault Mode | Static `T > 8.0°C` (WHO) | Static `T > 4.0°C` ($N=3$) | Pure Slope `>= 0.35` ($N=3$) | Debounced Pure RF ($N=3$) | RF + Guardrail | Summary |
|---|---:|---:|---:|---:|---:|---|
| **`0.00 °C/min` Control (10h, 18,000 steps)** | `0.00 FA/hr` | `0.00 FA/hr` | `7.80 FA/hr` | **`0.00 ± 0.00 FA/hr`** | **`0.00 ± 0.00 FA/hr`** | 0 events in 10.0h (95% upper bound <= 0.30 FA/hr) |
| **Valid Cargo Loading (`4.35°C`, `PIR=1`)** | `0.0% FA` | `98.0% FA` | `100.0% FA` | **`0.0% FA`** | **`0.0% FA`** | Context (`PIR=1, door<30s`) prevents loading FAs |
| **Early Bearing Fault (`3.0°C`, `0.45g` vib)** | `0.0% det` | `0.0% det` | `10.0% det` | **`100.0% det`** | **`100.0% det`** | Multi-sensor RF catches vibration fault at `3.0°C` |
| **`+0.25 °C/min` Thermal Creep** | `19.34 ± 0.23 min` | `4.09 min` | `0.95 min` | **`5.90 ± 0.10 min` (`10/10`)** (at `4.48°C`) | **`5.37 ± 0.39 min`** | `+13.44 ± 0.25 min` (miss=0) |
| **`+0.40 °C/min` Thermal Creep** | `12.28 ± 0.10 min` | `2.63 min` | `0.66 min` | **`3.76 ± 0.09 min` (`10/10`)** (at `4.49°C`) | **`3.31 ± 0.31 min`** | `+8.52 ± 0.11 min` (miss=0) |
| **`+0.60 °C/min` Thermal Creep** | `8.10 ± 0.11 min` | `1.83 min` | `0.36 min` | **`2.62 ± 0.05 min` (`10/10`)** (at `4.57°C`) | **`2.16 ± 0.14 min`** | `+5.47 ± 0.09 min` (miss=0) |

## 3. End-to-End Runtime Feature Pipeline Accuracy (Held-Out Episodes)
- **Held-Out Test Episodes (`n_test = 240` samples across 8 episodes, raw time-series replayed sequentially through `GatewayAIEngine`):**
  - Raw single-frame `rf.predict()` on live sliding-window features: **`97.50%` (234/240)**
  - Hysteresis-debounced (`N=3`) `rf_pred_code` on live sliding-window features: **`95.42%` (229/240)**

## 4. Concrete Noisy Trajectory Table (Representative Run #1 at `+0.60 °C/min`)

- **First Debounced Pure RF Alarm:** `t = 2.57 min` at `T = 4.62 °C` (`slope = +0.742 °C/min`)
- **Exact First RF + Guardrail Alarm:** `t = 2.17 min` at `T = 4.54 °C`
- **Exact Static (`> 8.0 °C`) Breach:** `t = 8.03 min` at `T = 8.05 °C`
- **Net Lead Time on Run #1:** `+5.46 min` (`+328 sec`)
- **Observed Stability Check:** Outside the test thermal pocket (steps 94..113: 1 expected dip with Guardrail holding `3`), Debounced Pure RF experienced `0` unplanned flicker(s) across the ramp.

| Step | Time (min) | Noisy Temp (°C) | 15-Sample Mean (°C) | Sliding Slope (°C/min) | Vib RMS (g) | Static (>8°C) | Raw RF (`raw_rf_code`) | Debounced RF (`rf_pred_code`) | RF + Guardrail (`ai_status_code`) | Event / Note |
|---:|---:|---:|---:|---:|---:|---|---|---|---|---|
| 1 | **0.03** | 3.03 | 2.97 | +0.102 | 0.158 | OK | `0` | **`0`** | **`0`** |  |
| 15 | **0.50** | 3.29 | 3.16 | +0.865 | 0.178 | OK | `0` | **`0`** | **`0`** |  |
| 30 | **1.00** | 3.58 | 3.43 | +0.246 | 0.180 | OK | `0` | **`0`** | **`0`** |  |
| 45 | **1.50** | 3.87 | 3.73 | +0.453 | 0.162 | OK | `0` | **`0`** | **`0`** |  |
| 60 | **2.00** | 3.94 | 4.00 | +0.664 | 0.157 | OK | `0` | **`0`** | **`0`** |  |
| 65 | **2.17** | 4.54 | 4.15 | +0.869 | 0.157 | OK | `0` | **`0`** | **`3`** | First Debounced Guardrail Alarm (N=3 Confirmed) |
| 75 | **2.50** | 4.62 | 4.41 | +0.748 | 0.158 | OK | `3` | **`0`** | **`3`** |  |
| 77 | **2.57** | 4.62 | 4.46 | +0.742 | 0.172 | OK | `3` | **`3`** | **`3`** | First Debounced Pure RF Alarm (N=3 Confirmed) |
| 90 | **3.00** | 5.05 | 4.69 | +0.949 | 0.176 | OK | `3` | **`3`** | **`3`** |  |
| 107 | **3.57** | 4.25 | 3.76 | +0.360 | 0.140 | OK | `0` | **`0`** | **`3`** | Stress-Test Thermal Pocket (Guardrail Holds 3) |
| 120 | **4.00** | 5.25 | 5.14 | +1.608 | 0.159 | OK | `3` | **`3`** | **`3`** | Debounced RF Re-Confirmed After Stress-Test Pocket |
| 150 | **5.00** | 6.07 | 5.88 | +0.960 | 0.176 | OK | `3` | **`3`** | **`3`** |  |
| 180 | **6.00** | 6.33 | 6.50 | +0.204 | 0.182 | OK | `3` | **`3`** | **`3`** |  |
| 210 | **7.00** | 7.25 | 7.11 | +0.484 | 0.166 | OK | `3` | **`3`** | **`3`** |  |
| 240 | **8.00** | 7.77 | 7.67 | +0.609 | 0.153 | OK | `3` | **`3`** | **`3`** |  |
| 241 | **8.03** | 8.05 | 7.71 | +0.851 | 0.161 | ALARM | `3` | **`3`** | **`3`** | Static >8.0°C Breach |
