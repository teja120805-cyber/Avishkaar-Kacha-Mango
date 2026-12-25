# SolarFleet Modbus Gateway: 3D-printable enclosure (rev B, with module bay)

Rev B adds a 60 mm side bay on the right for the plug-in W5500 Ethernet and 4G modem boards, which connect to the main board by short jumper cables (they don't stack on J6/J7/J9/J10). The OLED now screws to the lid underside. The first version, without the bay, is in `rev-A-no-bay/`.

Made in Blender 5.3 around the real KiCad board (`../gateway-pcb/solarfleet_gateway.glb`).

## Files
- `solarfleet_gateway_enclosure.blend`: base, lid and the full board model, in mm. Collections: Enclosure, PCB_preview.
- `gateway_base.stl`, `gateway_lid.stl`: ready to slice. The lid is already flipped roof-down for printing. Both are closed solids.
- `renders/`: hero, back, exploded, open-with-board and top views.
- `source/build_enclosure.py` + `source/layout.json`: the parametric model. Move a connector by editing `layout.json` and re-running:
  `pip install bpy` (Python 3.13), then `python build_enclosure.py layout.json out_dir ../gateway-pcb/solarfleet_gateway.glb`
  `python render_views.py out_dir/solarfleet_gateway_enclosure.blend out_dir 24`

## Size
- Outside 197 x 102 x 31.6 mm (221 mm across the wall-mount ears). Walls, floor and roof are 2.5 mm.
- Base is 23.6 mm tall; the lid is 8 mm plus a 3 mm locating lip that drops inside the base.
- Board sits on four 5 mm standoffs (THT leads need 1.9 mm). Inside height above the board is 20 mm (relay is 15.6 mm).

## Features
- Base, board side: openings for all 7 screw terminals (wire entry), USB-C (11 x 6.4 mm for the plug overmould), microSD slot. Floor vents, 2 keyhole wall-mount ears, 2 M4 holes for a DIN-rail clip.
- Base, module bay (x 130 to 190 in board coordinates): corner cradles for a 55 x 28 mm W5500 board (top) and a 40 x 35 mm A7670/SIM7600 breakout (bottom), each raised 4 mm. Fix with a dot of hot glue or foam tape; the outlines are generic, so adjust `bay_modules` in `layout.json` for your exact boards.
- Right wall: RJ45 opening 17 x 15 mm (open to the top edge, so the module drops in), SMA antenna hole at y 35, 6 mm CT clamp cable hole lined up with the jack at y 53. Top wall: 8 mm grommet hole for the PV Doctor cable.
- Lid: OLED window with a 1 mm recess for a clear acrylic cover and 4 M2 bosses (23 mm pitch) to screw the 0.96 inch OLED under it, light pipes over the PWR, WIFI, 485 and ERR LEDs, paper-clip pinholes with guide tubes for RESET and BOOT, screwdriver slots above every terminal row, roof vents over the Ethernet module, engraved labels.
- To change the SIM, take the lid off.
- Fit check in Blender against the board model: nothing pokes into the case. The only contacts are the board, modules and OLED resting on their supports.

## Assembly
6 x M3 x 12 mm screws from underneath: 4 through the base standoffs and the PCB, 2 through the bay pillars, all into M3 heat-set inserts (4 mm hole) in the lid posts. 4 x M2 x 5 self-tapping screws hold the OLED.
Use a **nylon screw in the board's bottom-right hole** (it sits in the isolated RS485 area). The case is plastic all round, so the ESP32 antenna at the top edge is clear.

## Printing
PETG or ASA for a panel near inverters (PLA is fine for the demo). 0.2 mm layers, 3 walls, 20 % infill. Base prints open side up, lid roof down; no supports needed except optional ones under the USB-C opening.
Print the engraved text in a second colour with a filament change at the last 0.6 mm of the lid if you want the orange labels from the renders.

## Still open
Module outlines are generic, so check the RJ45 height and SMA position against the actual boards before printing.
