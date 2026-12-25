# SolarFleet + PV Doctor (Avishkaar S4)

**SolarFleet finds the weak string. PV Doctor finds out why.**

India's rooftop solar is growing fast, but panels silently lose output to shading, dust, cracked cells, failed bypass diodes and corroded connectors. Fleet monitoring can say *something* is wrong, not *why*. PV Doctor is a sub-₹5,000 ESP32 I-V curve tracer that diagnoses the fault on site, estimates the energy lost and says what to fix, then reports back to close the SolarFleet alert. Full statement: [docs/abstract](docs/abstract/).

## Repository layout

| Folder | What's in it |
|---|---|
| [`pv-doctor/`](pv-doctor/) | **PV Doctor kit.** `firmware/pvdoctor_tester` (ESP32 WROOM handheld I-V tracer with OLED), `firmware/string_emulator` (ESP32-S3 that behaves like a 2-panel string with injectable faults), `firmware/pvdoctor_esp`, `pi/` (diagnosis server + web dashboard), `docs/` (screenshots, explainer deck). See its [README](pv-doctor/README.md). |
| [`string-monitor/`](string-monitor/) | Offline string-monitoring demo. `arduino/` (WROOM inverter simulator, ESP32-S3 Modbus gateway), `raspberry-pi/` (edge app + dashboard), `laptop-solarfleet/` (SolarFleet ingest pieces). See its [README](string-monitor/README.md). |
| [`docs/`](docs/) | Abstract and problem statement, pitch / checkpoint / round-2 decks, explainer PDF, flowchart, mockups, competitor comparison, SolarFleet screenshots. |
| [`videos/`](videos/) | Demo and simulation videos (v1, v2), video script, and the Python sources that render them. |
| [`hardware/`](hardware/) | Gateway PCB (schematic, BOM with costs, renders, STEP/GLB, study-guide deck) and 3D-printable gateway enclosure (STL, Blender, renders). |
| [`simulation/`](simulation/) | Cirkit Designer simulation sketches. |

## Status

- **String monitor demo:** flashed and run on real ESP32 WROOM + ESP32-S3 + Raspberry Pi hardware.
- **PV Doctor:** the diagnosis pipeline was validated against a Python replica of the emulator and tester (60/60 blind faults correct) and the server ran end to end with simulated boards. The sketches have not yet been run on real boards.

## Quick start

PV Doctor (laptop or Pi):
```
cd pv-doctor/pi
pip install -r requirements.txt
python3 server.py --serial auto
```
Flash `pv-doctor/firmware/string_emulator` to the ESP32-S3 and `pv-doctor/firmware/pvdoctor_tester` to the WROOM first; wiring is in the PV Doctor README.

String monitor (Raspberry Pi):
```
cd string-monitor/raspberry-pi
./setup_pi.sh   # once
./run.sh
```
