# Avishkaar – SolarFleet string monitor demo

## arduino/
- `inverter_sim_strings/` – ESP32-WROOM sketch that simulates the inverter and its PV strings (Modbus RTU slave).
- `gateway_s3_bridge/` – ESP32-S3 sketch that polls the inverter over Modbus RTU every 2 s and forwards readings to the Pi over Wi-Fi. Set `WIFI_SSID` / `WIFI_PASS` (2.4 GHz hotspot) before flashing.

## raspberry-pi/
Edge app: `edge.py` (ingest, string-fault detection, local store, cloud sync) and `dashboard.html`.
```
./setup_pi.sh   # one-time install
./run.sh        # start the edge app
```
