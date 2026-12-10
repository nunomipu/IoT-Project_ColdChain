# Chapter 4 — Real Hardware Measurement Report (`table_4_1_real_metrics.md`)

- **Physical Serial Port:** `COM14` (`115200` bps)
- **Total Live Hardware Trials Captured:** `50`
- **Raw Trial Log CSV:** `docs/benchmark_results/real_hardware_trials_raw.csv`

| Metric | Mean | Min | Max | Target Requirement |
|---|---:|---:|---:|---|
| On-Device TinyML Inference Time (us) [ESP32-S3 micros()] | 0.34 | 0.28 | 0.39 | < 500 us |
| ESP-NOW Active Peer Reception Rate (%) [NODE_CHAMBER / NODE_COMPRESSOR] | Ch: 98.0% / Vib: 100.0% | 98.0 | 100.0 | 100.0 % (3-Node Star Active) |
| ESP-NOW Cumulative Packet Loss (%) [Active Peer Trials Only] | 3.8 | 3.3 | 4.5 | < 2.0 % |
| ESP-NOW Received Signal Strength RSSI (dBm) [Active Peer Trials Only] | -43.5 | -61.0 | -32.0 | > -85 dBm |
| Gateway Single-Sample Random Forest Inference Time (ms) [perf_counter] | 8.073 | 3.778 | 11.177 | < 25 ms |
| Gateway Software Processing Time (AI + SQLite Ingestion) (ms) [Wall-Clock] | 17.557 | 9.373 | 31.666 | < 50 ms |
| Bidirectional USB Serial RPC Round-Trip (ms) [Hardware ACK] | 3.179 | 1.908 | 4.048 | < 150 ms |
