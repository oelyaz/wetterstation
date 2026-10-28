"""Weather station case body: board pocket, battery bay, vents and tube mount.

Print upright (floor on the bed) in PETG or ASA. Frame: X across the front,
Y from the front face (y=0) back toward the tube, Z up from the bottom.
The board stands with the TSL2591 at the bottom looking down through the floor.
"""

from __future__ import annotations

from cadgen import build123d as bd
from cadgen import step, stl

# Estimated from the photos; measure the real board if anything binds.
BOARD_W = 30.0
BOARD_L = 70.0
PCB_T = 1.6
SIDE_OVERHANG = 5.0  # charger and BME280 stick out past the right edge
TERMINAL_OVERHANG = 1.1  # screw terminals stick out past the left edge
FRONT_ZONE = 21.5  # TSL2591 and capacitor stand ~20 mm off the board
SOLDER_ZONE = 6.0  # wires and the lying capacitor on the back
TSL_DROP = 3.0  # TSL connectors reach this far below the board end
TSL_CHIP_Y = 10.4  # sensor chip, forward of the board's front face
BATT_D = 21.0  # 20 mm cell plus tape
BATT_L = 66.0

WALL = 2.4
FLOOR = 2.4
DIVIDER = 1.6
IN_W = BOARD_W + SIDE_OVERHANG + TERMINAL_OVERHANG + 1.9
IN_D = FRONT_ZONE + PCB_T + SOLDER_ZONE + DIVIDER + BATT_D + 1.0
IN_H = 90.0  # leaves room above the charger for the solar JST plug
OUT_W = IN_W + 2 * WALL
OUT_D = IN_D + 2 * WALL
OUT_H = FLOOR + IN_H

BOARD_X0 = -(BOARD_W + SIDE_OVERHANG + TERMINAL_OVERHANG) / 2 + TERMINAL_OVERHANG
BOARD_Y = WALL + FRONT_ZONE
BOARD_Z0 = FLOOR + TSL_DROP
DIVIDER_Y = BOARD_Y + PCB_T + SOLDER_ZONE
BATT_Y = OUT_D - WALL - (BATT_D + 1.0) / 2

BOSS = 6.5
BOSS_H = 10.0
SCREW_PILOT_D = 2.6  # M3 self-tapping
BOSS_XY = tuple(
    (sx * (IN_W / 2 - BOSS / 2), y)
    for y in (WALL + BOSS / 2, OUT_D - WALL - BOSS / 2)
    for sx in (-1, 1)
)

LOUVER_H = 1.6
WINDOW_D = 12.0
WINDOW_DISK_D = 16.0  # clear disk glued into the recess from inside
VBLOCK_T = 11.5
V_MOUTH = 30.0
V_DEPTH = 7.0
BAND_SLOT_H = 14.0  # fits 9 and 12 mm hose clamp bands
BAND_SLOT_T = 2.6
BAND_Z = (18.0, OUT_H - 18.0)


def box(x0, x1, y0, y1, z0, z1):
    (x0, x1), (y0, y1), (z0, z1) = sorted((x0, x1)), sorted((y0, y1)), sorted((z0, z1))
    return bd.Pos(x0, y0, z0) * bd.Box(x1 - x0, y1 - y0, z1 - z0, align=(bd.Align.MIN,) * 3)


def _louvers(side, y0, y1, z_bottoms):
    # Slots climb 45° inward: no line of sight and rain can't run in.
    x_out = side * (OUT_W / 2 + 0.5)
    x_in = side * (IN_W / 2 - 0.5)
    rise = abs(x_out - x_in)
    cuts = []
    for z in z_bottoms:
        pts = [
            (x_out, y0, z - 0.5),
            (x_out, y0, z - 0.5 + LOUVER_H),
            (x_in, y0, z - 0.5 + rise + LOUVER_H),
            (x_in, y0, z - 0.5 + rise),
        ]
        face = bd.make_face(bd.Polyline(*pts, close=True))
        cuts.append(bd.extrude(face, amount=y1 - y0, dir=(0, 1, 0)))
    return cuts


def _boss(x, y):
    sx = 1 if x > 0 else -1
    sy = 1 if y > OUT_D / 2 else -1
    xs = sorted((x - sx * BOSS / 2, x + sx * (BOSS / 2 + WALL)))
    ys = sorted((y - sy * BOSS / 2, y + sy * (BOSS / 2 + WALL)))
    z0 = OUT_H - BOSS_H
    block = box(*xs, *ys, z0, OUT_H)
    # 45° underside so it prints without support
    face = bd.make_face(bd.Polyline((xs[0], ys[0], z0), (xs[1], ys[0], z0), (xs[1], ys[1], z0), (xs[0], ys[1], z0), close=True))
    taper = bd.extrude(face, amount=(BOSS + WALL) / 2 - 0.3, dir=(0, 0, -1), taper=45)
    return block + taper


