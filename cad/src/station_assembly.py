"""Fit-check assembly: case and lid from station.FCStd, the panel grip from case.FCStd
on its hinge, and stand-ins for the electronics, battery and tube. Not for printing.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from cadgen import build123d as bd
from cadgen import read_step, srgb, step

CAD = Path(__file__).resolve().parent.parent
PANEL_MOUNT = CAD / "STEP" / "imported" / "panel_mount.step"
PANEL_BOLT = (-3.0, 59.5, 1.0)  # clevis bolt axis in panel_mount.step, along its Y; the lugs are the stop
TILT = 45.0  # panel angle from horizontal, facing forward
TUBE = 65.0  # square post


def fc_params(path):
    """Values of the aliased cells in a FreeCAD file's Params sheet, so the stand-ins follow GUI edits."""
    root = ET.fromstring(zipfile.ZipFile(path).read("Document.xml"))
    cells = {c.get("alias"): c.get("content").lstrip("=") for c in root.iter("Cell") if c.get("alias")}
    values = {}
    while len(values) < len(cells):
        before = len(values)
        for alias, expr in cells.items():
            try:
                values.setdefault(alias, float(eval(expr, {}, values)))
            except NameError:
                pass  # refers to a cell not evaluated yet
        if len(values) == before:
            raise ValueError(f"can't evaluate {sorted(set(cells) - set(values))} in {path}")
    return values


P = fc_params(CAD / "station.FCStd")
BOLT_Y, BOLT_Z = P["BoltY"], P["BoltZ"]


def box(x0, x1, y0, y1, z0, z1):
    (x0, x1), (y0, y1), (z0, z1) = sorted((x0, x1)), sorted((y0, y1)), sorted((z0, z1))
    return bd.Pos(x0, y0, z0) * bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3)


def hinge_pose(tilt):
    """Panel-mount frame to case frame: clevis axis on the lid bolt, panel rising back over the case."""
    return bd.Pos(0, BOLT_Y, BOLT_Z) * bd.Rot(X=tilt) * bd.Rot(Z=90) * bd.Pos(*(-c for c in PANEL_BOLT))


def square_tube():
    y0 = P["OutD"] + P["VblockT"]
    return box(-TUBE / 2, TUBE / 2, y0, y0 + TUBE, -60, P["OutH"] + 120)


def _electronics():
    x0, y, z0, length = P["BoardX0"], P["BoardY"], P["BoardZ0"], P["BoardL"]
    x1 = x0 + P["BoardW"]
    side = x1 + P["SideOverhang"]
    parts = {
        "perfboard": box(x0, x1, y, y + P["PcbT"], z0, z0 + length),
        "tsl2591": box(-12.7, 12.7, y - 19.4, y - 1.6, z0 - 0.5, z0 + 1.1),
        "bme280": box(side - 1.6, side, y - 13, y - 2.5, z0 + 19, z0 + 31),
        "charger": box(side - 21, side, y - 6.6, y - 5, z0 + length + 3.7 - 36, z0 + length + 3.7),
        "terminals": box(x0 - P["TerminalOverhang"], x0 + 7.4, y - 10, y, z0 + 46, z0 + 68),
        "capacitor": bd.Pos(x0 + 1.1 + 5.75, y, z0 + 37.5) * bd.Rot(X=90) * bd.Cylinder(5.75, 16, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)),
        "battery": bd.Pos(0, P["BattY"], P["FloorT"]) * bd.Cylinder(P["BattD"] / 2, P["BattL"], align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)),
    }
    colors = {"perfboard": "#2E8B57", "battery": "#C0392B", "charger": "#1F4E9C", "bme280": "#6B3FA0"}
    for label, part in parts.items():
        part.label = label
        part.color = srgb(colors.get(label, "#222222"))
    return bd.Compound(children=list(parts.values()), label="electronics")


@step(out="../STEP/station_assembly.step")
def station_assembly():
    case = read_step(CAD / "STEP" / "station_case.step")
    case.label = "station_case"
    case.color = srgb("#E6E6E1")
    lid = read_step(CAD / "STEP" / "station_lid.step")
    lid.label = "station_lid"
    lid.color = srgb("#E6E6E1")

    pose = hinge_pose(TILT)
    mount = pose * read_step(PANEL_MOUNT)
    mount.label = "panel_mount"
    panel = pose * box(0, 85, 1.5, 117.5, 0, 3)
    panel.label = "solar_panel"
    panel.color = srgb("#1B2A4A")
    bolt = bd.Pos(-1, BOLT_Y, BOLT_Z) * bd.Rot(Y=90) * bd.Cylinder(1.0, 16)
    bolt.label = "m2_bolt"
    bolt.color = srgb("#555555")

    tube = square_tube()
    tube.label = "square_tube"
    tube.color = srgb("#8A8F94")

    return bd.Compound(children=[case, lid, mount, panel, bolt, _electronics(), tube], label="station_assembly")


if __name__ == "__main__":
    station_assembly()
