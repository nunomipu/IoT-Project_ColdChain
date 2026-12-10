#!/usr/bin/env python3
"""flask web dashboard and rest api for live telemetry, rpc controls, and event logs."""

import os
from flask import Flask, jsonify, request, Response, send_file
from flask_cors import CORS

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Cold-Chain Gateway Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    :root {
      --bg: #0b1120;
      --card: #1e293b;
      --border: #334155;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: 'Segoe UI', system-ui, sans-serif;
      background: var(--bg);
      color: var(--text);
      padding: 18px 24px;
    }
    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 1px solid var(--border);
      padding-bottom: 12px;
      margin-bottom: 16px;
    }
    h1 { margin: 0; font-size: 1.35rem; color: var(--accent); }
    .sub { font-size: 0.85rem; color: var(--muted); margin-top: 3px; }
    .status-badge {
      padding: 8px 16px;
      border-radius: 999px;
      font-weight: 700;
      font-size: 0.9rem;
      background: #065f46;
      color: #6ee7b7;
    }
    .kpi-grid {
      display: grid;
      grid-template-columns: repeat(6, 1fr);
      gap: 12px;
      margin-bottom: 16px;
    }
    .kpi {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 12px;
    }
    .kpi .lbl { font-size: 0.75rem; color: var(--muted); }
    .kpi .val { font-size: 1.3rem; font-weight: 700; margin-top: 4px; }
    .main-grid {
      display: grid;
      grid-template-columns: 2fr 1fr;
      gap: 16px;
      margin-bottom: 16px;
    }
    .panel {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 14px;
      margin-bottom: 16px;
    }
    .panel h2 {
      margin: 0 0 10px;
      font-size: 1rem;
      color: #e2e8f0;
      border-bottom: 1px solid var(--border);
      padding-bottom: 6px;
    }
    button {
      background: var(--accent);
      color: #0f172a;
      border: none;
      padding: 8px 13px;
      border-radius: 6px;
      font-weight: 700;
      cursor: pointer;
      margin-right: 6px;
      margin-bottom: 6px;
    }
    button.warn { background: #f59e0b; }
    button.danger { background: #ef4444; color: #fff; }
    button.secondary { background: #6d28d9; color: #fff; }
    button.telegram { background: #0284c7; color: #fff; }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.82rem;
    }
    th, td {
      border: 1px solid var(--border);
      padding: 7px 9px;
      text-align: left;
    }
    th { background: #0f172a; color: var(--muted); }
    .tag-live { color: #4ade80; font-weight: 700; }
    .tag-fault { color: #f59e0b; font-weight: 700; }
    .tag-disc { color: #94a3b8; font-weight: 700; }
    .mode-banner {
      padding: 8px 14px;
      border-radius: 8px;
      margin-bottom: 14px;
      font-weight: 700;
      font-size: 0.85rem;
      display: none;
    }
  </style>
</head>
<body>
  <div id="modeBanner" class="mode-banner"></div>
  <header>
    <div>
      <h1>Cold-Chain Gateway &amp; AI Monitor</h1>
      <div class="sub">3-Node ESP-NOW Telemetry, AI Anomaly Detection &amp; Event Log</div>
    </div>
    <div id="aiBadge" class="status-badge">AI: NORMAL_OPERATION</div>
  </header>

  <div class="kpi-grid">
    <div class="kpi"><div class="lbl">Chamber Temp</div><div class="val" id="kTemp">-- °C</div></div>
    <div class="kpi"><div class="lbl">Thermal Slope (dT/dt)</div><div class="val" id="kSlope">-- °C/min</div></div>
    <div class="kpi"><div class="lbl">Humidity / Dew Point</div><div class="val" id="kHum">-- %</div></div>
    <div class="kpi"><div class="lbl">Door Open Duration</div><div class="val" id="kDoor">-- s</div></div>
    <div class="kpi"><div class="lbl">Compressor Vibration</div><div class="val" id="kVib">-- g</div></div>
    <div class="kpi"><div class="lbl">Time-to-Threshold (8°C)</div><div class="val" id="kEttt">-- min</div></div>
  </div>

  <div class="main-grid">
    <div class="panel" style="margin-bottom:0;">
      <h2>Live Cold-Room Telemetry &amp; Thermal Drift (dT/dt)</h2>
      <canvas id="telemetryChart" height="110"></canvas>
    </div>
    <div class="panel" style="margin-bottom:0;">
      <h2>Device Control &amp; Alert Test</h2>
      <p style="font-size:0.82rem;color:var(--muted);margin-top:0;">
        Send bidirectional RPC commands to YoloUNO Node &amp; test instant Telegram alerts:
      </p>
      <div>
        <button onclick="sendRpc('setFanRelay', 1)">Fan Relay: ON</button>
        <button class="warn" onclick="sendRpc('setFanRelay', 0)">Fan Relay: OFF</button>
        <button onclick="sendRpc('setDoorServo', 0)">Close Door (0°)</button>
        <button class="warn" onclick="sendRpc('setDoorServo', 90)">Open Door (90°)</button>
        <button class="telegram" onclick="testTelegramAlert()">Test Telegram Alert</button>
      </div>
      <div id="tgStatus" style="font-size:0.78rem;color:#38bdf8;margin-top:4px;"></div>
      <h2 style="margin-top:12px;">Test Scenario Selector (Simulation Mode)</h2>
      <div>
        <button onclick="setScenario(-1)">Auto-Cycle</button>
        <button onclick="setScenario(0)">0: Normal</button>
        <button class="warn" onclick="setScenario(1)">1: Cargo Loading</button>
        <button class="danger" onclick="setScenario(2)">2: Door Ajar Leak</button>
        <button class="danger" onclick="setScenario(3)">3: Compressor Fault</button>
        <button class="secondary" onclick="setScenario(4)">4: Sensor Fault</button>
      </div>
      <div id="gwStats" style="margin-top:10px;font-size:0.8rem;color:var(--muted);"></div>
    </div>
  </div>

  <div class="panel">
    <h2>Sensor Source &amp; Calibration Transparency Table</h2>
    <table>
      <thead>
        <tr>
          <th>Signal / Subsystem</th>
          <th>Source Node</th>
          <th>Hardware Status</th>
          <th>Raw Reading</th>
          <th>Calibrated / Active Value</th>
        </tr>
      </thead>
      <tbody id="transparencyBody">
        <tr><td colspan="5">Waiting for telemetry packet...</td></tr>
      </tbody>
    </table>
  </div>

  <div class="panel">
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <h2>Anomaly Events Log (SQLite &amp; CSV)</h2>
      <a href="/api/events/export" target="_blank"><button>Export Events CSV</button></a>
    </div>
    <table>
      <thead>
        <tr>
          <th>ID</th>
          <th>Timestamp</th>
          <th>Node</th>
          <th>AI Diagnosis (Root Cause)</th>
          <th>Peak Temp (°C)</th>
          <th>Slope (°C/min)</th>
          <th>Humidity (%)</th>
          <th>Door Open (s)</th>
          <th>Automated Mitigation Action</th>
        </tr>
      </thead>
      <tbody id="eventsBody"></tbody>
    </table>
  </div>

  <script>
    const chartCanvas = document.getElementById('telemetryChart');
    const ctx = chartCanvas.getContext('2d');
    let chart = null;
    if (typeof Chart !== 'undefined') {
      chart = new Chart(ctx, {
        type: 'line',
        data: {
          labels: [],
          datasets: [
            { label: 'Temperature (°C)', data: [], borderColor: '#38bdf8', tension: 0.25 },
            { label: 'Thermal Slope (°C/min)', data: [], borderColor: '#f59e0b', tension: 0.25 },
            { label: 'Dew Point (°C)', data: [], borderColor: '#a855f7', tension: 0.25 }
          ]
        },
        options: {
          responsive: true,
          animation: false,
          scales: {
            x: { ticks: { color: '#94a3b8' } },
            y: { ticks: { color: '#94a3b8' } }
          },
          plugins: { legend: { labels: { color: '#f8fafc' } } }
        }
      });
    }

    function drawOfflineFallbackChart(hist) {
      const w = chartCanvas.width = chartCanvas.clientWidth || 640;
      const h = chartCanvas.height = 240;
      ctx.fillStyle = '#0f172a';
      ctx.fillRect(0, 0, w, h);
      if (!hist.length) return;
      const temps = hist.map(p => Number(p.temp_c || 0));
      const slopes = hist.map(p => Number(p.temp_slope_deg_min || 0));
      const allVals = temps.concat(slopes).concat([0, 8]);
      const minV = Math.min(...allVals) - 0.5;
      const maxV = Math.max(...allVals) + 0.5;
      const plotSeries = (arr, color) => {
        ctx.strokeStyle = color;
        ctx.lineWidth = 2;
        ctx.beginPath();
        arr.forEach((v, idx) => {
          const x = 20 + (idx / Math.max(1, arr.length - 1)) * (w - 40);
          const y = h - 24 - ((v - minV) / Math.max(1e-6, maxV - minV)) * (h - 44);
          if (idx === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
        });
        ctx.stroke();
      };
      plotSeries(temps, '#38bdf8');
      plotSeries(slopes, '#f59e0b');
      ctx.fillStyle = '#94a3b8';
      ctx.font = '12px sans-serif';
      ctx.fillText('Offline Canvas Fallback (Chart.js CDN unavailable) — Blue: Temp (°C) | Amber: Slope (°C/min)', 14, 18);
    }

    async function sendRpc(method, params) {
      await fetch('/api/rpc', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ method, params })
      });
      refreshDashboard();
    }

    async function testTelegramAlert() {
      document.getElementById('tgStatus').textContent = 'Dispatching Telegram alert...';
      const res = await fetch('/api/test_telegram', { method: 'POST' });
      const data = await res.json();
      document.getElementById('tgStatus').textContent = data.message || 'Telegram alert dispatched!';
    }

    async function setScenario(sc) {
      await fetch('/api/scenario', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scenario: sc })
      });
      refreshDashboard();
    }

    function fmtBadge(status) {
      if (status === 'LIVE HARDWARE') return '<span class="tag-live">LIVE HARDWARE</span>';
      if (status === 'FAULT INJECTED' || status === 'CALIBRATED OFFSET') return `<span class="tag-fault">${status}</span>`;
      return `<span class="tag-disc">${status}</span>`;
    }

    function escapeHtml(s) {
      return String(s ?? '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
    }

    let dashBusy = false;
    async function refreshDashboard() {
      if (dashBusy) return;
      dashBusy = true;
      try {
        const res = await fetch('/api/state', { cache: 'no-store' });
        const data = await res.json();
        const cur = data.latest || {};
        if (cur.temp_c !== undefined) {
          const isSim = Boolean(cur.simulated_input);
          const banner = document.getElementById('modeBanner');
          banner.style.display = 'block';
          if (isSim) {
            banner.style.background = '#78350f';
            banner.style.color = '#fde68a';
            banner.textContent = '⚠️ SIMULATION MODE ACTIVE — Displaying Synthetic Telemetry from ColdChainSimulator (Connect NODE_DOOR via USB Serial for Live Hardware)';
          } else {
            banner.style.background = '#064e3b';
            banner.style.color = '#6ee7b7';
            banner.textContent = '🟢 LIVE HARDWARE STREAM ACTIVE — Receiving Physical Telemetry via USB Serial';
          }

          document.getElementById('kTemp').textContent = cur.temp_c.toFixed(2) + ' °C';
          document.getElementById('kSlope').textContent = (cur.temp_slope_deg_min >= 0 ? '+' : '') + cur.temp_slope_deg_min.toFixed(2) + ' °C/min';
          document.getElementById('kHum').textContent = cur.humidity_pct.toFixed(1) + '% / ' + (cur.dew_point_c || 0).toFixed(1) + '°C';
          const distStr = (cur.ultrasonic_ok || cur.simulated_input) && cur.door_dist_cm >= 0
            ? cur.door_dist_cm.toFixed(1) + ' cm'
            : 'N/A';
          document.getElementById('kDoor').textContent = (cur.door_open_sec || 0).toFixed(0) + ' s (' + distStr + ')';
          document.getElementById('kVib').textContent = (cur.compressor_vib_rms || 0).toFixed(3) + ' g';
          if (cur.ai_status_code === -1 || cur.ettt_min < 0) {
            document.getElementById('kEttt').textContent = 'N/A (Fault)';
          } else {
            document.getElementById('kEttt').textContent = cur.ettt_min > 200 ? 'Safe (>3h)' : cur.ettt_min.toFixed(1) + ' min';
          }

          const badge = document.getElementById('aiBadge');
          if (cur.ai_status_code === -1) {
            badge.textContent = `AI [-1]: SENSOR_FAULT — Check Wiring (${cur.sensor_fault_reason || 'DISCONNECTED'})`;
            badge.style.background = '#4c1d95';
            badge.style.color = '#e9d5ff';
          } else if (cur.ai_status_code === 0) {
            badge.textContent = `AI [0]: ${cur.ai_diagnosis}`;
            badge.style.background = '#065f46';
            badge.style.color = '#6ee7b7';
          } else if (cur.ai_status_code === 1) {
            badge.textContent = `AI [1]: ${cur.ai_diagnosis}`;
            badge.style.background = '#78350f';
            badge.style.color = '#fde68a';
          } else {
            badge.textContent = `AI [${cur.ai_status_code}]: ${cur.ai_diagnosis}`;
            badge.style.background = '#7f1d1d';
            badge.style.color = '#fca5a5';
          }

          document.getElementById('gwStats').innerHTML =
            `Pure RF: <b>${cur.rf_diagnosis || cur.ai_diagnosis} [${cur.rf_pred_code ?? cur.ai_status_code}]</b> | ` +
            `Guardrail Override: <b>${cur.guardrail_triggered ? 'YES (' + cur.safety_override_code + ')' : 'NONE'}</b><br/>` +
            `Gateway AI Inference: <b>${cur.gateway_ai_infer_ms} ms</b> | TinyML: <b>${cur.tinyml_infer_us} us</b> | ` +
            `ESP-NOW Loss: <b>${cur.espnow_loss_pct}%</b> | Fan Relay: <b>${cur.fan_relay ? 'ON' : 'OFF'}</b> | ` +
            `Door Servo: <b>${cur.door_servo_angle}°</b>`;

          const dhtStatus = isSim ? 'SIMULATED' : (cur.dht20_ok ? 'LIVE HARDWARE' : 'DISCONNECTED (N/A)');
          const usStatus = isSim ? 'SIMULATED' : (cur.ultrasonic_ok ? 'LIVE HARDWARE' : 'DISCONNECTED (N/A)');
          const chPeerStatus = cur.chamber_peer ? 'LIVE HARDWARE' : 'DISCONNECTED (N/A)';
          let imuStatus = 'DISCONNECTED (N/A)';
          if (cur.fault_injected) imuStatus = 'FAULT INJECTED';
          else if (isSim) imuStatus = 'SIMULATED';
          else if (cur.imu_hw_ok) imuStatus = 'LIVE HARDWARE';
          const calibStatus = cur.demo_calib_active ? 'CALIBRATED OFFSET' : 'LIVE HARDWARE';

          const rawTemp = (cur.raw_temp_c !== undefined) ? cur.raw_temp_c.toFixed(2) + ' °C' : cur.temp_c.toFixed(2) + ' °C';
          const offsetTemp = (cur.temp_offset_c !== undefined) ? ('-' + cur.temp_offset_c.toFixed(2) + ' °C') : '0.00 °C';

          document.getElementById('transparencyBody').innerHTML = `
            <tr>
              <td><b>DHT20 Temp &amp; Humidity</b></td>
              <td>${cur.chamber_peer ? 'NODE_CHAMBER (YoloUNO #1 ESP-NOW)' : 'NODE_DOOR Local I2C (GPIO 11/12)'}</td>
              <td>${fmtBadge(dhtStatus)}</td>
              <td>${rawTemp} / ${cur.humidity_pct.toFixed(1)}%</td>
              <td>${cur.temp_c.toFixed(2)} °C (Dew: ${(cur.dew_point_c || 0).toFixed(1)} °C)</td>
            </tr>
            <tr>
              <td><b>Ultrasonic Door Sensor</b></td>
              <td>NODE_DOOR (YoloUNO #2 Door Bridge, Grove D10-D9: GPIO 18/21)</td>
              <td>${fmtBadge(usStatus)}</td>
              <td>${cur.door_dist_cm >= 0 ? cur.door_dist_cm.toFixed(1) + ' cm' : '-1.0 cm (No Echo)'}</td>
              <td>Door Open: ${(cur.door_open_sec || 0).toFixed(1)} s</td>
            </tr>
            <tr>
              <td><b>Chamber Peer (ESP-NOW)</b></td>
              <td>NODE_CHAMBER (YoloUNO #1)</td>
              <td>${fmtBadge(chPeerStatus)}</td>
              <td>Loss: ${cur.espnow_loss_pct}% | RSSI: ${cur.espnow_rssi ?? 0} dBm</td>
              <td>${cur.chamber_peer ? 'Synchronized on Wi-Fi Ch 1' : 'Single-Board Standalone Mode'}</td>
            </tr>
            <tr>
              <td><b>Yolo:Bit S3 IMU (LIS3DH / MSA301 / MPU6050)</b></td>
              <td>NODE_COMPRESSOR (Yolo:Bit Star Peer)</td>
              <td>${fmtBadge(imuStatus)}</td>
              <td>I2C 10-Sample Burst RMS</td>
              <td>${(cur.compressor_vib_rms || 0).toFixed(3)} g ${cur.fault_injected ? '(Button A Active)' : ''}</td>
            </tr>
            <tr>
              <td><b>Benchtop Offset Calibration</b></td>
              <td>Edge Auto-Calibration (NODE_CHAMBER / NODE_DOOR)</td>
              <td>${fmtBadge(calibStatus)}</td>
              <td>Ambient Raw: ${rawTemp}</td>
              <td>${cur.demo_calib_active ? `Offset Applied: ${offsetTemp} (Target 3.00 °C)` : '0.00 °C (Direct Physical Cold-Box Reading)'}</td>
            </tr>
          `;
        }

        const hist = data.history || [];
        if (chart) {
          chart.data.labels = hist.map(h => (h.timestamp || '').split(' ')[1] || h.seq);
          chart.data.datasets[0].data = hist.map(h => h.temp_c);
          chart.data.datasets[1].data = hist.map(h => h.temp_slope_deg_min);
          chart.data.datasets[2].data = hist.map(h => h.dew_point_c);
          chart.update();
        } else {
          drawOfflineFallbackChart(hist);
        }

        const tbody = document.getElementById('eventsBody');
        tbody.innerHTML = '';
        (data.events || []).forEach(ev => {
          const tr = document.createElement('tr');
          const color = ev.status_code === -1 ? '#c084fc' : '#f87171';
          tr.innerHTML = `<td>#${Number(ev.id)}</td><td>${escapeHtml(ev.event_time)}</td><td>${escapeHtml(ev.node_id)}</td>
            <td style="color:${color};font-weight:700">${escapeHtml(ev.root_cause)}</td>
            <td>${Number(ev.peak_temp_c).toFixed(2)}</td><td>+${Number(ev.temp_slope_deg_min).toFixed(2)}</td>
            <td>${Number(ev.humidity_pct).toFixed(1)}%</td><td>${Number(ev.door_open_sec).toFixed(0)}s</td>
            <td>${escapeHtml(ev.recommended_action)}</td>`;
          tbody.appendChild(tr);
        });
      } catch (e) {} finally {
        dashBusy = false;
      }
    }

    setInterval(refreshDashboard, 2000);
    refreshDashboard();
  </script>
</body>
</html>
"""

ALLOWED_RPC_METHODS = {"setFanRelay", "setDoorServo", "triggerOTA"}


def create_dashboard_app(gateway_controller) -> Flask:
    app = Flask(__name__)
    CORS(app, resources={r"/api/*": {"origins": ["http://localhost:8000", "http://127.0.0.1:8000"]}})

    @app.route("/")
    def index():
        return Response(DASHBOARD_HTML, mimetype="text/html")

    @app.route("/api/state", methods=["GET"])
    def api_state():
        return jsonify({
            "latest": gateway_controller.latest_packet,
            "history": gateway_controller.db.get_recent_telemetry(limit=30),
            "events": gateway_controller.db.get_recent_events(limit=20),
        })

    @app.route("/api/rpc", methods=["POST"])
    def api_rpc():
        payload = request.get_json(silent=True) or {}
        method = str(payload.get("method", ""))
        if method not in ALLOWED_RPC_METHODS:
            return jsonify({"status": "error", "message": f"Method '{method}' not allowed"}), 400
        params = payload.get("params", 0)
        res = gateway_controller.send_rpc_to_device(method, params)
        return jsonify({"status": "ok", "rpc": res})

    @app.route("/api/test_telegram", methods=["POST"])
    def api_test_telegram():
        pkt = gateway_controller.latest_packet or {
            "node_id": "COLD_ROOM_01",
            "temp_c": 7.4,
            "temp_slope_deg_min": 1.85,
            "humidity_pct": 91.2,
            "door_open_sec": 42.0,
            "ettt_min": 3.2,
        }
        test_event = {
            "id": 999,
            "node_id": pkt.get("node_id", "COLD_ROOM_01"),
            "status_code": 2,
            "root_cause": pkt.get("ai_diagnosis", "ALARM_DOOR_AJAR_LEAK"),
            "peak_temp_c": float(pkt.get("temp_c", 7.4)),
            "temp_slope_deg_min": float(pkt.get("temp_slope_deg_min", 1.85)),
            "humidity_pct": float(pkt.get("humidity_pct", 91.2)),
            "door_open_sec": float(pkt.get("door_open_sec", 42.0)),
            "recommended_action": "Auto-close Door Servo (0 deg) & send Telegram alert",
        }
        gateway_controller.send_telegram_alert(test_event, pkt, force=True)
        return jsonify({
            "status": "ok",
            "message": "Telegram alert triggered in background thread (check console & Telegram Bot)!",
        })

    @app.route("/api/scenario", methods=["POST"])
    def api_scenario():
        payload = request.get_json(silent=True) or {}
        sc = int(payload.get("scenario", -1))
        gateway_controller.forced_scenario = None if sc < 0 else sc
        return jsonify({"status": "ok", "forced_scenario": gateway_controller.forced_scenario})

    @app.route("/api/events/export", methods=["GET"])
    def api_export_events():
        out_path = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "exported_anomaly_events.csv"
        )
        gateway_controller.db.export_events_to_csv(out_path)
        return send_file(out_path, as_attachment=True, download_name="coldchain_anomaly_events.csv")

    return app
