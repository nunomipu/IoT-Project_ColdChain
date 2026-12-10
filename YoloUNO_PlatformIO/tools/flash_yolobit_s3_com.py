#!/usr/bin/env python3
"""Upload NODE_COMPRESSOR script to Yolo:Bit S3 via serial."""

import sys
import time
import base64
import serial

YOLOBIT_MAIN_PY = """import time, math, struct, machine, network, espnow, neopixel, yolobit

BTN_A = machine.Pin(47, machine.Pin.IN, machine.Pin.PULL_UP)
BTN_B = machine.Pin(0, machine.Pin.IN, machine.Pin.PULL_UP)
NP = neopixel.NeoPixel(machine.Pin(45), 25)
BCAST = b'\\xff\\xff\\xff\\xff\\xff\\xff'

def set_leds(r, g, b):
    for i in range(25):
        NP[i] = (r, g, b)
    NP.write()

sta = network.WLAN(network.STA_IF)
sta.active(True)
try:
    sta.disconnect()
except Exception:
    pass
try:
    sta.config(channel=1)
except Exception:
    pass

e = espnow.ESPNow()
e.active(True)
try:
    e.add_peer(BCAST)
except Exception:
    pass

fault_injected = 0
seq = 0
last_ms = time.ticks_ms()
set_leds(0, 35, 0)
print("[NODE_COMPRESSOR (Yolo:Bit S3)] Compressor Vibration Star Node Ready (I2C LIS3DH 0x19 + Btn A GPIO47 / Btn B GPIO0)")

def sample_and_send(repeat_on_event=False):
    global seq
    mags = []
    for _ in range(10):
        try:
            v = yolobit.accelerometer.get_values()
            ax = v[0] / 9.80665
            ay = v[1] / 9.80665
            az = v[2] / 9.80665
            mags.append(math.sqrt(ax * ax + ay * ay + az * az))
        except Exception:
            break
        time.sleep_ms(2)

    if len(mags) > 1:
        imu_hw_ok = 1
        mean_m = sum(mags) / len(mags)
        hw_rms = math.sqrt(sum((m - mean_m) ** 2 for m in mags) / len(mags))
    else:
        imu_hw_ok = 0
        hw_rms = 0.0

    vib_rms = max(hw_rms, 0.58) if fault_injected else hw_rms
    if fault_injected:
        set_leds(50, 0, 0)
    else:
        set_leds(0, 35, 0)

    sends = 2 if repeat_on_event else 1
    for idx in range(sends):
        seq += 1
        body = struct.pack(
            '<BI7fBB',
            3, seq, 3.0, 3.0, 0.0, 80.0, 0.0, float(vib_rms), 0.0,
            imu_hw_ok, fault_injected
        )
        crc = 0x5A
        for b in body:
            crc ^= b
        pkt = body + bytes([crc])
        try:
            e.send(BCAST, pkt, False)
        except Exception:
            pass
        if idx + 1 < sends:
            time.sleep_ms(40)

    print(
        '{"node_id":"NODE_COMPRESSOR","role":"NODE_COMPRESSOR","seq":%d,'
        '"compressor_vib_rms":%.3f,"imu_hw_ok":%d,"fault_injected":%d}'
        % (seq, vib_rms, imu_hw_ok, fault_injected)
    )

while True:
    event_changed = False
    if BTN_A.value() == 0:
        if not fault_injected:
            fault_injected = 1
            set_leds(50, 0, 0)
            print("[NODE_COMPRESSOR (Yolo:Bit)] Button A Pressed -> INJECTING COMPRESSOR VIBRATION FAULT (vib_rms = 0.58 g)!")
            event_changed = True
    if BTN_B.value() == 0:
        if fault_injected:
            fault_injected = 0
            set_leds(0, 35, 0)
            print("[NODE_COMPRESSOR (Yolo:Bit)] Button B Pressed -> RESETTING COMPRESSOR VIBRATION TO HARDWARE STATE.")
            event_changed = True

    now_ms = time.ticks_ms()
    if event_changed:
        last_ms = now_ms
        sample_and_send(repeat_on_event=True)
    elif time.ticks_diff(now_ms, last_ms) >= 2000:
        last_ms = now_ms
        sample_and_send(repeat_on_event=False)
    time.sleep_ms(20)
"""


def send_repl_line(s: serial.Serial, line: str, wait_sec: float = 0.06) -> str:
    s.write((line + "\r\n").encode("ascii"))
    time.sleep(wait_sec)
    return s.read_all().decode(errors="ignore")


def open_yolobit_serial(port: str, baudrate: int = 115200) -> serial.Serial:
    """Open ESP32-S3 TinyUSB CDC (303A:4001) cleanly on Windows without DTR/RTS reset glitches."""
    last_exc = None
    for attempt in range(1, 4):
        try:
            s = serial.Serial()
            s.port = port
            s.baudrate = baudrate
            s.timeout = 1.0
            s.write_timeout = 2.0
            s.rtscts = False
            s.dsrdtr = False
            s.dtr = False
            s.rts = False
            s.open()
            time.sleep(0.15)
            return s
        except serial.SerialException as exc:
            last_exc = exc
            if attempt < 3:
                print(f"[Yolo:Bit S3 Uploader] Open attempt {attempt} failed ({exc}); retrying...")
                time.sleep(0.8)
    raise last_exc


def main():
    port = sys.argv[1] if len(sys.argv) > 1 else "COM10"
    print(f"[Yolo:Bit S3 Uploader] Connecting to {port} @ 115200 bps...")
    s = open_yolobit_serial(port, 115200)
    s.write(b"\x03\x03\r\n\x03\r\n")
    time.sleep(0.4)
    s.read_all()

    raw_bytes = YOLOBIT_MAIN_PY.encode("utf-8")
    send_repl_line(s, "import ubinascii, os; f=open('main.py','wb')", 0.1)

    chunk_size = 45
    for i in range(0, len(raw_bytes), chunk_size):
        b64_chunk = base64.b64encode(raw_bytes[i : i + chunk_size]).decode("ascii")
        send_repl_line(s, f"f.write(ubinascii.a2b_base64('{b64_chunk}'))", 0.04)

    out = send_repl_line(s, "f.close(); print('SAVED_BYTES:', os.stat('main.py')[6])", 0.2)
    print(f"[Yolo:Bit S3 Uploader] Target size={len(raw_bytes)} | Device response:\n{out.strip()}")

    print("[Yolo:Bit S3 Uploader] Launching NODE_COMPRESSOR and capturing 3 live packets...")
    s.write(b"exec(open('main.py').read())\r\n")
    captured = 0
    t0 = time.time()
    while captured < 3 and (time.time() - t0) < 10.0:
        line = s.readline().decode(errors="ignore").strip()
        if line:
            print("  ->", line)
            if line.startswith("{") and "NODE_COMPRESSOR" in line:
                captured += 1
    s.close()
    print("[Yolo:Bit S3 Uploader] Done! NODE_COMPRESSOR is now saved to main.py and running live.")


if __name__ == "__main__":
    main()
