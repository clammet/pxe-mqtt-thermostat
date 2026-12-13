# Raspberry Pi 2 thermostat enclosure

The closed enclosure measures **97 × 76.4 × 67.4 mm**. The Pi sits in the base, with the three breakout boards on the removable tray above it. The rear gap and the window in the tray leave room for GPIO jumpers. The enclosure has diagonal ventilation on all four walls, the floor and the lid.

Open [Pi 2 Thermostat Enclosure.FCStd](Pi%202%20Thermostat%20Enclosure.FCStd) in FreeCAD. The **Dimensions (mm)** spreadsheet controls the case and tray heights, port openings, bolt clearance and nut-pocket depth. The gray rows describe dimensions fixed by the sketches. Hide **Lid**, then expand **Board references** and toggle the individual boards to inspect the layout. The jumper bus reference is estimated from the photo.

## Printing and hardware

The STLs are in print orientation. Print the tray in PETG or another material suited to repeated flexing. Keep slicer supports out of the spring relief slots and nut channels. The wide port openings may need localized support, depending on how well your printer bridges.

| Part | Print orientation | Fasteners |
| --- | --- | --- |
| [Base](print/base.stl) | Floor down | Four M2.5 × 10 mm bolts and nuts for the Pi |
| [Tray](print/tray.stl) | Deck down | Four M2.5 × 8 mm bolts and nuts for the tray |
| [Lid](print/lid.stl) | Exterior face down | Four M2.5 × 8 mm bolts and nuts for the lid |

The recesses and slide-in slots are sized for M2.5 hex nuts nominally **5 mm across flats × 2 mm thick**. The CAD pockets are 5.45 mm across flats and 2.45 mm deep. Bolt lengths are measured under the head. [M2.5 hex nut drawing](https://www.fastenal.com/content/product_specifications/M.FHN.4032.10.YZ.01.pdf)

## Assembly

1. Before fitting the boards, insert the Pi nuts from underneath and slide the tray and lid nuts into their ledges from inside the case. Lower the Pi onto its standoffs and pass the bolts down through the board.
2. Assemble the breakout boards on the tray outside the case. Set the **DFRobot DRI0058** over the four locating pins with its three motor outputs toward the rear wire holes. The snap clip engages the edge marked SimpleFOC, near the M1/M2/M3 end.
3. Tuck the **ESP32-C3 SuperMini** USB-C end under the single front tab. Press the antenna end down until the rear-side clip catches. The reinforced rear stop takes the force of plugging in USB-C. The open **17 × 14 mm** bay on the micro-USB power side gives the **3V3, GND, and 5V jumper buses** room beside the pin row. Check the fit of your soldered bus and its jumper plugs before bolting down the tray.
4. The **Pololu 2595** goes in the small fenced pocket between the motor driver and the ESP32. Remove its pin headers before seating it. Route the soldered leads out along the two open pin-row sides. The two fingers under the lid reach the bare short edges and keep the board inside its pocket once the lid is fitted.
5. Connect the jumpers and fasten the tray. The rear **Ø10 mm** opening is for the motor phase harness and the **Ø8 mm** opening is for power or auxiliary wiring. Use the adjacent tie slots for strain relief. Bolt on the lid. A short external USB-A to USB-C cable can link the Pi to the ESP32.

The board envelopes, nut insertion and snap engagement were checked in CAD. The printed spring force and your hardware tolerances still need a physical fit check. [Pi 2 mechanical drawing](https://raspiworld.com/images/other/drawings/Raspberry-Pi-1-2-3-Model-B.pdf) · [DFRobot DRI0058 drawing](https://dfimg.dfrobot.com/wiki/19354/DRI0058_simplefocmini-driver-board_dimension_V1.0.jpg) · [Pololu 2595 drawing](https://www.pololu.com/file/0J753/logic-level-shifter-4-channel-bidirectional-dimensions.pdf) · [ESP32-C3 SuperMini dimensions](https://www.espboards.dev/esp32/esp32-c3-super-mini/)
