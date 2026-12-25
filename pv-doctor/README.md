# PV Doctor hackathon kit

## Recommended build: blind tester + solar string emulator (no panel needed)

Full reasoning, blunt review and build order: [PV Doctor: blunt review and no-panel build plan](https://claude.ai/artifact/VoG1Deg22y5SMWgezK88K6).

Two boards joined only by four analog wires (V, I, LOAD, GND):

- **`firmware/string_emulator/`** (ESP32-S3, fallback C3), inside the cardboard panel. It behaves electrically like two 6 V panels in series (Voc ~13 V, Isc ~0.2 A, a bypass diode each). Judges inject faults: hand over the HC-SR04 = shade, touch pad = dust, button 1 = loose connector, button 2 = shorted bypass diode, BOOT = clear. It answers the tester's load with the matching voltage (÷5 on the V wire) and current (×2.2 Ω on the I wire), exactly what the real front-end would give.
- **`firmware/pvdoctor_tester/`** (ESP32 WROOM), the handheld tester with OLED. It sweeps the load, reads V and I, plots the curve and sends it to the laptop. It never receives a fault name. `FRONTEND_EMULATOR 0` switches it to a real panel + 2N2222A front-end.
- **Laptop:** `cd pi && python3 server.py --serial auto` finds both boards by themselves. The first sweep becomes the healthy reference. Tick **Blind trial**: after each verdict the page reveals what the judge did (from the emulator's own USB log, read only after the verdict) and keeps score.

### Wiring

| Wire | From | Through | To |
|---|---|---|---|
| V | S3 GPIO4 (PWM) | 6.5 kΩ in series, capacitor (0.1-10 µF) from the far end to GND | WROOM GPIO34 |
| I | S3 GPIO5 (PWM) | 6.5 kΩ in series, capacitor from the far end to GND | WROOM GPIO35 |
| LOAD | WROOM GPIO25 (DAC) | 6.5 kΩ in series | S3 GPIO6 (ADC) |
| GND | WROOM GND | | S3 GND |

| Emulator part | S3 pin | | Tester part | WROOM pin |
|---|---|---|---|---|
| HC-SR04 VCC / TRIG | 5V / GPIO15 | | OLED SDA / SCL | GPIO21 / GPIO22 |
| HC-SR04 ECHO | GPIO16 via 6.5k / 13k divider | | OLED VCC | 3V3 |
| Touch SIG | GPIO17 | | Sweep button | GPIO32 to GND |
| Button 1 (connector) | GPIO18 to GND | | MPU6050 (optional) | GPIO21 / GPIO22 |
| Button 2 (bypass diode) | GPIO7 to GND | | | |

Set `CAP_UF` in the tester sketch to the capacitor you used (1 µF ≈ 3 s per sweep, 0.1 µF ≈ 0.4 s). On a C3 emulator, use the alternative pins in the comments at the top of `string_emulator.ino`. If the S3's native USB port is used, set Tools → USB CDC On Boot → Enabled.

### Bring-up checks

1. Blink on each board; I2C scan finds the OLED at 0x3C.
2. Emulator alone: Serial Monitor shows `{"type":"truth",...,"voc":13.2,...}`; a multimeter on the V filter output reads ~2.6 V. Hand / touch / buttons change `faults`.
3. Tester alone: OLED start screen; a sweep with nothing connected doesn't crash.
4. Together: the OLED plots a curve with a flat top and a knee, Voc ~13 V, Isc ~200 mA. Hand over the panel: a step appears.
5. Laptop: `python3 server.py --serial auto`, close any Serial Monitor first. Healthy first, then each fault.

What I tested: a Python replica of the emulator and the tester sweep (including the DAC steps, 10-bit PWM and ADC noise) fed into the laptop diagnosis got 60 of 60 random blind faults right, and the laptop server ran end to end with two fake boards (6 of 6 on the scoreboard). Neither sketch has been compiled or run on a real board yet: paste me any compile error.

---

## Older modes (still in the kit)

The sections below describe the earlier modes: the sensor-driven simulator (`firmware/pvdoctor_esp/`) and the manual load mode. The simulator mode tells the laptop which fault to draw, so don't present it as a diagnosis to technical judges.

**Tonight, with only the parts you already have**, you build a **cardboard model solar panel** packed with real sensors. Judges inject faults with their hands, and the system diagnoses them live:

| Judge does this on the model panel | Real sensor | PV Doctor says |
|---|---|---|
| Holds a hand over the panel | HC-SR04 ultrasonic | **Partial shading**, remove the shade (closer hand = heavier shade) |
| Taps the "dust" pad | Touch sensor | **Soiling**: clean the panel. Press "Clean & re-test": the wiper sweeps, it re-tests, recovers power and closes the SolarFleet alert |
| Presses the button on the connector | Push button 1 | **High series resistance**: check MC4 connectors |
| Presses the button in the junction box | Push button 2 | **Shorted bypass diode**: replace it |
| Tilts the panel | MPU6050 | **Wrong tilt angle**: the curve alone looks like dust; the tilt sensor explains it (sensor fusion) |
| (always) | DHT11 | hot day = lower voltage, corrected for |

The Raspberry Pi 4 turns these inputs into a **physics-simulated I-V curve** (single-diode model per cell, bypass diodes, reverse breakdown), diagnoses it with a classifier trained on thousands of simulated curves plus physics rules, shows the ₹ loss, pushes the verdict to the **OLED**, lights the **green/red LED**, beeps the **piezo**, and reports to the SolarFleet alert. A webcam can show the panel on screen.

**Be upfront with judges:** the faults and sensors are real, the solar curve is simulated (the page shows a yellow SIMULATED DATA bar). Say: "Same pipeline takes real curves. Here's the transistor sweep circuit we'll fit when we have a panel" (section 5).

```
  cardboard model panel                                    Raspberry Pi 4
 ┌──────────────────────────────┐                      ┌───────────────────────────┐
 │ HC-SR04 (shade)  touch (dust)│                      │ physics model -> I-V curve│
 │ MPU6050 on the back (tilt)   │── ESP32 WROOM ─USB──►│ classifier + physics rules│
 │ button 1 (connector)         │   OLED, LEDs, piezo  │ web dashboard (:8000)     │
 │ button 2 (junction box)      │   DHT11, stepper     │ SolarFleet alert report   │
 │ stepper + sponge wiper       │◄── verdict, CLEAN ───│ webcam view               │
 └──────────────────────────────┘                      └───────────────────────────┘
```

| Path | What |
|---|---|
| `firmware/pvdoctor_esp/pvdoctor_esp.ino` | ESP32 WROOM firmware |
| `pi/server.py` | Pi web server, ESP link, sensor-driven simulator, SolarFleet report, webcam |
| `pi/pvsim.py` | Panel physics model |
| `pi/diagnose.py` | Features, random forest, physics rules, ₹ loss |
| `pi/static/` | Dashboard (works offline) |

---

## 1. Build the model panel (30-45 min)

- Cardboard rectangle about 30 × 20 cm. Draw or print a 4 × 9 grid of "cells" on the front and split it into 2 halves ("two bypass-diode groups").
- **HC-SR04** in the middle of the front, facing up (a hand above the panel = shade).
- **Touch sensor** in one corner, labelled "dust".
- **MPU6050** taped flat to the back.
- Small box on the back = "junction box" with **button 2** in it. **Button 1** on the cable coming out = "connector".
- **Stepper** at one edge with a cardboard arm and a strip of sponge/cloth that sweeps across the front = the wiper.
- **OLED, LEDs, piezo** on a small stand beside it, like an inverter display. Breadboard + ESP32 behind.
- Prop the panel at about 18° (Tekkali's latitude) so "healthy" shows straight away.

## 2. Wiring: ESP32 WROOM (pin by pin)

Use the **ESP32 WROOM** board (not S3/C3: the pins and DAC below are for WROOM).

| Part | Part pin | ESP32 pin | Notes |
|---|---|---|---|
| **OLED** (SSD1306 0.96") | VCC / GND | 3V3 / GND | 1.3" OLED? set `OLED_SH1106 1` |
| | SDA / SCL | GPIO 21 / GPIO 22 | shares the bus with MPU6050 |
| **MPU6050** | VCC / GND | 3V3 / GND | |
| | SDA / SCL | GPIO 21 / GPIO 22 | |
| **HC-SR04** | VCC / GND | **5V (VIN)** / GND | needs 5 V |
| | TRIG | GPIO 5 | |
| | ECHO | GPIO 18 via divider | ECHO → **6.5 kΩ** → GPIO18 → **two 6.5 kΩ in series** → GND (keeps it at 3.3 V) |
| **Touch sensor** (TTP223) | VCC / GND | 3V3 / GND | |
| | SIG / OUT | GPIO 36 (labelled **VP**) | |
| **Push button 1** "connector" | one leg | GPIO 32 | other leg to GND (internal pull-up, no resistor) |
| **Push button 2** "bypass diode" | one leg | GPIO 19 | other leg to GND |
| **BOOT button** (on the board) | | GPIO 0 | press = clear all faults |
| **DHT11** module | VCC / GND | 3V3 / GND | |
| | DATA | GPIO 4 | bare 4-pin DHT11: add 6.5 kΩ from DATA to 3V3 |
| **Green LED** | long leg (+) | GPIO 23 via resistor | short leg to GND. 220 Ω-1 kΩ ideal; 6.5 kΩ works but is dim |
| **Red LED** | long leg (+) | GPIO 26 via resistor | short leg to GND |
| **Piezo** | + (red) | GPIO 2 | − to GND. Beeps twice on a new fault |
| **Stepper** 28BYJ-48 + ULN2003 board | IN1 / IN2 / IN3 / IN4 | GPIO 13 / 14 / 27 / 33 | |
| | + / − | **5V (VIN)** / GND | fine from the Pi's USB for a few wiper passes |
| **Pi 4** | USB | ESP32 USB | powers the ESP and carries data |

Stepper notes: if your stepper is a 28BYJ-48 it almost always comes with the small ULN2003 driver board, so no extra part is needed. If it's a bigger 4-wire stepper (NEMA-type) without a driver, skip the wiper (`USE_STEPPER 0`) and use "Clean & re-test" as a button only. Don't drive a stepper straight from ESP pins.

Not used tonight (fine to leave out): BMP280, FSR, vibration, sound, IR, STM32, Nano, 555. If you want one more sensor story: the **vibration sensor** could log hail/wind knocks, but it's not needed to win.

## 3. Flash the ESP32

1. Arduino IDE → Boards Manager → **esp32 by Espressif, version 3.x**. Library Manager → **U8g2**.
2. Open `firmware/pvdoctor_esp/pvdoctor_esp.ino`. Board **ESP32 Dev Module**. Upload.
3. Serial Monitor 115200: you should see `{"type":"sensors","dust":0,"conn":0,"bypass":0,"dist_cm":..,"tilt_deg":..,"temp_c":..}` five times a second. Tap the touch pad: `dust` flips to 1 and the OLED says "Dust added". Type `CLEAN` + Enter: the wiper moves.
4. Anything missing? Set its `USE_...` switch to 0 at the top and upload again.
5. **Close the Serial Monitor** before starting the Pi server.

I couldn't compile-test the firmware here (no Arduino toolchain reachable from my side). If the IDE shows an error, paste it to me.

## 4. Run on the Pi 4

```bash
sudo apt update
sudo apt install -y python3-flask python3-numpy python3-sklearn python3-serial python3-opencv
sudo usermod -aG dialout $USER        # serial permission; log out and in once
cd pvdoctor-kit/pi
./run.sh esp
```

First start trains the model (1-3 min on a Pi 4), then it's instant. Open `http://<pi-ip>:8000` (`hostname -I` shows the IP) on the laptop for the big screen. Tick **Model panel live**. The webcam card appears by itself if a USB webcam is plugged in. The Pi keeps sweeping every 1.5 s in live mode even with no browser open, so the OLED alone works too.

Settings (env vars, or type them in the page): `SOLARFLEET_URL` (POST target for the alert update; empty = page shows the JSON it would send), `SOLARFLEET_ALERT`, `PVD_SITE`, `PVD_OPT_TILT` (default 18°).

### Demo script (2 min)

1. SolarFleet screenshot: "String 2 is 35% below fleet average. SolarFleet knows *that*, not *why*."
2. Model panel, live: green LED, "Healthy, ~19 W".
3. Judge holds a hand over the panel: curve grows a step, two power peaks, red LED + beep, **Partial shading**. Hand away: healthy.
4. Judge taps "dust": **Soiling, -35%, ₹ per year**. Press **Clean & re-test**: the wiper sweeps, it re-tests: "After cleaning: Soiling → Healthy, +53% power", and the SolarFleet alert is marked **resolved** automatically. That's the closed loop.
5. Judge tilts the panel steeply: the curve looks just like dust, but PV Doctor says **Wrong tilt angle** because the MPU6050 explains the loss. "Curve plus sensors beats curve alone."
6. Button on the connector: **Series resistance, check connectors**. Button in the junction box: voltage halves, **Shorted bypass diode**.
7. Close: "The solar curve here comes from our physics model. Real measurement is this transistor sweep, ₹~600 of parts" (show section 5).

Numbers to quote honestly: the classifier is ~97-98% accurate on held-out **simulated** curves (5 classes). It's not a field accuracy figure.

---

## 5. Real panel version (if you can buy parts)

### Shopping list

| Must have | Why |
|---|---|
| 2 × 6 V mini solar panels, **about 0.6-1 W each (100-170 mA)** | Bigger panels overheat the 2N2222A |
| 4 × 1N4007 | 2 bypass diodes (one across each panel) + spares |
| 4 × 2.2 Ω resistors (½ W or more) | Emitter / current-sense resistor (one per transistor) |
| 4 × 1 kΩ resistors | Transistor base resistors |
| Halogen or filament bulb + holder | Indoor "sun" (LED bulbs are too weak/the wrong spectrum for a stable curve) |

| Nice to have | Why |
|---|---|
| INA219 module | More accurate current/voltage than the ESP's ADC (set `USE_INA219 1`) |
| BH1750 or a small LDR | Irradiance reference, so dim light isn't called a fault |
| 5 V boost module | Run the ESP from the 3.7 V cell + TP4056 as a handheld tracer |
| Multimeter | Calibrate Voc / Isc once (`V_CAL`, `I_CAL`) |

### Can a 2N2222A be the electronic load? Yes, for small panels, with short sweeps

I checked the numbers for two 6 V panels in series (Voc ≈ 13 V):

- **Heat:** the transistor briefly takes the panel's full power near the max power point, about 1.1 W for two 0.6 W panels and 1.9 W for two 1 W panels. A TO-92 2N2222A is rated about 0.5 W continuous, so continuous loading would burn it. The firmware sweeps in about 0.2-0.4 s and then switches the transistor fully off. My rough estimate is a die temperature rise of about 35 K per sweep at 1.1 W (an estimate, not a datasheet figure), which is fine. Leave at least 2 s between sweeps.
  - 0.6 W panels: one transistor is OK.
  - 1 W panels: put **two transistors in parallel, each with its own 2.2 Ω emitter resistor** (that shares the current).
  - 2 W panels or bigger: don't. Test one panel at a time, or use hand-switched load resistors (the "manual" input in the page).
- **How close to short circuit:** fully on, the lowest panel voltage is Vce(sat) ≈ 0.25 V plus the current × 2.2 Ω, about **0.5 V, or roughly 4% of Voc** at 100 mA. That's close enough: the Pi extrapolates the last few percent to Isc. A 10 Ω emitter resistor would stop at 10-15% of Voc, which is too far.
- Voltage and current ratings (40 V, 600 mA) are not a problem at 13 V and ≤ 170 mA.

Circuit (ESP32 WROOM has a real DAC on GPIO25):

```
 panel+ (2 panels in series, 1N4007 across each, stripe to its +)
   │
   ├── 26 kΩ (4 × 6.5k) ── GPIO34 ── 6.5 kΩ ── GND        (voltage, up to ~16 V)
   │
   └── collector  2N2222A
                    base ── 1 kΩ ── GPIO25 (DAC)
                    emitter ── GPIO35 (current sense) 
                       │
                     2.2 Ω
                       │
 panel− ──────────── GND (ESP GND)
```

Set `USE_SWEEP 1` (the model-panel inputs can stay on; no pin clashes), measure your 2.2 Ω and put the value in `R_E`. In the page choose **Real panel: ESP sends full curve**, then **Sweep & diagnose**. The first curve is the healthy reference. Real faults: paper over a few cells (shading), talc/flour (soiling), a 4.7 Ω resistor in the panel lead (series R), a wire across one panel (bypass diode short). The BOOT button also triggers a sweep, and the OLED shows Voc / Isc / Pmax without the Pi.

### Bench stand-in (no panel, but resistors + 1N4007 + two 9 V batteries)

Each "mini panel" = 9 V battery → 180 Ω → output, with three 1N4007 in series across the output (forward) and one 1N4007 reversed across it as the bypass diode. Two in series, **each with its own battery** (otherwise no shading knee). Shading = one 180 Ω → 470 Ω; soiling = both → 270 Ω; series R = add 22 Ω; diode short = jumper across one. In my circuit model the diagnosis got 17 of 18 of these right.

---

## 6. Troubleshooting

| Problem | Fix |
|---|---|
| "ESP: not connected" | Close Arduino Serial Monitor; `ls /dev/ttyUSB*`; run `./run.sh esp`; check `dialout` group |
| `dist_cm` always 400 | ECHO divider wrong, or HC-SR04 not on 5 V |
| `tilt_deg` missing | MPU6050 SDA/SCL swapped or not on 3V3 |
| `temp_c` missing | DHT11 data pin / pull-up; reads only every 2.5 s |
| OLED blank | try `OLED_SH1106 1`; check address 0x3C |
| Touch flips twice per tap | some TTP223 boards are in toggle mode; the firmware toggles itself, so set the board's jumper to momentary or tap once firmly |
| Stepper buzzes but doesn't turn | IN pins out of order (swap IN2/IN3) or weak 5 V |
| Webcam card missing | `python3-opencv` not installed or camera not at index 0 |
| Model training error | delete `pi/model.pkl` and restart; without scikit-learn it runs on physics rules |
