# Knob pulley and AEAT encoder shaft

The [FreeCAD model](Knob%20Pulley%20Mount.FCStd) contains the pulley, bolt-on shaft and optional locator pin. Set the pulley diameter in **Pulley and knob dimensions**. In **Shaft and fastener dimensions**, set the shaft length from the pulley’s outside mounting face to the tip. It starts at **30 mm** with a **6 mm shaft diameter** for the AEAT-6010-A06 kit’s magnet hub. [Broadcom mounting drawing](https://docs.broadcom.com/doc/AV02-0188EN#page=3)

The straight locator recess is **2.4 mm deep in the pulley** and **4.4 mm deep in the shaft**. The matching **Ø8 × 6.6 mm pin** leaves **0.2 mm** of total end clearance. The recess depths and roof radius are editable in **Shaft and fastener dimensions**.

| Part | Print file |
| --- | --- |
| Pulley, Ø180 mm | [STL](print/knob-pulley-mount-180mm.stl) · [STEP](print/Knob%20Pulley%20Mount-Knob%20pulley%20mount.step) |
| Pulley, Ø50 mm | [STL](print/knob-pulley-mount.stl) |
| AEAT encoder shaft | [STL](print/aeat-encoder-shaft.stl) |
| Optional locator pin | [STL](print/aeat-locator-pin.stl) |

The STLs are oriented for printing. Set the pulley’s closed face and the shaft’s flat flange on the build plate. Both recess roofs use 45° tapers with 0.6 mm rounded transitions. The remaining flat bridges are 5.3 mm across in the pulley and 3.4 mm across in the shaft. Print the locator pin on either flat end. The editable model opens at Ø200 mm. Re-export the affected part after changing its dimensions.

1. Seat two **M2.5 hex nuts** (5 mm across flats, 2 mm thick) in the pockets inside the knob socket. If using the locator, drop it into the recess on the pulley’s outer face. Seat the shaft flange flat against the pulley and secure it with two **M2.5 × 10 mm socket-head screws**. The cap is **5 mm thick**, and the nominal screw tips sit **0.25 mm below** the inside cap face. Check that the nuts and screw tips clear the knob before fitting the pulley.
2. Drop a third **M2.5 hex nut** into the slot at the open rim of the knob socket, with a corner pointing down. Thread an **M2.5 × 10 mm screw** through the radial hole and leave its tip outside the socket while sliding the pulley onto the knob. Snug the screw against the knob once the pulley is seated. The screw centre is **5.5 mm below the rim** and can be moved in **Shaft and fastener dimensions**.
3. Fit the AEAT kit’s magnet and hub onto the shaft. Check the printed shaft diameter, align the encoder, and set the hub position with the gap-setting plate as shown in the assembly guide. [AEAT-601x assembly guide](https://www.farnell.com/datasheets/2693318.pdf#page=2)
