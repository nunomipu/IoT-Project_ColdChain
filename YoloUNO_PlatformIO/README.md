# YoloUNO & Yolo:Bit 3-Node Star Firmware (`YoloUNO_PlatformIO`)

This PlatformIO project builds the 3 firmware roles for the Cold-Chain Star Network:

- **`[env:node_chamber]` (`NODE_CHAMBER` — YoloUNO #1 Inside Cold Chamber):**
  Reads I2C `DHT20`, Light (`GPIO 1`), and Condensation (`GPIO 3`), runs local TinyML thermal pre-screening (`T04`), and broadcasts ESP-NOW packets on Wi-Fi Channel 1 (`T06`).
- **`[env:node_vib_yolobit]` (`NODE_COMPRESSOR` — OhStem Yolo:Bit ESP32):**
  Reads 10-sample burst acceleration registers from `MSA301 (0x26)` / `MPU6050 (0x68)` (`GPIO 21/22`), supports Button A (`GPIO 14`) fault injection and Button B (`GPIO 27`) reset, and broadcasts ESP-NOW packets on Wi-Fi Channel 1 (`T06`).
- **`[env:node_door]` (`NODE_DOOR` — YoloUNO #2 Door Master Bridge):**
  Receives ESP-NOW packets from `NODE_CHAMBER` and `NODE_COMPRESSOR`, reads Ultrasonic (`GPIO 18/17`) and PIR (`GPIO 2`), runs full 6-feature fused TinyML inference (`T04`) + autonomous on-device mitigation, hosts the local Web Server (`T07`) and CoreIOT HTTP OTA client (`T14`), and streams JSON telemetry over USB Serial (`115200 bps`) to the PC Edge Gateway.

## Build & Upload Commands

```powershell
# Compile all 3 firmware environments:
pio run -e node_chamber -e node_vib_yolobit -e node_door

# Upload to each physical board:
pio run -e node_chamber -t upload
pio run -e node_vib_yolobit -t upload
pio run -e node_door -t upload
```
