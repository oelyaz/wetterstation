# Models

| Script | Output | Purpose |
| --- | --- | --- |
| station_case.py | STEP/station_case.step, STL/station_case.stl | Case body: board pocket, battery bay, vents, tube mount |
| station_lid.py | STEP/station_lid.step, STL/station_lid.stl | Lid with the hinge tongue for the panel clevis |
| station_assembly.py | STEP/station_assembly.step | Fit check with the panel mount and electronics stand-ins |

Build from `cad/`: `python src/station_assembly.py` builds everything.
Check fits: `PYTHONPATH=src python checks/check_station.py`.
`python` means `uvx --no-config --managed-python --python 3.13 --from cadgen==0.7.24 python`.

The panel mount lives in FreeCAD: `panel_mount.FCStd`, driven by its `Params` spreadsheet.
After editing it, export and rebuild:

    flatpak run --command=FreeCADCmd org.freecad.FreeCAD tools/fc_export.py
    python src/station_assembly.py
    cadgen stl build STEP/imported/panel_mount.step STL/panel_mount.stl --mesh-tolerance 4e-4
