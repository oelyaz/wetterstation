# Models

The parts live in FreeCAD. Edit them there; the Python here only checks the fit.

| Source | Output | Purpose |
| --- | --- | --- |
| station.FCStd, bodies Case and Lid | STEP/station_case.step, STEP/station_lid.step | Case (board pocket, battery bay, vents, tube mount) and lid with the hinge tongue, driven by the Params sheet |
| case.FCStd, bodies panel_grip001, base_plate, and Body (lugs) | STEP/imported/panel_mount.step | Panel grip; the lugs are the stop |
| src/station_assembly.py | STEP/station_assembly.step | Fit check with the panel on its hinge, electronics stand-ins, and the post |

The assembly reads the stand-in positions and the hinge from station.FCStd's Params sheet.
After editing in FreeCAD, run from `cad/`:

    flatpak run --command=FreeCADCmd org.freecad.FreeCAD tools/fc_export.py
    python src/station_assembly.py
    PYTHONPATH=src python checks/check_station.py
    for p in station_case station_lid imported/panel_mount; do cadgen stl build STEP/$p.step STL/$(basename $p).stl --mesh-tolerance 4e-4; done

`python` means `uvx --no-config --managed-python --python 3.13 --from cadgen==0.7.24 python`.
