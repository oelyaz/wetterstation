"""Fit checks for the station case. Run from cad/ after building the assembly:

    PYTHONPATH=src python checks/check_station.py
"""

from pathlib import Path

from cadgen import read_scene, read_step
from cadgen.geometry import closest_points, overlap_volume

from station_assembly import PANEL_BOLT, PANEL_MOUNT, hinge_pose, square_tube
from station_case import box
from station_lid import BOLT_Z

MIN_TILT_RANGE = 70  # winter optimum at ~50°N is about 65°
KEY_RUN = 15  # M2 head plus the short arm of a 1.5 mm hex key
SOLDER_PADS = (30, 50, 45.5, 73.5)  # panel frame x0, x1, y0, y1; WinX, WinW, WinL in panel_mount.FCStd

CAD = Path(__file__).resolve().parent.parent
case = read_step(CAD / "STEP/station_case.step")
lid = read_step(CAD / "STEP/station_lid.step")
mount = read_step(PANEL_MOUNT)
fixed = case.solids() + lid.solids() + [square_tube().solid()]

# Below the web only the two lugs exist, so the bolt can flex them onto the
# tongue. The tongue must slide into the gap between them with some play.
bx, by, bz = PANEL_BOLT
lugs = sorted((mount & box(bx - 4, bx + 4, by - 13, by + 13, bz - 2.9, bz + 2.9)).solids(), key=lambda s: s.center().Y)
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

# Panel swings forward from flat without touching the case, lid, or post.
safe = None
for tilt in range(0, 91, 5):
    posed = (hinge_pose(tilt) * mount).solids()
    if sum(overlap_volume(m, f) for m in posed for f in fixed):
        break
    safe = tilt
clearance = min(closest_points(m, f).distance for m in (hinge_pose(45) * mount).solids() for f in fixed)
print(f"panel swings 0..{safe}° without contact; min clearance at 45° {clearance:.2f} mm")
assert safe >= MIN_TILT_RANGE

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
