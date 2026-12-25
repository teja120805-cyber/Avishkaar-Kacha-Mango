# SolarFleet offline string monitoring demo

A low-cost box at the site reads the inverter, finds the weak string on its own, and keeps working when the internet is down. When the connection comes back, it sends everything it saved to SolarFleet.

```
 ESP32 WROOM              ESP32-S3              Raspberry Pi 4              Laptop
 "inverter", 6 strings -> gateway, reads it  -> compares strings,      -> SolarFleet shows
 button weakens one       over Modbus RTU       saves to SQLite,          the alert (and the
 (simulated)              (UART, 9600)   USB    uploads when online  Wi-Fi  late backlog)
```

**Hardware build (two panels):** two real 6 V panels are strings 1 and 2 on WROOM GPIO36 and GPIO39. Each has its own 4.7k load (460 ohm under a bright lamp), 100k from panel + to the pin, and two 100k in parallel from the pin to GND. Strings 3 to 6 are simulated and follow the brighter panel. LEDs S1 and S2 go on GPIO25 and GPIO26 through 220 ohm. GPIO34 and GPIO35 are tied to GND. The Pi has only the OLED. The sketch defaults are `USE_REAL_PANELS 1` and `NUM_PANELS 2`; set `NUM_PANELS 1` for a single panel and tie GPIO39 to GND. Pin-by-pin wiring and the flashing steps are in the build guide doc. Run `raspberry-pi/setup_pi.sh` once on the Pi, then `./run.sh --no-piezo`.

**Tell the judges the inverter is simulated.** The Pi has to find the fault itself: the WROOM never tells it which string was weakened.

## What's in here

| Folder | Runs on | What it does |
|---|---|---|
| `arduino/inverter_sim_strings` | ESP32 WROOM | Fake 6-string inverter. Modbus RTU slave 1 on GPIO16/17. Also prints JSON on USB (fallback mode). |
| `arduino/gateway_s3_bridge` | ESP32-S3 | Reads the inverter every 2 s over Modbus and sends one JSON line per reading to the Pi over Wi-Fi (UDP 5005) and USB at the same time; set `WIFI_SSID` / `WIFI_PASS` before flashing. |
| `raspberry-pi/` | Raspberry Pi 4 | Finds weak and open strings, stores everything, uploads with backlog, local dashboard on port 8080, optional OLED. |
| `laptop-solarfleet/` | Your laptop | `edge_ingest.py` (FastAPI router to add to SolarFleet), `EdgeStringsPanel.jsx` (React panel), `mock_server.py` + `edge_page.html` (a stand-in receiver if adding it to SolarFleet takes too long). |

Screenshots from the test run are in `docs/`.

Neither sketch needs any library. Both were compile-checked for ESP32 and ESP32-S3 (arduino-esp32 2.0.9). The Pi app and the receiver were tested together here with simulated data and a simulated serial port. **Nothing has run on your real boards yet.**

## 1. Flash the two ESP32 boards (15 min)

1. Arduino IDE, board **ESP32 Dev Module**, open `inverter_sim_strings.ino`, upload to the WROOM.
2. Open Serial Monitor at 115200. You should see one JSON line per second. Type `w3` and press Enter: string 3's current (the 3rd number in `"i"`) drops by about 40%. Type `n` to heal it.
3. Board **ESP32S3 Dev Module**, open `gateway_s3_bridge.ino`, upload to the S3.
4. Wire them (no MAX485 needed for a short bench link):

| WROOM | S3 |
|---|---|
| GPIO17 (TX2) | GPIO18 (RX) |
| GPIO16 (RX2) | GPIO17 (TX) |
| GND | GND |

5. Power the WROOM from any USB port. Open the S3's Serial Monitor: you should see a JSON line every 2 s with `"src":"s3"`. If you see `"err":"timeout"`, swap the two signal wires and check GND.
   - Nothing at all on the S3? Change Tools > **USB CDC On Boot** (Enabled if you use the port marked USB, Disabled for the port marked COM/UART) and upload again.

Optional: a push button from WROOM GPIO15 to GND does the same job as BOOT, and is easier for a judge to press.

**WROOM button**
- **Short press:** weaken the next string (S1, S2 ... S6, then all healthy again).
- **Hold 1 s:** a cloud passes for 20 s. Every string drops together, and **no alarm should fire**. This is the moment that shows the AI isn't fooled by weather.
- **Hold 3 s:** open-circuit the string (0 A, like a blown fuse). This is a critical alert.

## 2. Set up the Pi (20 min)

Use 64-bit Raspberry Pi OS and a proper 5 V 3 A supply. Copy the `edge` folder to the Pi, then:

```bash
cd edge
python3 -c "import serial" || sudo apt install -y python3-serial
SOLARFLEET_URL=http://<laptop-ip>:8000/api/raspberry-pi/ingest ./run.sh
```

