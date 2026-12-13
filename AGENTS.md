## FreeCAD

- Launch with a separate `--user-cfg` and `FREECAD_USER_TEMP`. In `BaseApp/Preferences/Mod/Start`, set `ShowOnStartup` and `FirstStart2024` to `false`.
- Recompute and save, then call `App.closeDocument(doc.Name)` before quitting.
