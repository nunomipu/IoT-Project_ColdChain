# Proactive Cold-Chain Storage Monitoring & Compressor Predictive Maintenance using Edge-Gateway AI

**Course:** Internet of Things (CO3037) — Class `CC01`, Group `CC01` (HCMUT, Semester 261)  
**Demo Video (07:09):** [Watch Demo on Google Drive](https://drive.google.com/file/d/1B_r1SkeTcp5fGIBU4fkdbscZejJpSjKD/view?usp=sharing)  
**Report:** Submitted alongside repository as `CC01_CC01_IoTReport.pdf`

| No. | Full Name | Student ID | Assigned Tasks | Share |
| :---: | :--- | :---: | :--- | :---: |
| 1 | Nguyen Ngoc Minh Phuong | 2453046 | 3-Node ESP-NOW Star Firmware (`T04`, `T06`, `T07`), CoreIOT OTA Updater (`T14`), Hardware Integration, Live Benchmarking & PR Integration | 34% |
| 2 | Tran Nguyen Tu | 2453388 | Dual-AI Pipeline & Gateway AI Engine (`T04`, `T09`), Data2Model Studio (`T05`), AI Evaluation Benchmarks & Report | 33% |
| 3 | Huynh Luong Anh Tu | 2453380 | Local PC Edge Gateway & CoreIOT Sync (`T08`, `T15`), Local Dashboard & SQLite/CSV Event Logger (`T10`, `N06`), CoreIOT Dashboard, RuleChain & Telegram Alerts (`T11`, `T12`, `T13`) | 33% |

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
   - Reads local **Ultrasonic Door Distance Sensor** (`Grove D10-D9: GPIO 18/21`, `INPUT_PULLDOWN` on ECHO to prevent floating pin false reads; distinguishes physical wire disconnection `-1.0 cm, ultrasonic_ok = 0` from wide-open doors `150.0 cm, ultrasonic_ok = 1`) and **PIR Motion Sensor** (`GPIO 2`), guards disconnected primary sensors locally (`ERR:SENSOR FAULT` on LCD + purple NeoPixel), updates the LCD/NeoPixel via a `250 ms` fast UI loop (`FAST_UI_POLL_MS`) with ESP-NOW wakeup and differential LCD caching, and runs the **full 6-feature fused TinyML inference (`T04`)** plus **deterministic on-device edge mitigation** (`Door Servo = 0°` on `door_open >= 15s && pir_motion == 0`, configurable via `DOOR_AJAR_TIMEOUT_MS`, or `30s` max with `pir_motion == 1`; `Fan Relay = ON` on compressor fault onset — works even at `3.0 °C` demo baseline or if the PC Gateway disconnects).
   - Hosts the **Channel-1 Locked SoftAP On-Device Web Server (`T07`)**, **CoreIOT HTTP/HTTPS OTA Firmware Updater with redirect support & Ch-1 ESP-NOW restore (`T14`)**, and streams merged JSON telemetry over USB Serial (`115200 bps`) to the PC Edge Gateway (`T08, T09, T15`).

---

## 2. Technology Elements Self-Assessment Mapping

> **Note on `T01`:** Although our firmware communicates with the I2C DHT20 and 16x2 LCD directly via `<Wire.h>`, `T01` in the course rubric specifically requires **Tasmota firmware**. Therefore, `T01` is excluded from the self-assessment table below.
>
> **Verified AI, Hardware & OTA Measurements (`T04–T15`, `N06`):**
> - **Synthetic Training Baseline (`ai/coldchain_dataset.csv`):** `1,200` samples across `40` episodes (stratified `80/20` episode split: `32` train episodes / `960` rows, `8` held-out test episodes / `240` rows).
>   - **TinyML Decision Tree (`T04`):** **`97.92%` (`235/240`, `depth=3`, `leaves=5`)** on held-out episodes.
>   - **Gateway Random Forest (`T09`):** **`98.33%` (`236/240`, 95% Wilson CI `[95.79%, 99.35%]`)** on held-out episodes; **`97.50%` raw / `95.42%` (`229/240`) debounced ($N=3$)** in live replay.
>   - **Synthetic Monte Carlo Baselines (`10.0` hours / `18,000` steps):** `0` stationary false alarms (**95% UB `<= 0.30 FA/hr`** vs. `7.80 FA/hr` for pure slope), `100%` early bearing fault detection (`0.45 g` at `3.0 °C`), `0.0%` cargo-loading false alarms, and **`+5.47 ± 0.09 min`** early-warning lead time at `+0.60 °C/min`.
> - **Live 50-Trial Hardware Benchmark (`COM14`, `docs/benchmark_results/table_4_1_real_metrics.md`):** On-device TinyML **`0.34 µs`**, Gateway RF **`8.073 ms`**, AI + SQLite processing **`17.557 ms`**, USB Serial RPC ACK RTT **`3.179 ms`**, ESP-NOW RSSI **`-43.5 dBm`**, active peer reception **`98.0% / 100.0%`** (cumulative loss **`3.8%`** including startup).
> - **Live CoreIOT OTA & SQLite Audit (`T14`, `N06`):** End-to-end CoreIOT OTA update (`v1.3.0 -> v1.3.1`, `node_door_v1.3.1.bin`, `1,249,184 bytes`) completed cleanly in **`129 s`** (`Reset=SW_REBOOT`, `80 MHz / 7 dBm` brownout protection); SQLite WAL (`gateway/coldchain_events.db`) recorded `4,954` telemetry rows and `486` anomaly events.

| Code | Technology Element | Implementation File(s) | Status | Pts |
| :--- | :--- | :--- | :--- | :---: |
| **T04** | Information inferred by AI (TinyML on device) | `YoloUNO_PlatformIO/include/tinyml_model.h` (`0.34 µs` HW, `97.92%`) | Verified (Hardware + Demo `00:00–05:31`) | 1.0 |
| **T05** | Tooling for data collection, training & exporting TinyML | `ai/data2model_studio/app.py` (`:5000`), `ai/train_tinyml.py` | Verified (Hardware + Demo `01:27–03:22`) | 1.0 |
| **T06** | Wireless communication using ESP-NOW | `YoloUNO_PlatformIO/include/espnow_comm.h` (3-Node Ch-1 Star, CRC, RSSI) | Verified (Hardware + Demo `00:00–01:26, 05:00–05:31`) | 1.5 |
| **T07** | On-device web server (local display & control) | `YoloUNO_PlatformIO/include/local_webserver.h` (`192.168.4.1`) | Verified (Hardware + Demo `05:34–05:57`) | 1.0 |
| **T08** | IoT Gateway on PC (aggregates data & distributes RPC) | `gateway/main.py` (`3.179 ms` Serial RPC RTT) | Verified (Hardware + Demo `01:03–01:26, 06:24–06:41`) | 1.0 |
| **T09** | AI function running on local IoT Gateway | `gateway/ai_engine.py`, `ai/train_gateway_ai.py` (`8.073 ms` HW, `+5.47 min` lead) | Verified (Hardware + Demo `01:03–01:26, 03:25–05:31`) | 1.0 |
| **T10** | Monitoring and control interface on local IoT Gateway | `gateway/web_dashboard.py` (`http://localhost:8000`) | Verified (Hardware + Demo `01:03–01:26`) | 1.0 |
| **T11** | CoreIOT Templates, Dashboards & remote control | `coreiot/dashboard_template.json` (11 widgets, RPC switches) | Verified (Cloud + Demo `06:15–06:41`) | 1.0 |
| **T12** | Using RuleChain to develop smart features | `coreiot/rulechain_coldchain.json` (18 nodes, `Created`-only & `SENSOR_FAULT` branch) | Verified (Cloud + Demo `06:42–06:49`) | 1.0 |
| **T13** | Sending alert notifications when data exceeds threshold | `gateway/main.py` (`@cold_chain_bb_bot` HTTP 200) & RuleChain REST | Verified (Live Bot + Demo `06:48, 07:06–07:07`) | 0.5 |
| **T14** | OTA firmware updates for devices | `YoloUNO_PlatformIO/include/ota_updater.h` (`v1.3.0 -> v1.3.1`, `129 s`) | Verified (Live Flash + Demo `06:50–07:07`) | 2.0 |
| **T15** | IoT Gateway on CoreIOT synchronized with local Gateway | `gateway/main.py` (`v1/gateway/telemetry`, `attributes`, bidirectional `rpc`) | Verified (Cloud Sync + Demo `06:00–06:41`) | 2.0 |
| **N06** | Custom-designed dashboard able to detect & record events | `gateway/database.py`, `gateway/web_dashboard.py` (SQLite WAL + CSV Export) | Verified (Hardware + Demo `01:20–01:26, 07:06–07:07`) | +1.0 (Bonus) |

### Self-Assessment Summary Breakdown (Per Course Rubric)
- **Self-Assessed Technology Elements:** `14.0 raw pts -> Capped at 8.0 / 8.0 pts`
- **Self-Assessed Advanced Feature (`N06`):** `1.0 / 1.0 pt`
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
2. **Data2Model Studio Web App (`T05` — `http://127.0.0.1:5000`):** Live Web-Serial [8] capture (appended chronologically with stratified episode IDs), dry-run evaluation vs. explicit `.h` export.
3. **Local Edge-Gateway Dashboard & N06 Event Logger (`T10, N06` — `http://localhost:8000`):** Live telemetry (with offline canvas fallback if CDN unavailable), Sensor Transparency Table, Simulation vs. Hardware banner, Scenario `0..4` controls, RPC controls (allowlisted + boolean-normalized), and SQLite/CSV audit table.
4. **CoreIOT Cloud Platform (`T11, T12, T13, T15` — `app.coreiot.io`) [9], [10]:** Compared with continuous `2 s` telemetry (`15 packets / 30 s`), Gateway adaptive filtering transmits `1 packet / 30 s` during `NORMAL_OPERATION` (**93.3% calculated packet reduction**), switching automatically back to `2 s` real-time streaming during anomalies or cargo loading, paired with multi-user Telegram alerts [10].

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

# 4b. Flash Yolo:Bit S3 (NODE_COMPRESSOR) & YoloUNO #2 (NODE_DOOR) — replace COMx with your PC's port
.\.venv\Scripts\python YoloUNO_PlatformIO\tools\flash_yolobit_s3_com.py COM10
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -d YoloUNO_PlatformIO -e node_door -t upload -t monitor

# 5. Launch Data2Model Studio (T05 — close Gateway first so COM port is free; open http://127.0.0.1:5000)
.\.venv\Scripts\python ai\data2model_studio\app.py

# 6. Live Gateway, Simulation Mode & Real Hardware Measurement Logger (replace COM14 with your COM port, e.g. COM14 / COM16)
.\.venv\Scripts\python gateway\main.py --simulate
.\.venv\Scripts\python gateway\main.py --port COM14
.\.venv\Scripts\python gateway\main.py --port COM14 --measure-hardware 50

# 7. Trigger Remote CoreIOT OTA Upgrade v1.3.0 -> v1.3.1 (T14, while Live Gateway is running)
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/api/rpc' -Method POST -ContentType 'application/json' -Body '{"method":"triggerOTA","params":1}'
```

---

## 6. References

[1] United Nations Environment Programme (UNEP), *Food Waste Index Report 2024: Think Eat Save — Tracking Progress to Halve Global Food Waste*, Nairobi, Kenya: UNEP, Mar. 2024.  
[2] Food and Agriculture Organization of the United Nations (FAO), *The State of Food and Agriculture 2023: Revealing the True Cost of Food to Transform Agrifood Systems*, Rome, Italy: FAO, Nov. 2023.  
[3] World Health Organization (WHO), *Performance, Quality and Safety (PQS) Equipment Monitoring Specification WHO/PQS/E006/EM01.2: Equipment Monitoring Devices for Equipment Monitoring Systems*, Geneva, Switzerland: WHO, Nov. 2023.  
[4] E. J. Njor, J. Madsen, and X. Fafoutis, "A Primer for TinyML Predictive Maintenance: Input and Model Optimisation," in *Proc. 18th IFIP Int. Conf. Artificial Intelligence Applications and Innovations (AIAI)*, pp. 67–78, 2022.  
[5] R. de la Fuente, L. Radrigan, and A. S. Morales, "Enhancing Predictive Maintenance in Mining Mobile Machinery through a TinyML-enabled Hierarchical Inference Network," *arXiv preprint arXiv:2411.07168*, Nov. 2024.  
[6] A. Lorenc, M. Kuźnar, J. Pobędza, A. Gawlik, and A. Guzowski, "Method for Automatic Detection of the Technical State of Insulated Coolboxes in the Cold Chain Based on IoT Sensor Data," *Materials* (MDPI), 2026.  
[7] Espressif Systems, *ESP-NOW User Guide (ESP-IDF Documentation)* and *ESP32-S3 Technical Reference Manual*, Shanghai, China: Espressif Systems.  
[8] W3C Web Incubator Community Group (WICG), *Web Serial API Specification*, Draft Community Group Report. Available: https://wicg.github.io/serial/  
[9] ThingsBoard Inc. / CoreIOT Platform, *MQTT Gateway API Reference and Rule Engine Documentation*. Available: https://thingsboard.io/docs/reference/gateway-mqtt-api/  
[10] Telegram Messenger LLP, *Telegram Bot API Documentation*. Available: https://core.telegram.org/bots/api
