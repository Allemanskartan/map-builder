"""Sanity check of the one-way direction rule on divided roads (#99, spike).

For Topografi 50 roads that the match gives one allowed direction, find a parallel road of
the same type within 60 m: with right-hand traffic the other carriageway must lie to the
left of the allowed travel direction. Prints the share that does.
"""

import sys

import numpy as np
import shapely

sys.argv += []
import importlib.util

spec = importlib.util.spec_from_file_location("m", __file__.replace("check_direction", "match"))
src = open(spec.origin).read().replace("\nmain()\n", "\n")
m = {}
exec(compile(src, spec.origin, "exec"), m)

t50, nvdb, area = sys.argv[1:4]
bbox = m["AREAS"][area]
roads, f = m["read"](t50, "vaglinje", bbox, ["objekttypnr"])
types = [int(t) for t in f["objekttypnr"]]
g, f = m["read"](nvdb, "NVDB_DK_O_77_ForbjudenFardriktning", bbox, ["DIRECTION"])
ow = m["Layer"](g, [(d, False) for d in f["DIRECTION"]])
parts = [(p, t) for r, t in zip(roads, types) if r is not None and t in m["CAR"] for p in shapely.get_parts(r)]
geoms = np.array([p for p, _ in parts], dtype=object)
tree = shapely.STRtree(geoms)
ok = bad = 0
for i, (p, t) in enumerate(parts):
    if p.length < 100:
        continue
    s = p.length / 2
    pt = shapely.line_interpolate_point(p, s)
    d = m["local_dir"](p, s)
    fwd = bwd = False
    for (direction, _), c in ow.at(pt, d):
        along = (direction == "Med") == (c > 0)
        fwd |= along
        bwd |= not along
    if fwd == bwd:
        continue
    allowed = d if not fwd else -d
    for j in tree.query(pt, predicate="dwithin", distance=60):
        if j == i or parts[j][1] != t:
            continue
        q = shapely.get_coordinates(shapely.shortest_line(pt, geoms[j]))[1]
        o = q - np.array([pt.x, pt.y])
        dist = np.hypot(*o)
        if dist < 5 or abs(np.dot(m["near_dir"](geoms[j], shapely.Point(q)), d)) < 0.9:
            continue
        # the other one must be one-way the opposite way (a carriageway pair, not a ramp)
        dj = m["near_dir"](geoms[j], shapely.Point(q))
        f2 = b2 = False
        for (direction, _), c in ow.at(shapely.Point(q), dj):
            along = (direction == "Med") == (c > 0)
            f2 |= along
            b2 |= not along
        if f2 == b2:
            continue
        allowed_j = dj if not f2 else -dj
        if np.dot(allowed_j, allowed) > -0.9:
            continue
        cross = allowed[0] * o[1] - allowed[1] * o[0]
        ok += cross > 0
        bad += cross <= 0
        break
print(f"{area}: other carriageway on the left of travel {ok}, on the right {bad}")
