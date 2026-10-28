"""Fit-check assembly: case, lid, panel mount on its hinge, and stand-ins for
the electronics, battery and tube. Not for printing.
"""

from __future__ import annotations

from pathlib import Path

from cadgen import build123d as bd
from cadgen import read_step, srgb, step

from station_case import (
    BATT_D, BATT_L, BATT_Y, BOARD_L, BOARD_W, BOARD_X0, BOARD_Y, BOARD_Z0, FLOOR,
    OUT_D, OUT_H, PCB_T, SIDE_OVERHANG, TERMINAL_OVERHANG, VBLOCK_T, box, station_case,
)
from station_lid import BOLT_Y, BOLT_Z, station_lid

PANEL_MOUNT = Path(__file__).resolve().parent.parent / "STEP" / "imported" / "panel_mount.step"
PANEL_BOLT = (28.0, 59.5, -5.0)  # clevis bolt axis in panel_mount.step, along its Y; x is BoltX
TILT = 45.0  # panel angle from horizontal, facing forward
TUBE = 65.0  # square post


def hinge_pose(tilt):
    """Panel-mount frame to case frame: clevis axis on the lid bolt, far edge tilted down."""
    return bd.Pos(0, BOLT_Y, BOLT_Z) * bd.Rot(X=tilt) * bd.Rot(Z=90) * bd.Pos(*(-c for c in PANEL_BOLT))


def square_tube():
    y0 = OUT_D + VBLOCK_T
    return box(-TUBE / 2, TUBE / 2, y0, y0 + TUBE, -60, OUT_H + 120)


def _electronics():
    x1 = BOARD_X0 + BOARD_W
    parts = {
        "perfboard": box(BOARD_X0, x1, BOARD_Y, BOARD_Y + PCB_T, BOARD_Z0, BOARD_Z0 + BOARD_L),
        "tsl2591": box(-12.7, 12.7, BOARD_Y - 19.4, BOARD_Y - 1.6, BOARD_Z0 - 0.5, BOARD_Z0 + 1.1),
        "bme280": box(x1 + SIDE_OVERHANG - 1.6, x1 + SIDE_OVERHANG, BOARD_Y - 13, BOARD_Y - 2.5, BOARD_Z0 + 19, BOARD_Z0 + 31),
        "charger": box(x1 + SIDE_OVERHANG - 21, x1 + SIDE_OVERHANG, BOARD_Y - 6.6, BOARD_Y - 5, BOARD_Z0 + BOARD_L + 3.7 - 36, BOARD_Z0 + BOARD_L + 3.7),
        "terminals": box(BOARD_X0 - TERMINAL_OVERHANG, BOARD_X0 + 7.4, BOARD_Y - 10, BOARD_Y, BOARD_Z0 + 46, BOARD_Z0 + 68),
        "capacitor": bd.Pos(BOARD_X0 + 1.1 + 5.75, BOARD_Y, BOARD_Z0 + 37.5) * bd.Rot(X=90) * bd.Cylinder(5.75, 16, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)),
        "battery": bd.Pos(0, BATT_Y, FLOOR) * bd.Cylinder(BATT_D / 2, BATT_L, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)),
    }
    colors = {"perfboard": "#2E8B57", "battery": "#C0392B", "charger": "#1F4E9C", "bme280": "#6B3FA0"}
    for label, part in parts.items():
        part.label = label
        part.color = srgb(colors.get(label, "#222222"))
    return bd.Compound(children=list(parts.values()), label="electronics")


@step(out="../STEP/station_assembly.step")
def station_assembly():
    case = station_case()
    case.color = srgb("#E6E6E1")
    lid = station_lid()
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
