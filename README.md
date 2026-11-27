# Proactive Cold-Chain Storage Monitoring & Compressor Predictive Maintenance using Edge-Gateway AI

---

## 1. System Overview & 3-Node Star Architecture

According to the **UNEP Food Waste Index Report (2024)** [1] (**1.05 billion tonnes** of food wasted globally in 2022) and **FAO SOFA (2023)** [2], inefficiencies and breakdowns across agrifood storage and cold chains drive substantial global economic and environmental losses. In immunization logistics, **WHO PQS (`WHO/PQS/E006/EM01.2`)** [3] mandates strict **$2^\circ\text{C}–8^\circ\text{C}$** continuous cold-chain equipment monitoring, as excursions rapidly degrade biological potency.

Traditional cold rooms rely on reactive static thresholds ($T > 8.0^\circ\text{C}$), alerting operators only after thermal inertia has compromised cargo. Recent hierarchical TinyML predictive-maintenance studies [4], [5], [6] show that combining lightweight on-device classifiers with gateway-level multi-feature models improves anomaly detection under constrained MCU budgets. This project implements a **3-Node Distributed Star Topology** over ESP-NOW [7] combined with a **Dual-AI (On-Device TinyML + Edge-Gateway Random Forest)** pipeline:

1. **`NODE_CHAMBER` — Chamber Sensing Node (`[env:node_chamber]` / `[env:node_chamber_real_cooler]` — YoloUNO #1 Inside Cold Chamber):**
   - Reads I2C **DHT20** temperature/humidity (`GPIO 11/12`), **Light Sensor** (`GPIO 1`), and **Condensation/Moisture Sensor** (`GPIO 3`).
   - Supports two interchangeable firmware build profiles on the **same YoloUNO #1 board** (total hardware stays **3 physical boards**):
     - **Benchtop Lab Auto-Calibration (`[env:node_chamber]`, `ENABLE_BENCHTOP_CALIBRATION=1`):** maps ambient classroom temperature ($\approx 26^\circ\text{C}–31^\circ\text{C}$) at boot to a **$3.0^\circ\text{C}$ cold-room demo baseline** while preserving raw `raw_temp_c`, `temp_offset_c`, and `demo_calib_active=1` transparently in telemetry.
     - **Real Cold-Box Mode (`[env:node_chamber_real_cooler]`, `ENABLE_BENCHTOP_CALIBRATION=0`):** disables offset subtraction completely (`temp_c == raw_temp_c`, `temp_offset_c = 0.00`, `demo_calib_active = 0`) for deployment inside a real $2.5^\circ\text{C}–4.0^\circ\text{C}$ insulated foam cooler with gel ice packs. `NODE_DOOR` automatically mirrors `demo_calib_active = 0` from the incoming ESP-NOW packet.
   - Runs **On-Device TinyML (`T04`)** local thermal/moisture pre-screening (`pir=0, vib=0` placeholders on this single-node stage) and transmits `node_type = 1` packets over **ESP-NOW (`T06`)** on Wi-Fi Channel 1 every 2 seconds.
2. **`NODE_COMPRESSOR` — Compressor Vibration Node (OhStem Yolo:Bit S3 — MicroPython `tools/flash_yolobit_s3_com.py` or C++ `[env:node_vib_yolobit]`):**
   - Reads a 10-sample triaxial acceleration burst (`2 ms` spacing) from the onboard **LIS3DH (`0x19` / `0x18`)** on Yolo:Bit S3 (with fallback drivers for **MSA301 `0x26`** and **MPU6050 `0x68`** in C++), subtracts the burst mean magnitude (AC RMS to reject static gravity/tilt), and computes mechanical vibration (`vib_rms`, stationary noise `~0.005–0.012 g`).
   - Threshold rationale (`vib_rms >= 0.38 g`): selected with wide margin above stationary LIS3DH AC RMS noise (verified via `--measure-hardware 50` and `[env:pin_probe_yolobit]`).
   - Supports **Hardware Button Fault Injection** for classroom demonstrations:
     - **Button A (`GPIO 47`)**: Sets `"fault_injected": 1` (`0.58 g` synthetic demo preset, 25-LED matrix turns RED).
     - **Button B (`GPIO 0`)**: Clears fault injection back to live IMU hardware state (25-LED matrix turns GREEN).
   - Transmits `node_type = 3` packets over **ESP-NOW (`T06`)** on Wi-Fi Channel 1 every 2 seconds.
3. **`NODE_DOOR` — Door Bridge & Actuator Node (`[env:node_door]` — YoloUNO #2):**
   - Aggregates ESP-NOW packets from **`NODE_CHAMBER`** and **`NODE_COMPRESSOR`** using `portMUX_TYPE` critical sections, sequence-gap packet loss, and RSSI tracking (`T06`).
   - Reads local **Ultrasonic Door Distance Sensor** (`Grove D10-D9: GPIO 18/21`, `INPUT_PULLDOWN` on ECHO to prevent floating pin false reads; distinguishes physical wire disconnection `-1.0 cm, ultrasonic_ok = 0` from wide-open doors `150.0 cm, ultrasonic_ok = 1`) and **PIR Motion Sensor** (`GPIO 2`), guards disconnected primary sensors locally (`ERR:SENSOR FAULT` on LCD + purple NeoPixel), and runs the **full 6-feature fused TinyML inference (`T04`)** plus **deterministic on-device edge mitigation** (`Door Servo = 0°` on `door_open >= 30s && pir_motion == 0`, `Fan Relay = ON` on compressor fault onset — works even at `3.0 °C` demo baseline or if the PC Gateway disconnects).
   - Hosts the **Channel-1 Locked SoftAP On-Device Web Server (`T07`)**, **CoreIOT HTTP/HTTPS OTA Firmware Updater with redirect support & Ch-1 ESP-NOW restore (`T14`)**, and streams merged JSON telemetry over USB Serial (`115200 bps`) to the PC Edge Gateway (`T08, T09, T15`).

---

## 2. Technology Elements Self-Assessment Mapping

> **Note on `T01`:** Although our firmware communicates with the I2C DHT20 and 16x2 LCD directly via `<Wire.h>`, `T01` in the course rubric specifically requires **Tasmota firmware**. Therefore, `T01` is excluded from the self-assessment table below.
>
> **Note on Pre-Hardware Synthetic Dataset Baseline (`T04, T05, T09`):** Because physical boards are currently being prepared for hardware capture, `ai/coldchain_dataset.csv` (`1,200` time-series samples across `40` episodes; stratified `80/20` episode split = `960` train samples / `32` episodes, `240` held-out test samples / `8` episodes) serves as a **synthetic stress-test baseline**:
> - **TinyML Decision Tree (`T04`):** **`97.92%` (`235/240`, `effective_depth=3`, `leaves=5`, `min_samples_leaf=15`)** on held-out synthetic episodes (splits on `door_dist_cm <= 8.98 cm`, `vib_rms <= 0.32 g`, `temp_c <= 4.64 °C`, `pir_motion` — robust to high HCMC ambient humidity and classroom lighting).
> - **Gateway Random Forest (`T09`):** **`98.33%` (`236/240`, 95% Wilson CI `[95.79%, 99.35%]`)** on held-out episode features, **`97.50%` (`234/240`) raw / `95.42%` (`229/240`) debounced ($N=3$)** in end-to-end runtime `GatewayAIEngine` replay.
> - **Synthetic Monte Carlo Baselines:** Over `10.0` simulated hours (`18,000` stationary noisy steps around `3.00 °C`), `0` false alarms were observed (**95% statistical upper bound `<= 0.30 FA/hr`**), vs. `7.80 FA/hr` for a pure slope detector (`>= 0.35 °C/min`), while detecting `100%` of early mechanical bearing faults (`0.45 g` at `3.0 °C`) vs. `0%` for a static `T > 4.0 °C` rule, with **`+5.47 ± 0.09 min`** early-warning lead time at `+0.60 °C/min`. Real hardware test capture runs via **Data2Model Studio (`http://127.0.0.1:5000`)** and `python gateway/main.py --port COMx --measure-hardware 50`.

| Code | Technology Element | Implementation File(s) | Status | Self-Assessed Target (Pending Live Hardware Evidence) |
| :--- | :--- | :--- | :--- | :---: |
| **T04** | Information inferred by AI (TinyML on device) | `YoloUNO_PlatformIO/include/tinyml_model.h` (`depth=3`, `5 leaves`, `97.92%`, `235/240`) | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T05** | Tooling for data collection, training & exporting TinyML | `ai/data2model_studio/app.py` (`http://127.0.0.1:5000`), `ai/train_tinyml.py` | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T06** | Wireless communication using ESP-NOW | `YoloUNO_PlatformIO/include/espnow_comm.h` (3-Node Star on Ch 1 + CRC + RSSI) | Code Implemented — Ready for Hardware Verification | 1.5 |
| **T07** | On-device web server (local display & control) | `YoloUNO_PlatformIO/include/local_webserver.h` | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T08** | IoT Gateway on PC (aggregates data & distributes RPC) | `gateway/main.py` | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T09** | AI function running on local IoT Gateway | `gateway/ai_engine.py`, `ai/train_gateway_ai.py` (`95.42%` E2E debounced replay) | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T10** | Monitoring and control interface on local IoT Gateway | `gateway/web_dashboard.py` (`http://127.0.0.1:8000`) | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T11** | CoreIOT Templates, Dashboards & remote control | `coreiot/dashboard_template.json` | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T12** | Using RuleChain to develop smart features | `coreiot/rulechain_coldchain.json` (`Device Profile` -> `Message Type Switch`, `Created`-only alarm transitions + `SENSOR_FAULT` branch) | Code Implemented — Ready for Hardware Verification | 1.0 |
| **T13** | Sending alert notifications when data exceeds threshold | `gateway/main.py` (Telegram Bot Thread) & `coreiot/rulechain_coldchain.json` | Code Implemented — Ready for Hardware Verification | 0.5 |
| **T14** | OTA firmware updates for devices | `YoloUNO_PlatformIO/include/ota_updater.h` (`/api/v1/<TOKEN>/firmware?title=...&version=...`) | Code Implemented — Pending Live Flash Test | 2.0 |
| **T15** | IoT Gateway on CoreIOT synchronized with local Gateway | `gateway/main.py` (`v1/gateway/telemetry`, `attributes`, bidirectional `rpc`) | Code Implemented — Ready for Hardware Verification | 2.0 |
| **N06** | Custom-designed dashboard able to detect & record events | `gateway/database.py`, `gateway/web_dashboard.py` (SQLite + CSV Export) | Code Implemented — Ready for Hardware Verification | +1.0 (Bonus) |

### Self-Assessment Summary Breakdown (Per Course Rubric)
- **Self-Assessed Technology Elements:** `14.0 raw pts -> Capped at 8.0 / 8.0 pts (Pending live hardware evidence)`
- **Self-Assessed Advanced Feature (`N06`):** `1.0 / 1.0 pt (Pending live hardware evidence)`
- **Report Score (Max 2.0 pts):** `Graded by Course Instructor (Not self-assessed)`

---

## 3. Signal Provenance & Benchtop Calibration Transparency Table

| Signal / Field | Provenance Category | Physical Source / Calculation | Validity / Transparency Flag |
| :--- | :--- | :--- | :--- |
| `raw_temp_c`, `humidity_pct` | **Real Hardware Sensor** | I2C `DHT20` on GPIO 11/12 (`NODE_CHAMBER` / `NODE_DOOR`) | `"dht20_ok": 1` (`0` -> `SENSOR_FAULT`) |
| `temp_c`, `temp_offset_c` | **Real Physical Temp or Demo Calibration Offset** | `temp_c = raw_temp_c - temp_offset_c` (`Offset = 0.00 °C` in `[env:node_chamber_real_cooler]`; maps boot ambient to $3.0^\circ\text{C}$ in `[env:node_chamber]`) | `"demo_calib_active": 0` (Real Cooler) / `1` (Benchtop) |
| `door_dist_cm` | **Real Hardware Sensor** | `HC-SR04 / Grove Ultrasonic` on D10-D9 GPIO 18/21 (`NODE_DOOR`; `>2500 us` wait = disconnected) | `"ultrasonic_ok": 1` (`0` -> `-1.0 cm`, `SENSOR_FAULT`) |
| `pir_motion`, `light_lux`, `condensation_leak` | **Real Hardware Sensor** | Digital PIR (`GPIO 2`), Analog Light (`GPIO 1`), Moisture (`GPIO 3`), `INPUT_PULLDOWN` | Raw ADC mapping (`ENABLE_BENCHTOP_LIGHT_CLAMP=0`) |
| `compressor_vib_rms` (Normal) | **Real Hardware Sensor** | 10-sample burst from I2C `LIS3DH (0x19)` on Yolo:Bit S3 (C++ fallback: `MSA301 0x26` / `MPU6050 0x68`) | `"imu_hw_ok": 1` (`vib_peer=1` & `imu_hw_ok=0` -> fault/degraded; `vib_peer=0` -> standalone mode) |
| `compressor_vib_rms` (Button A) | **Hardware Fault Injection (Button A)** | Pressing `Button A (GPIO 47)` sets `0.58 g` demo fault preset; `Button B (GPIO 0)` resets | `"fault_injected": 1` |
| `--simulate` Packets | **Software Simulator (`--simulate`)** | Generated by `ColdChainSimulator` in `gateway/simulator.py` | `"simulated_input": 1` (persistent yellow banner in UI) |

---

## 4. 3 Web Interfaces + 1 Cloud Platform & Calculated MQTT Packet Reduction

1. **On-Device Embedded Web Server (`T07` — Port 80 on `NODE_DOOR` SoftAP `192.168.4.1`):** Local Channel-1 view & relay/servo override.
2. **Data2Model Studio Web App (`T05` — `http://127.0.0.1:5000`):** Live Web-Serial capture (appended chronologically with stratified episode IDs), dry-run evaluation vs. explicit `.h` export.
3. **Local Edge-Gateway Dashboard & N06 Event Logger (`T10, N06` — `http://127.0.0.1:8000`):** Live telemetry (with offline canvas fallback if CDN unavailable), Sensor Transparency Table, Simulation vs. Hardware banner, Scenario `0..4` controls, RPC controls (allowlisted + boolean-normalized), and SQLite/CSV audit table.
4. **CoreIOT Cloud Platform (`T11, T12, T13, T15` — `app.coreiot.io`):** Compared with continuous `2 s` telemetry (`15 packets / 30 s`), Gateway adaptive filtering transmits `1 packet / 30 s` during `NORMAL_OPERATION` (**93.3% calculated packet reduction**), switching automatically back to `2 s` real-time streaming during anomalies or cargo loading.

---

## 5. Source Code User Guide (Chapter 6 — Build, Verify & Run Instructions)

```powershell
# 1. Copy secret templates
Copy-Item YoloUNO_PlatformIO\include\config.example.h YoloUNO_PlatformIO\include\secrets.h
Copy-Item gateway\config.example.yaml gateway\config.yaml

# 2. Setup Python >= 3.10 virtual environment
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt

# 3. Regenerate synthetic dataset, train TinyML & Gateway AI, run unit test & simulation verifier
.\.venv\Scripts\python ai\dataset_generator.py
.\.venv\Scripts\python ai\train_tinyml.py
.\.venv\Scripts\python ai\train_gateway_ai.py
.\.venv\Scripts\python gateway\ai_engine.py
.\.venv\Scripts\python gateway\main.py --benchmark

# 4. Probe hardware pins & flash all 3 physical boards (YoloUNO #1, Yolo:Bit S3, YoloUNO #2)
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d YoloUNO_PlatformIO -e pin_probe_yolouno -t upload -t monitor

# 4a. Flash YoloUNO #1 (NODE_CHAMBER) — choose ONE profile for the same board:
#     - Benchtop classroom demo (auto-offset to 3.0°C):
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d YoloUNO_PlatformIO -e node_chamber -t upload
#     - OR Real cold-box / insulated cooler (raw DHT20 physical temp, Offset = 0.00°C):
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d YoloUNO_PlatformIO -e node_chamber_real_cooler -t upload

# 4b. Flash Yolo:Bit S3 (NODE_COMPRESSOR) & YoloUNO #2 (NODE_DOOR)
.\.venv\Scripts\python YoloUNO_PlatformIO\tools\flash_yolobit_s3_com.py COM10
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d YoloUNO_PlatformIO -e node_door -t upload -t monitor

# 5. Live Gateway, Simulation Mode & Real Hardware Measurement Logger (Chapter 4)
.\.venv\Scripts\python gateway\main.py --simulate
.\.venv\Scripts\python gateway\main.py --port COM3
.\.venv\Scripts\python gateway\main.py --port COM3 --measure-hardware 50
```

### Detailed Guides in `docs/`
- [Sim2Sim, Sim2Real, Wiring & Real Cold-Box Deployment Guide](docs/SIM2SIM_AND_SIM2REAL_GUIDE.md)
- [8-Minute Demo Video Script & Rubric Timestamp Mapping (`T04–T15, N06`)](docs/DEMO_VIDEO_SCRIPT.md)
- [CoreIOT OTA Firmware Update Test Guide (`T14`)](docs/OTA_TEST_GUIDE.md)
- [Multi-User & Group Telegram Alert Setup (`T13`)](docs/TELEGRAM_MULTI_USER_GUIDE.md)

---

## 6. References

[1] United Nations Environment Programme (UNEP), *Food Waste Index Report 2024: Think Eat Save — Tracking Progress to Halve Global Food Waste*, Nairobi, Kenya: UNEP, Mar. 2024.  
[2] Food and Agriculture Organization of the United Nations (FAO), *The State of Food and Agriculture 2023: Revealing the True Cost of Food to Transform Agrifood Systems*, Rome, Italy: FAO, Nov. 2023.  
[3] World Health Organization (WHO), *Performance, Quality and Safety (PQS) Equipment Monitoring Specification WHO/PQS/E006/EM01.2: Equipment Monitoring Devices for Equipment Monitoring Systems*, Geneva, Switzerland: WHO, Nov. 2023.  
[4] E. J. Njor, J. Madsen, and X. Fafoutis, "A Primer for TinyML Predictive Maintenance: Input and Model Optimisation," in *Proc. 18th IFIP Int. Conf. Artificial Intelligence Applications and Innovations (AIAI)*, pp. 67–78, 2022.  
[5] R. de la Fuente, L. Radrigan, and A. S. Morales, "Enhancing Predictive Maintenance in Mining Mobile Machinery through a TinyML-enabled Hierarchical Inference Network," *arXiv preprint arXiv:2411.07168*, Nov. 2024.  
[6] A. Lorenc, M. Kuźnar, J. Pobędza, A. Gawlik, and A. Guzowski, "Method for Automatic Detection of the Technical State of Insulated Coolboxes in the Cold Chain Based on IoT Sensor Data," *Materials* (MDPI), 2026.  
[7] Espressif Systems, *ESP-NOW User Guide (ESP-IDF Documentation)* and *ESP32-S3 Technical Reference Manual*, Shanghai, China: Espressif Systems.
