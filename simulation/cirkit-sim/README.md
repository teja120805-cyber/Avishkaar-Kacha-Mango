# SolarFleet string monitor: Cirkit Designer simulation

This is the string-monitoring demo rebuilt so it runs inside **Cirkit Designer** (cirkitdesigner.com) in the browser, with no hardware.

## What Cirkit Designer can and can't simulate (checked 25 Dec 2026)

| Part of the real demo | In Cirkit Designer? | What this version does |
|---|---|---|
| ESP32 WROOM "inverter" | Yes, ESP32 (DevKitC V4) is supported | Same sketch logic, plus a slider for sunlight |
| ESP32-S3 gateway (Modbus over UART) | Yes, ESP32-S3 is supported, UART on Serial/Serial1/Serial2 | Same Modbus code |
| Two boards in one circuit | Yes, the docs show boards talking to each other (ESP-NOW, BLE, MQTT) | Boards joined by TX/RX/GND wires. The docs don't confirm wired UART between two boards, so there's a single-board fallback |
| Raspberry Pi 4 (detection, SQLite, upload) | **No.** Supported boards are ESP32, ESP32-S3, ESP32-C3, Uno, Nano, Mega, Pico | The S3 runs the Pi's detection rules itself (same thresholds as `edge/edge.py`) and shows them on LEDs, a buzzer and the Serial Monitor |
| Internet outage and backlog upload | No real network to the laptop | An INTERNET button toggles "offline". The S3 keeps detecting, counts the backlog, and reports it when "online" again |
| SolarFleet dashboard | No | Not in the simulation. Show it separately |

Left out: the Raspberry Pi itself, SQLite storage, the real HTTP upload and the SolarFleet web page. Everything about **finding the weak string** and **staying correct during a cloud** is in.

## Files

| Folder | Board in Cirkit | Use |
|---|---|---|
| `sim_inverter_panels/sim_inverter_panels.ino` | ESP32 (DevKitC V4) | **Jury version** board 1: one slider per solar string |
| `sim_all_in_one_panels/sim_all_in_one_panels.ino` | ESP32 (DevKitC V4) | Jury version on one board (fallback) |
| `sim_inverter/sim_inverter.ino` | ESP32 (DevKitC V4) | Board 1 of the two-board version |
| `sim_gateway/sim_gateway.ino` | ESP32-S3 | Board 2 of the two-board version |
| `sim_all_in_one/sim_all_in_one.ino` | ESP32 (DevKitC V4) | Fallback: everything on one board |

No libraries are needed.

---

## Jury version: with solar panels (recommended for showing the plan)

One canvas that shows the whole planned system from panel to cloud, with the monitoring part running live.

### What's live and what's only drawn

Cirkit Designer has a solar panel part (two pins, + and −), but its page gives no electrical values and says nothing about simulation, so treat it as a **drawing**. The same goes for the solar inverter, MAX485 and Raspberry Pi 4 parts: Cirkit only runs code on ESP32, ESP32-S3, ESP32-C3, Uno, Nano, Mega and Pico.

