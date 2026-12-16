"""Export the FreeCAD-authored parts to STEP so cadgen checks and the CAD Viewer
see the latest GUI edits. Run from cad/:

    flatpak run --command=FreeCADCmd org.freecad.FreeCAD tools/fc_export.py
"""

import os
import sys
import traceback

import FreeCAD as App
import Import

# FreeCAD file -> {STEP path under STEP/: body labels, empty for all bodies}
SOURCES = {
    "case.FCStd": {"imported/panel_mount.step": []},
    "station.FCStd": {"station_case.step": ["Case"], "station_lid.step": ["Lid"]},
}


def say(msg):
    # FreeCADCmd swallows print() and tracebacks from script files
    sys.__stderr__.write(msg + "\n")
    sys.__stderr__.flush()


try:
    cad = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for name, targets in SOURCES.items():
        doc = App.openDocument(os.path.join(cad, name))
        doc.recompute()
        broken = [o.Name for o in doc.Objects if {"Invalid", "Error"} & set(o.State)]
        if broken:
            raise RuntimeError(f"{name}: features failed to recompute: {broken}")
        for step_name, labels in targets.items():
            bodies = [o for o in doc.Objects if o.TypeId == "PartDesign::Body" and (not labels or o.Label in labels)]
            out = os.path.join(cad, "STEP", step_name)
            Import.export(bodies, out)
            say(f"exported {len(bodies)} bodies from {name} -> {os.path.relpath(out, cad)}")
        App.closeDocument(doc.Name)
except Exception:
    say(traceback.format_exc())
    os._exit(1)