- Plug the **S3** into the Pi by USB. The app finds `/dev/ttyACM0` or `/dev/ttyUSB0` by itself (or pass `--port`).
- Open `http://<pi-ip>:8080` from the laptop: you see the six strings live.
- To find the laptop's IP: `ipconfig` (Windows) or `ip addr` (Linux/Mac). Put both on the same Wi-Fi or phone hotspot.
- No hardware yet? `./run.sh --sim` runs a built-in simulated inverter with buttons on the dashboard. This is also your last-resort backup.

**Optional OLED (SSD1306, I2C 0x3C)** on the Pi: SDA to pin 3, SCL to pin 5, VCC to 3.3 V, GND. Turn on I2C in `raspi-config`, then `pip install luma.oled` (add `--break-system-packages` on Bookworm). It shows the string status, ONLINE or OFFLINE, and how many readings are waiting. That's useful while the network is cut, because the laptop can't reach the Pi's dashboard then.

## 3. SolarFleet on the laptop

**Quick path (stand-in receiver):**
```bash
cd solarfleet
pip install fastapi uvicorn
python3 mock_server.py           # open http://localhost:8000/edge
```

**Proper path (add it to your SolarFleet backend):**
1. Copy `edge_ingest.py` next to your FastAPI `main.py` and add:
   ```python
   from edge_ingest import router as edge_router
   app.include_router(edge_router)
   ```
2. Copy `EdgeStringsPanel.jsx` into your React `src/components/` and render `<EdgeStringsPanel />` on the dashboard. If the API is on another port than the frontend, use `<EdgeStringsPanel apiBase="http://localhost:8000" />`. You may also need to allow that origin in your CORS settings.
3. The API key is `demo-key` on both sides by default. Change it with `EDGE_API_KEY` on SolarFleet and `SOLARFLEET_KEY` on the Pi.

It stores data in its own small SQLite file, so it doesn't touch your PostgreSQL tables. If the Pi resends something after an outage, it is not duplicated.

**Windows firewall:** allow Python on private networks the first time, or the Pi can't reach port 8000.

## 4. Demo script (about 90 seconds)

1. "This box at the site reads the inverter over Modbus, the same way it would read a real Growatt or Sungrow." Show six green strings on SolarFleet.
2. **Hold the button 1 s (cloud).** All strings drop together. "Normal monitoring would panic here. We compare each string with its neighbours, so weather doesn't trigger a false alarm."
3. **Short press (weaken S1).** About 6 seconds later the Pi flags *String 1 at about 58%* and estimates the kW being lost. SolarFleet shows the alert.
4. **Cut the internet.** Either turn off the Wi-Fi or hotspot, or press *Cut internet to SolarFleet* on the Pi dashboard (tell the judges that this button simulates the outage). SolarFleet shows the site as silent.
5. **Press again (S2) or hold 3 s (open circuit).** The Pi still detects it. The OLED or Pi dashboard shows OFFLINE with a growing *waiting to send* count.
6. **Restore the internet.** Within a few seconds SolarFleet receives the backlog, and the alert shows *detected while the site was offline*, with both the time it was found and the time it arrived.

Line for judges: *"The analysis runs at the site, so faults are caught even when the internet is down, and no data is lost."*

## How detection works (for questions)

- For each reading, the Pi takes the **median current** of all strings on the inverter and divides each string's current by it.
- Below **85%** for 3 readings in a row, the string is **weak** (warning). Below **10%**, it is **open** (critical). Above **93%** for 3 readings, the alert clears.
- Each string's normal share is **learned slowly** while it's healthy, so a string that's always 2% lower doesn't alarm.
- No judging below 0.5 A median (dawn, dusk, night).
- No data for 10 s raises **inverter not answering**.
- Lost power estimate = (expected current − actual current) × string voltage.
- It's light work for a Pi 4: a few hundred strings every few seconds is fine. Thresholds are at the top of `raspberry-pi/edge.py`.

## Fallback if the S3 won't cooperate

Plug the **WROOM straight into the Pi by USB**. It prints the same JSON lines, so `./run.sh` works unchanged and the dashboard shows `Source wroom`. You lose the Modbus hop, and everything else stays the same.

## Troubleshooting

| Symptom | Fix |
|---|---|
| S3 prints `err: timeout` | TX/RX swapped, missing GND, or the WROOM isn't powered |
| Pi dashboard says "no USB board found" | Try another cable (some are charge-only). Check `ls /dev/ttyACM* /dev/ttyUSB*` |
| `Permission denied` on the serial port | `sudo usermod -aG dialout $USER`, then log out and back in |
| Pi says "offline (cannot reach SolarFleet)" while online | Wrong laptop IP in `SOLARFLEET_URL`, firewall, or the server isn't running on `0.0.0.0` |
| Uplink shows `error HTTP 401` | API keys don't match |