| On the canvas | Live or drawn | Role |
|---|---|---|
| 6 × Solar panel (label "String 1" to "String 6") | Drawn | The six strings on the roof |
| Solar inverter | Drawn | The real inverter the strings feed |
| MAX485 module | Drawn | The RS485 link we'll use to the real inverter |
| Raspberry Pi 4 | Drawn | The site computer: stores data, uploads to SolarFleet |
| 6 × Potentiometer, one beside each panel | **Live** | That string's health: top = clean, lower = dirty or shaded, bottom = cut |
| ESP32 "inverter simulator" | **Live** | Stands in for the inverter: turns the sliders into string currents and answers Modbus |
| ESP32-S3 gateway with LEDs, buzzer, buttons | **Live** | Reads the inverter, finds the bad string, works offline (does the Pi's job in the simulation) |

Say it plainly to the jury: *"The panels, inverter and Pi are drawn. The sliders stand in for real string conditions, and everything from the inverter's data onwards is our actual code running."*

### Canvas layout (left to right)

```
 [Panel S1] [slider 1] ─┐                                       
 [Panel S2] [slider 2] ─┤          ┌──────────────┐  TX/RX/GND  ┌──────────────┐  USB   ┌──────────┐
 [Panel S3] [slider 3] ─┼─ wipers ─│ ESP32        │─────────────│ ESP32-S3     │- - - - │ Raspberry│
 [Panel S4] [slider 4] ─┤          │ inverter sim │             │ gateway      │ drawn  │ Pi 4     │
 [Panel S5] [slider 5] ─┤          └──────────────┘             │ 6 string LEDs│        │ (drawn)  │
 [Panel S6] [slider 6] ─┘                                       │ OK / ONLINE  │        └──────────┘
     │ + / − (drawn)                                            │ buzzer, btn  │
     └──────────► [Solar inverter] ──A/B──► [MAX485] - - - - - -└──────────────┘
                     (drawn)                 (drawn)  "real build: RS485 here"
```

Add text labels: "Drawn: real-site parts", "Live: runs in the simulator", and "Pi's job runs on the S3 in this simulation".

### Drawn wiring (for the picture only)

| From | To |
|---|---|
| Each solar panel + and − | Solar inverter DC input (one input per string) |
| Solar inverter RS485 A / B | MAX485 A / B |
| MAX485 RO / DI | Leave unconnected, or draw dashed toward S3 GPIO18 / GPIO17 with the label "real build" |
| ESP32-S3 USB | Raspberry Pi 4 USB (label only; Cirkit may not let you wire USB, then use a text arrow) |

Don't connect a solar panel pin to any ESP32 pin: a real string is hundreds of volts.

### Live wiring: Board 1, ESP32 (inverter simulator)

| From | To |
|---|---|
| Slider k left pin / right pin (all six) | 3V3 / GND |
| Slider 1 to 6 middle pin (wiper) | ESP32 GPIO32, GPIO33, GPIO34, GPIO35, GPIO36 (VP), GPIO39 (VN) |
| ESP32 GPIO15 | Pushbutton "CLOUD", other leg to GND |
| ESP32 GPIO2 | 220 Ω, then red LED "FAULT INJECTED", cathode to GND |
| ESP32 GPIO17 (TX2) | ESP32-S3 GPIO18 |
| ESP32 GPIO16 (RX2) | ESP32-S3 GPIO17 |
| ESP32 GND | ESP32-S3 GND |

If a slider works backwards (top gives 0 %), swap its left and right pins.

### Live wiring: Board 2, ESP32-S3

Exactly the same as Version A below (6 string LEDs, green OK, blue ONLINE, INTERNET button, buzzer), with `sim_gateway.ino`.

### Code

ESP32: paste `sim_inverter_panels.ino`. ESP32-S3: paste `sim_gateway.ino`. Run, set CPU speed to Max if slow, and open the S3's Serial Monitor. If it only shows `poll failed: timeout`, use the one-board jury fallback: one ESP32 with `sim_all_in_one_panels.ino`, sliders on the same GPIO32 to 39, and LEDs, buttons and buzzer as in Version B (CLOUD button on GPIO15, INTERNET on GPIO14).

### Jury script (about 1 minute)

| You do | They see |
|---|---|
| Start, all sliders at the top | Green LED on, every string about 100 % |
| Drag **slider 3** to the middle | About 6 s later: 2 beeps, S3 LED on, `[ALERT warning] String 3 is producing 50% ...` "Dust or shade on one string, and we know which one." |
| Slider 3 back to the top | S3 clears, green LED back |
| Press **CLOUD** | All six strings drop together, **no alarm**. "Normal monitoring would panic. We compare strings with each other." |
| Press **INTERNET**, then drag **slider 5** to the bottom | Blue LED off. S5 LED blinks, 3 beeps, `[ALERT critical] String 5 carries no current ... (detected while OFFLINE, saved)` |
| Press **INTERNET** again | `UPLINK back ONLINE: sent backlog of ...` "No data lost while the site was offline." |

---

## Version A: two boards, button-driven (no panels)

### Parts to drag in

| Qty | Part (search name in Cirkit) |
|---|---|
| 1 | ESP32 (DevKitC V4) |
| 1 | ESP32-S3 |
| 2 | Pushbutton |
| 1 | Potentiometer |
| 7 | Red LED (1 fault LED + 6 string LEDs) |
| 1 | Green LED |
| 1 | Blue LED |
| 9 | Resistor 220 Ω |
| 1 | Buzzer (piezo) |
| 1 or 2 | Breadboard (optional, makes wiring tidier) |

### Wiring: Board 1, ESP32 (inverter)

| From | To |
|---|---|
| ESP32 GPIO17 (TX2) | ESP32-S3 GPIO18 |
| ESP32 GPIO16 (RX2) | ESP32-S3 GPIO17 |
| ESP32 GND | ESP32-S3 GND |
| ESP32 GPIO15 | Pushbutton "FAULT" leg 1. Leg 2 to GND |
| ESP32 GPIO2 | 220 Ω, then red LED anode (long leg). Cathode to GND |
| Potentiometer left pin / right pin | 3V3 / GND |
| Potentiometer middle pin (wiper) | ESP32 GPIO34 |

TX goes to RX and RX goes to TX. That crossing is the most common mistake.

### Wiring: Board 2, ESP32-S3 (gateway + detection)

| S3 pin | Through | To |
|---|---|---|
| GPIO4 | 220 Ω | Red LED "S1", cathode to GND |
| GPIO5 | 220 Ω | Red LED "S2", cathode to GND |
| GPIO6 | 220 Ω | Red LED "S3", cathode to GND |
| GPIO7 | 220 Ω | Red LED "S4", cathode to GND |
| GPIO15 | 220 Ω | Red LED "S5", cathode to GND |
| GPIO16 | 220 Ω | Red LED "S6", cathode to GND |
| GPIO8 | 220 Ω | Green LED "ALL OK", cathode to GND |
| GPIO10 | 220 Ω | Blue LED "ONLINE", cathode to GND |
| GPIO11 | | Pushbutton "INTERNET" leg 1. Leg 2 to GND |
| GPIO12 | | Buzzer +. Buzzer − to GND |

Buttons need no resistor: both sketches turn on the internal pull-up.

### Code

1. Click the ESP32, open its code tab and paste all of `sim_inverter.ino`.
2. Click the ESP32-S3 and paste all of `sim_gateway.ino`.
3. Press **Simulate / Run**. If the simulation feels slow, set the CPU speed to **Max** (Cirkit defaults to 8 MHz).
4. Open the **ESP32-S3's Serial Monitor**. Every 2 s you should see a line like:
   `sun  880 W/m2 | median 8.03 A | S1 100% ok   S2  99% ok ...`

If you only see `# poll failed: timeout`, the wires between the boards are swapped or GND is missing. If the wiring is right and it still times out after 10 s, the simulator isn't passing wired UART between boards: use Version B.

---

## Version B: one board, button-driven (fallback)

Same idea, one ESP32 (DevKitC V4), no board-to-board wires.

| ESP32 pin | Through | To |
|---|---|---|
| GPIO23 / 22 / 21 / 19 / 18 / 5 | 220 Ω each | Red LEDs S1 to S6, cathodes to GND |
| GPIO4 | 220 Ω | Green LED "ALL OK" |
| GPIO26 | 220 Ω | Blue LED "ONLINE" |
| GPIO15 | | Pushbutton "FAULT", other leg to GND |
| GPIO14 | | Pushbutton "INTERNET", other leg to GND |
| GPIO27 | | Buzzer +, buzzer − to GND |
| GPIO34 | | Potentiometer wiper (ends on 3V3 and GND) |

Paste `sim_all_in_one.ino` into the ESP32 and run. Parts: 1 ESP32, 2 buttons, 1 potentiometer, 6 red + 1 green + 1 blue LED, 8 × 220 Ω, 1 buzzer.

---

## What to try (Versions A and B)

| You do | You should see |
|---|---|
| Nothing (start) | Green LED on, blue LED on, all strings about 100 % |
| **Short press FAULT** | String 1 drops to about 58 %. After about 6 s: buzzer beeps twice, S1 LED lights, `[ALERT warning] String 1 is producing 58% ...` |
| Short press again | S1 clears, S2 becomes weak. Keep pressing to walk through S1 to S6, then all healthy |
| **Hold FAULT 1 s** (cloud) | Sun drops to about 45 % for 20 s. Every string drops together, ratios stay near 100 %, **no alarm** |
| **Drag the potentiometer down** | Same as a cloud. Very low = `too dark to judge` (median under 0.5 A) |
| **Hold FAULT 3 s** | The current string goes to 0 A. Its LED blinks, buzzer beeps 3 times, `[ALERT critical] ... carries no current` |
| **Press INTERNET** | Blue LED off, `UPLINK OFFLINE`. Inject a fault: it's still detected and tagged `(detected while OFFLINE, saved)`. The waiting count grows |
| **Press INTERNET again** | Blue LED on, `UPLINK back ONLINE: sent backlog of N readings and M alert updates` |
| (two-board only) Delete the TX wire while running | After 10 s the green LED blinks and `[ALERT critical] Inverter stopped answering` |

## How it was checked

All five sketches pass a C++ compile check against a stand-in Arduino header. Both single-board sketches were also run on my side with a simulated clock and button presses and slider moves: weak string, string walk, cloud with no false alarm, open string and the offline backlog all behaved as listed above. They have **not** been run inside Cirkit Designer itself or compiled with the real ESP32 Arduino core yet, so paste me any error the IDE shows.
