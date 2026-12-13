# AEAT-6010 X/Y mounting jig

Open [AEAT-6010 XY Mounting Jig.FCStd](AEAT-6010%20XY%20Mounting%20Jig.FCStd) in FreeCAD. The base screws to the board behind the encoder. The encoder's connector faces the board and the magnet shaft opening faces outward, on the side with the two exposed M2.5 bolts.

The dovetail slides move by hand and lock with **two M2.5 × 10 mm clamp bolts per axis**. Each axis has **±6 mm of travel**. A **32 × 24 mm** rectangular opening stays clear through the base and both slides across their working travel.

## Fit dimensions

- The faceplate uses **17 mm bolt centres**, **Ø2.9 mm M2.5 clearance holes** and a **Ø10 mm shaft opening**. Measure the centres on your modified bracket. The faceplate is **3.5 mm thick**, so allow about **6.5 mm of exposed thread** for the faceplate, washers and nuts. [AEAT-6010 mechanical drawing](https://docs.broadcom.com/doc/AV02-0188EN#page=3)
- The base is **86 × 72 mm** across its main plate and **80 mm** tall at the clamp tabs. Its four **Ø4 mm** holes fit **3.5 mm wood screws** on **72 × 56 mm centres**. Seat the screw heads within their recesses so the X slide can pass over them.
- The encoder bracket sits **40.3 mm** from the board. The shaft-facing surface of the jig is **43.8 mm** from the board before the nuts. Verify shaft reach and set the magnet gap from the encoder bracket face. [AEAT-601x assembly guide](https://www.farnell.com/datasheets/2693318.pdf#page=2)
- Use **Fit and travel (mm)** to edit the encoder interface or support arm length. To preview X or Y movement, enter a value such as `=-6 mm` or `=6 mm`. The supplied STLs use the dimensions above. After changing the geometry, re-export the affected bodies with the board-facing surfaces down.

## Parts and hardware

Print one of each of the following, except the support arm, which is printed twice. Keep the supplied orientation with the board-facing side down. The dovetails measure **3.75 mm** at the widest point of each rail and **4.1 mm** at the widest point of each groove. The two groove roof faces meet at a point and rise at **47° above the print bed**. Keep supports out of the grooves.

| Part | Quantity |
| --- | --- |
| [Board base](print/board-base.stl) | 1 |
| [X slide](print/x-slide.stl) | 1 |
| [Y carriage](print/y-carriage.stl) | 1 |
| [Support arm](print/support-arm.stl) | 2 |
| [AEAT faceplate](print/aeat-faceplate.stl) | 1 |

| Joint | Hardware |
| --- | --- |
| Base to board | Four wood screws with 3.5 mm thread diameter |
| X and Y clamps | Four M2.5 × 10 mm bolts, four M2.5 hex nuts, and four M2.5 washers (~Ø6 × 0.5 mm) |
| Support arms, both ends | Four M2.5 × 10 mm bolts and four M2.5 hex nuts |
| AEAT bracket to faceplate | Your two existing M2.5 bolts, with M2.5 nuts and washers |

The nut pockets fit M2.5 hex nuts **5 mm across flats × 2 mm thick**. The two bolt heads behind the Y carriage must fit within their **Ø6.5 × 2.7 mm** recesses. Clear any print material from the nut slots and dovetail channels before assembly.

## Assembly

1. Screw the base to the board and slide the X plate onto its dovetails. Insert the two X clamp nuts into the top and bottom edges of the base tabs, then start the two clamp bolts with washers. Leave the bolts loose enough for the slide to move.
2. Slide a nut into each side slot at both ends of each support arm. Seat the arms in the Y carriage pockets and insert one bolt into each arm from behind the carriage. Check that both heads sit recessed.
3. Bolt your AEAT bracket to the faceplate with the existing bolts and the nuts on the shaft side. Seat the faceplate on the arms and fasten it with the two short bolts.
4. Slide the assembled carriage onto the Y dovetails. Insert the two Y clamp nuts into the left and right edges of the X plate, then start both clamp bolts with washers.
5. With the clamps loose, move the encoder by hand to align it over the shaft. Snug both bolts on each axis and recheck the alignment. Set the magnet gap separately.