def _vblock():
    y0, y1 = OUT_D, OUT_D + VBLOCK_T
    pts = [
        (-OUT_W / 2, y0), (OUT_W / 2, y0), (OUT_W / 2, y1), (V_MOUTH / 2, y1),
        (V_MOUTH / 2 - V_DEPTH, y1 - V_DEPTH), (-V_MOUTH / 2 + V_DEPTH, y1 - V_DEPTH),
        (-V_MOUTH / 2, y1), (-OUT_W / 2, y1),
    ]
    profile = bd.make_face(bd.Polyline(*pts, close=True))
    # round the back corners so the clamp band bends smoothly
    corners = [v for v in profile.vertices() if abs(abs(v.X) - OUT_W / 2) < 1e-6 and abs(v.Y - y1) < 1e-6]
    profile = bd.fillet(corners, radius=3.0)
    block = bd.extrude(profile, amount=OUT_H)
    for z in BAND_Z:
        block -= box(-OUT_W, OUT_W, y0 - 0.01, y0 + BAND_SLOT_T, z - BAND_SLOT_H / 2, z + BAND_SLOT_H / 2)
    return block


@step(out="../STEP/station_case.step")
@stl(out="../STL/station_case.stl", mesh_tolerance=4e-4)
def station_case():
    body = box(-OUT_W / 2, OUT_W / 2, 0, OUT_D, 0, OUT_H)
    body -= box(-IN_W / 2, IN_W / 2, WALL, OUT_D - WALL, FLOOR, OUT_H + 1)

    board_back = BOARD_Y + PCB_T
    body += [
        # back stops behind the board edges; the right one stays below the
        # transistor lying across that edge
        box(-IN_W / 2, BOARD_X0 + 1.2, board_back, board_back + 1.6, FLOOR, BOARD_Z0 + 45),
        box(BOARD_X0 + BOARD_W - 1.2, IN_W / 2, board_back, board_back + 1.6, FLOOR, BOARD_Z0 + 45),
        box(-IN_W / 2, IN_W / 2, DIVIDER_Y, DIVIDER_Y + DIVIDER, FLOOR, FLOOR + BATT_L + 4),
        box(-IN_W / 2, -BATT_D / 2 - 0.5, BATT_Y - 0.8, BATT_Y + 0.8, FLOOR, FLOOR + 50),
        box(BATT_D / 2 + 0.5, IN_W / 2, BATT_Y - 0.8, BATT_Y + 0.8, FLOOR, FLOOR + 50),
        *[_boss(x, y) for x, y in BOSS_XY],
        _vblock(),
    ]

    cuts = [
        bd.Pos(x, y, OUT_H - BOSS_H + 1) * bd.Cylinder(SCREW_PILOT_D / 2, BOSS_H, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN))
        for x, y in BOSS_XY
    ]
    # inlet beside the BME280, outlets high on both sides
    cuts += _louvers(1, WALL + 4.6, BOARD_Y - 1, [BOARD_Z0 + 17 + i * 3.6 for i in range(5)])
    top_vents = [OUT_H - 13 + i * 3.6 for i in range(3)]
    cuts += _louvers(1, 12, OUT_D - WALL - BOSS - 3, top_vents)
    cuts += _louvers(-1, 12, OUT_D - WALL - BOSS - 3, top_vents)
    # floor drains
    cuts += [box(sx * 2, sx * 10, board_back + 2, DIVIDER_Y - 0.8, -1, FLOOR + 1) for sx in (-1, 1)]
    cuts += [box(-7, 7, BATT_Y + dy - 1, BATT_Y + dy + 1, -1, FLOOR + 1) for dy in (-6, 0, 6)]
    cuts.append(bd.Pos(-IN_W / 2 + 3, WALL + 3, -1) * bd.Cylinder(1.5, FLOOR + 2, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)))
    # light window under the TSL2591
    window_y = BOARD_Y - TSL_CHIP_Y
    cuts.append(bd.Pos(0, window_y, -1) * bd.Cylinder(WINDOW_D / 2, FLOOR + 2, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)))
    cuts.append(bd.Pos(0, window_y, FLOOR - 1) * bd.Cylinder(WINDOW_DISK_D / 2, 2, align=(bd.Align.CENTER, bd.Align.CENTER, bd.Align.MIN)))
    # solar cable enters under the lid overhang
    cuts.append(box(7, 12, -1, WALL + 0.01, OUT_H - 5, OUT_H + 1))

    body -= cuts
    body.label = "station_case"
    return body


if __name__ == "__main__":
    station_case()
