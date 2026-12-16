"""Fit checks for the station case. Run from cad/ after exporting from FreeCAD and building the assembly:

    PYTHONPATH=src python checks/check_station.py
"""

from pathlib import Path

from cadgen import read_scene, read_step
from cadgen.geometry import closest_points, overlap_volume

from station_assembly import BOLT_Z, PANEL_BOLT, PANEL_MOUNT, box, hinge_pose, square_tube

TILT_RANGE = (45, 75)  # below 45° the panel's back edge hits the post; winter optimum at ~50°N is about 65°
KEY_RUN = 15  # M2 head plus the short arm of a 1.5 mm hex key
SOLDER_PADS = (31.6, 51.6, 44.5, 74.5)  # panel frame x0, x1, y0, y1; WinX, WinW, WinL in base_plate (case.FCStd)

CAD = Path(__file__).resolve().parent.parent
case = read_step(CAD / "STEP/station_case.step")
lid = read_step(CAD / "STEP/station_lid.step")
mount = read_step(PANEL_MOUNT)
fixed = case.solids() + lid.solids() + [square_tube().solid()]

# The tongue must slide into the gap between the lugs with some play.
bx, by, bz = PANEL_BOLT
lugs = sorted((mount & box(bx - 4, bx + 2.9, by - 13, by + 13, bz - 2.9, bz + 2.9)).solids(), key=lambda s: s.center().Y)
assert len(lugs) == 2
gap = lugs[1].bounding_box().min.Y - lugs[0].bounding_box().max.Y
tongue_t = 2 * max(abs(v.X) for v in lid.vertices() if v.Z > BOLT_Z - 1)
print(f"clevis gap {gap:.2f} mm, tongue {tongue_t:.2f} mm, play {gap - tongue_t:.2f} mm")
assert 0.1 <= gap - tongue_t <= 0.5

head_face = lugs[0].bounding_box().min.Y
assert not sum(overlap_volume(m, box(bx - 2.5, bx + 2.5, head_face - KEY_RUN, head_face - 0.01, bz - 2.5, bz + 2.5).solid()) for m in mount.solids())
x0, x1, y0, y1 = SOLDER_PADS
assert not sum(overlap_volume(m, box(x0, x1, y0, y1, -20, 0).solid()) for m in mount.solids())
print(f"bolt head side clear for {KEY_RUN} mm; solder pad window empty")

# Panel rises back over the case without touching the case, lid, or post.
free = [t for t in range(0, 91, 5) if not sum(overlap_volume(m, f) for m in (hinge_pose(t) * mount).solids() for f in fixed)]
clearance = min(closest_points(m, f).distance for m in (hinge_pose(45) * mount).solids() for f in fixed)
print(f"panel tilts {free[0]}..{free[-1]}° without contact; min clearance at 45° {clearance:.2f} mm")
assert set(range(TILT_RANGE[0], TILT_RANGE[1] + 1, 5)) <= set(free)

# Electronics stand-ins sit inside the case without touching walls, ribs or lid.
scene = read_scene(CAD / "STEP/station_assembly.step")
(electronics,) = scene.resolve("#electronics")
for occ in scene.leaves():
    if not occ.ref.startswith(electronics.ref + "."):
        continue
    (part,) = scene.resolve(occ.ref)
    hits = sum(overlap_volume(s, f) for s in part.shape().solids() for f in fixed)
    print(f"{occ.label:10s} overlap {hits:.3f} mm³")
    assert hits == 0

print("all fit checks passed")
