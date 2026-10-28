"""Weather station lid with the hinge tongue for the solar panel clevis.

Print right side up (tongue pointing up). Same frame as station_case.
The tongue slots between the two lugs of panel_mount and takes an M2 bolt.
"""

from __future__ import annotations

from cadgen import build123d as bd
from cadgen import step, stl

from station_case import BOSS_XY, OUT_D, OUT_H, OUT_W, VBLOCK_T, box

LID_T = 3.0
OVERHANG = 3.0
TONGUE_T = 3.8  # panel_mount clevis gap is 4.0
TONGUE_R = 2.7  # bolt sits 3.0 under the panel plate, so this clears it by 0.3
BOLT_D = 2.4  # M2
BOLT_Y = 0.0  # above the case front face, so the panel swings down clear of it
BOLT_Z = OUT_H + LID_T + 8.0  # lugs sweep 4.25 around the bolt
SCREW_D = 3.4


@step(out="../STEP/station_lid.step")
@stl(out="../STL/station_lid.stl", mesh_tolerance=4e-4)
def station_lid():
    top = OUT_H + LID_T
    e = OUT_W / 2 + OVERHANG
    back = OUT_D + VBLOCK_T
    lid = box(-e, e, -OVERHANG, back, OUT_H, top)

    # drip groove under the overhang keeps water from creeping to the seam
    lid -= [
        box(-e + 1, e - 1, -OVERHANG + 1, -OVERHANG + 2.2, OUT_H - 1, OUT_H + 1),
        box(-e + 1, -e + 2.2, -OVERHANG + 1, back + 1, OUT_H - 1, OUT_H + 1),
        box(e - 2.2, e - 1, -OVERHANG + 1, back + 1, OUT_H - 1, OUT_H + 1),
    ]
    lid -= [
        bd.Pos(x, y, OUT_H - 1) * bd.Cylinder(SCREW_D / 2, LID_T + 2, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        for x, y in BOSS_XY
    ]

    fin_pts = [
        (-TONGUE_T / 2, BOLT_Y - TONGUE_R, top - 0.5),
        (-TONGUE_T / 2, BOLT_Y - TONGUE_R, BOLT_Z),
        (-TONGUE_T / 2, BOLT_Y + TONGUE_R, BOLT_Z),
        (-TONGUE_T / 2, BOLT_Y + TONGUE_R + 12, top - 0.5),
    ]
    fin = bd.extrude(bd.make_face(bd.Polyline(*fin_pts, close=True)), amount=TONGUE_T, dir=(1, 0, 0))
    fin += bd.Pos(0, BOLT_Y, BOLT_Z) * bd.Rot(Y=90) * bd.Cylinder(TONGUE_R, TONGUE_T)
    fin -= bd.Pos(0, BOLT_Y, BOLT_Z) * bd.Rot(Y=90) * bd.Cylinder(BOLT_D / 2, TONGUE_T + 2)

    lid += fin
    lid.label = "station_lid"
    return lid


if __name__ == "__main__":
    station_lid()
