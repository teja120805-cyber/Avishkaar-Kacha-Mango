# SolarFleet Modbus Gateway rev A: dimensions for the enclosure

Placement is final. Routing doesn't move any part.

## Board
- Outline: **130.0 x 95.0 mm**, corner radius 3 mm, FR-4 **1.6 mm**, 2 layers.
- Coordinates below: origin = board top-left corner (seen from the component side), **x to the right, y down**, mm.
- In `solarfleet_gateway.step` / `.glb` the board sits at x 100..230, y -145..-50 (KiCad page coordinates, y flipped). PCB bottom at z = 0, top surface at z = 1.6.
  Subtract (100, -50) to get the board-relative coordinates here.
- All parts are on the top side. Through-hole leads stick out up to **1.9 mm below** the board, so leave about 3 mm of standoff.
- Tallest part: relay K1, **15.6 mm** above the top surface. Leave at least 18 mm inside height above the board top.

## Mounting holes (M3, 3.2 mm, non-plated)
| Hole | x | y |
|---|---|---|
| H1 | 4.0 | 4.0 |
| H2 | 126.0 | 31.0 (moved down so it stays clear of the antenna) |
| H3 | 4.0 | 91.0 |
| H4 | 126.0 | 91.0 |

## Edge connectors (need wall cut-outs)
Heights are above the board top surface.

| Ref | What | Edge | Span along edge (mm) | Height | Cut-out note |
|---|---|---|---|---|---|
| J14 | Panel temp DS18B20, 3-pole 5.08 mm screw terminal | top (y=0) | x 9.0-25.3 | 13.8 | wire entry faces out of the top edge; screws face up |
| J13 | Irradiance input, 2-pole screw terminal | top | x 27.0-38.3 | 13.8 | same |
| J11 | Relay NO/COM/NC, 3-pole screw terminal | top | x 40.0-56.3 | 13.8 | same |
| J1 | 9-24 V DC power in, 2-pole | bottom (y=95) | x 8.0-19.3 | 13.8 | wire entry faces out of the bottom edge |
| J4 | RS485 port 2 A/B/GND | bottom | x 30.0-46.3 | 13.8 | same |
| J5 | RS232 TX/RX/GND | bottom | x 50.0-66.3 | 13.8 | same |
| J3 | **Isolated** RS485 port 1 A/B/GND_ISO | bottom | x 96.0-112.3 | 13.8 | same |
| J2 | USB-C (power and programming) | left (x=0) | centre y = 24.0, opening about 9 x 3.3 mm | 3.3 | receptacle is flush with the left edge; centre height about 1.6 mm |
| J8 | microSD card slot | left | y 32.6-48.4, card slot centre y about 40.5 | 1.7 | card inserts from the left edge |
| J12 | CT clamp 3.5 mm jack | right (x=130) | centre y = 42.0 | 5.5 (barrel centre about 2.7) | jack barrel sticks out about 1 mm past the right edge |

Screw-terminal wire openings: about 4 mm tall, centred about 4.5 mm above the board. A slot 6 mm tall from the board surface along each span works.

## Antenna
- ESP32-S3-WROOM-1 (U4) body: x 91.0-109.0, y 0.25-25.75, 3.1 mm tall. The antenna is the top 6 mm, at the top edge.
- Keep the enclosure wall in front of the antenna **plastic, with no metal and no screws**, and no copper inside x 76-124, y 0-7.

## Things the user touches or sees through the lid
| Ref | What | x | y | Height |
|---|---|---|---|---|
| SW1 | RESET button (6x6 SMD, 1.5 mm actuator) | 32.3 | 34.0 | 1.5 |
| SW2 | BOOT button | 41.5 | 34.0 | 1.5 |
| D4 | PWR LED (green, 0805) | 12.4 | 76.4 | 1.1 |
| D5 | WIFI LED (blue) | 52.2 | 32.0 | 1.1 |
| D6 | MODBUS LED (yellow) | 29.7 | 38.7 | 1.1 |
| D7 | FAULT LED (red) | 37.8 | 38.7 | 1.1 |
| J6 | OLED header (1x4 socket, GND VCC SCL SDA), runs left to right | x 95.5-106.8 | y 38.0-41.6 | 8.5 (plus the OLED module on top: 0.96" SSD1306, 27 x 27 mm PCB) |
| J7 | PV Doctor header 2x5 | x 87.5-93.7 | y 32.0-45.8 | 8.5 |
| J9 | Ethernet W5500 module socket 2x5 | x 79.5-85.7 | y 32.0-45.8 | 8.5, plus the module (about 55 x 28 mm, RJ45 about 14 mm tall) |
| J10 | 4G modem header 1x6 | x 95.5-111.8 | y 32.0-35.6 | 8.5, plus the modem board |

Light pipes: 3 mm pipes over the LEDs, or a small window over x 28-54, y 31-40.

## Other tall parts
| Ref | What | Footprint area x / y | Height |
|---|---|---|---|
| K1 | Relay SRD-05VDC | 36.0-56.2 / 14.0-30.0 | 15.6 |
| PS1 | B0505S isolated DC-DC | 72.1-84.5 / 74.1-80.9 | 10.7 |
| C25 | 470 uF bulk capacitor (4G build) | 79.5-88.1 / 47.0-55.6 | 8.0 |
| BT1 | CR1220 coin cell holder | 27.0-47.4 / 44.0-58.2 | 3.4 |
| U5 U6 U7 | Optocouplers DIP (isolation barrier at y = 62) | 80-115 / 56-68 | 3.7 |

## Isolation
The RS485 port 1 region (x > 78.3 and y > 62, bottom right) is a separate ground (ISO_GND). Don't run metal parts or screws across the line between the two regions. H4 sits in the isolated region, so use a plastic standoff there, or a nylon screw.
