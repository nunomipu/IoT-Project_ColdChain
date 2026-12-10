# Simulation Pipeline Verification (Synthetic Input — NOT Chapter 4 Hardware Measurements)

> **Note:** Synthetic test results from `ColdChainSimulator`, not hardware measurements. Connect Node 3 via USB Serial and run `python gateway/main.py --port COMx --measure-hardware 50` for real board metrics (`docs/benchmark_results/table_4_1_real_metrics.md`).

- **Total Synthetic Trials Executed:** `100` (Across all 4 Cold-Chain Scenarios)
- **Raw RF Single-Frame (`raw_rf_code`) Accuracy:** `98.0%`
- **Debounced RF (`N=3` `rf_pred_code`) Accuracy:** `96.0%`
- **RF + Debounce + Safety Guardrail Accuracy:** `100.0%`

| Metric | Mean | Min | Max | Target Requirement | Status |
|---|---:|---:|---:|---|---|
| Gateway Software Pipeline Time (AI + SQLite) (ms) | 25.367 | 17.873 | 45.79 | Mean < 50 ms (Max < 250 ms incl. SQLite fsync) | **PASS** |
| Gateway Single-Packet Random Forest Inference Time (ms) | 13.276 | 8.189 | 29.351 | Mean < 25 ms (Max < 60 ms) | **PASS** |
| Synthetic Pipeline Raw RF Single-Frame Sanity Check (%) | 98.0 | 98.0 | 98.0 | >= 90.0 % (Pipeline Sanity Check) | **PASS** |
| Simulation Debounced RF (N=3) Check (%) | 96.0 | 96.0 | 96.0 | >= 94.0 % (Pipeline Sanity Check) | **PASS** |
| Synthetic Pipeline RF + Debounce + Guardrail Sanity Check (%) | 100.0 | 100.0 | 100.0 | >= 95.0 % (Pipeline Sanity Check) | **PASS** |
