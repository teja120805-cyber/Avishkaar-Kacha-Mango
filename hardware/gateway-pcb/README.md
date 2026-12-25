# SolarFleet Modbus Gateway, rev A (KiCad 10)

An ESP32-S3 board that reads solar inverters over Modbus RTU and sends the data to SolarFleet over Wi-Fi. It also has Ethernet and 4G options, keeps logging to microSD while offline, and has local sensors and a relay.

Open `kicad/solarfleet_gateway.kicad_pro` in KiCad 10. Every part uses a stock KiCad library footprint with its 3D model, except the B0505S isolated converter. That one is custom, and its symbol, footprint and STEP are included in the project (`gateway.kicad_sym`, `gateway.pretty`, `3d/`).

## Status of checks (KiCad 10.0.9)
- **ERC:** 0 errors, 2 warnings. The warnings say the MAX485E and MAX3485 symbols differ from the library copy. That's harmless: use Tools, then Update Symbols from Library.
- **DRC (with schematic parity):** 0 errors, 0 unconnected items, 5 warnings:
  - 4 silkscreen lines on the CT jack J12 are clipped by the board edge, because the jack barrel overhangs the edge on purpose.
  - J12 doesn't match its library copy, because its board-notch lines were removed. Don't "update footprint from library" on J12, or it adds an edge notch back.
- Routing was done with Freerouting, followed by ground stitching vias. It works, but it isn't hand-tidied. Before ordering, look over the USB-C and ESP32 areas and widen any power tracks you care about.
- The firmware has **not been compiled** here. Expect small fixes on the first build.

## What's on the board
| # | Feature | Parts | Build |
|---|---|---|---|
| 1 | ESP32-S3-WROOM-1, Wi-Fi to SolarFleet, native USB | U4 | Basic |
| 2 | **Isolated** RS485 / Modbus RTU port 1: low-cost isolation with a B0505S + 2x 6N137 + PC817, MAX485, SM712 surge protection, jumpers for the 120 ohm terminator and bias | PS1, U5-U8, D8, JP1-3, J3 | Basic |
| 3 | 9-24 V DC in (fuse, reverse diode, TVS) and USB-C, AP63205 5 V buck, AMS1117 3.3 V | J1, J2, U1-U3 | Basic |
| 4 | LEDs for PWR, WIFI, MODBUS and FAULT; RESET and BOOT buttons | D4-D7, SW1-2 | Basic |
| 5 | microSD logging while offline | J8 | Basic |
| 6 | Battery-backed clock (PCF8563 + CR1220) | U11, BT1 | Basic |
| 7 | OLED header (I2C) | J6 | Basic |
| 8 | PV Doctor header (I2C, PWM gate, 2 ADC, 5V/3V3) | J7 | Basic |
| 9 | Port 2 (second RS485 group), **or RS232 for old inverters** (MAX3232), selected with JP7 | U9, U10, J4, J5 | Full |
| 10 | Ethernet: W5500 module on a cable from J9 | J9 | Full |
| 11 | 4G: A7670/SIM7600 board on a cable from J10, PWRKEY transistor, 470 uF bulk capacitor | J10, Q1, C25 | Full |
| 12 | Relay output, 5 V SRD relay (rated here for **30 VDC max**) | K1, J11 | Full |
| 13 | Irradiance input (0-10 V, or 4-20 mA with R40 fitted) and panel temperature (DS18B20) | J13, J14 | Full |
| + | CT clamp input (SCT-013), so even an inverter with no comms port can be monitored | J12 | Full |

Cost estimate (Indian retail, Dec 2026, see `BOM-with-costs.csv`): **about ₹1,150 for Basic** (board + parts + SD + coin cell) and **about ₹3,850 for Full** (adds port 2, relay, sensors, and the W5500, 4G, CT clamp and DS18B20 modules). The "Build" field on every symbol says which version it belongs to.

## Assumptions to confirm
- **SolarFleet ingest:** I didn't find an API spec. The firmware POSTs JSON over HTTPS to a configurable URL with an `X-API-Key` header, the same pattern the PV Doctor kit uses. Change `config.h` to match the real endpoint.
- **Register map:** `config.h` has an example SunSpec-style map. Each inverter brand has its own map, so copy in the addresses for the inverter you demo with.
- The Ethernet and 4G modules connect by **short cables, not stacked on the headers**, because they'd collide. The enclosure has a side bay for them (see ENCLOSURE-DIMENSIONS.md).
- **Isolation** is about 1 kV class (B0505S, 1.5 kVDC) with a 3 mm copper keepout along the barrier. That's fine for a hackathon. It isn't a certified design.

## Demo without a real inverter
Flash `firmware/inverter_sim` onto a spare ESP32 WROOM with a MAX485 module, and wire its A/B to J3 A/B. It serves the same registers with changing values. Press BOOT on the simulator to inject a fault: the gateway's FAULT LED lights, the relay clicks, and SolarFleet gets `"alarm": true`.

## Fabrication
`fabrication/` has the Gerbers, drill file and pick-and-place positions for a 2-layer, 1.6 mm board (JLCPCB / PCBPower settings: 0.2 mm min track/space, 0.3 mm min drill; the ESP32 thermal vias are 0.2 mm). Note that fab plus shipping takes more than a few days, so for the 24-26 Dec event show the design files, the 3D render and a breadboard build.

## Regenerating
`tools/` holds the scripts that generated this design from `tools/design.py`: the schematic, placement, Freerouting session import, ground stitching and BOM. Edit in KiCad from now on. The scripts are only there for reference.
