"""SPIKE (#99): NVDB direction of travel and speed limits on Topografi 50 roads.

Not production code – lives only on the spike branch. Enabled with `LM_TRAFFIC=<dir>` of
full NVDB county GeoPackages (Lastkajen *Länsfiler*); `nvdb extract` keeps only the name
layers.

Each road piece is sampled every `STEP` metres. NVDB pieces within `BUFFER` metres that run
within `MAX_ANGLE` of the road are candidates:

- ForbjudenFardriktning (`DIRECTION` Med/Mot relative to the NVDB line): forbidden travel
  direction. A Topografi 50 line with bans in both directions nearby stays two-way when the NVDB
  lines lie on both sides of it (a divided road drawn as one line); otherwise the nearest
  NVDB line wins (ramps side by side). Time-limited bans are ignored.
- Hastighetsgrans: the speed limit of the nearest candidate.

Candidates count only when they are about as near as the nearest NVDB car link
(Vagtrafiknat `bilnät`), so a parallel street a few metres away does not lend the road its
one-way or speed.

A piece gets `oneway=yes|-1` when at least `AGREE` of its covered samples say so, and
`lm:maxspeed` from the most common speed.
"""

from __future__ import annotations

import math
import os
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pyogrio
import shapely

ONEWAY = "NVDB_DK_O_77_ForbjudenFardriktning"
SPEED = "NVDB_DK_O_48_Hastighetsgrans"
NET = "NVDB_DK_O_88_Vagtrafiknat"
STEP, BUFFER, MAX_ANGLE, AGREE = 10.0, 15.0, 30.0, 0.8
NEAR = 3.0  # m: an NVDB line this close runs on the road itself
TIMED = ("Tidsintervall__Startdag1", "Tidsintervall__Klockslag__Starttid__Timme11")


def sources() -> list[Path]:
    d = os.environ.get("LM_TRAFFIC")
    return sorted(Path(d).glob("*.gpkg")) if d else []


def _dir(line, s: float) -> np.ndarray:
    a = shapely.line_interpolate_point(line, max(s - 2, 0))
    b = shapely.line_interpolate_point(line, min(s + 2, line.length))
    v = np.array([b.x - a.x, b.y - a.y])
    n = math.hypot(*v)
    return v / n if n else v


class _Layer:
    def __init__(self) -> None:
        self.g: list = []
        self.v: list = []
        self.tree = None

    def add(self, geoms, values) -> None:
        for g, v in zip(geoms, values, strict=True):
            for p in shapely.get_parts(g) if g is not None else ():
                if p.length > 0:
                    self.g.append(p)
                    self.v.append(v)

    def done(self) -> None:
        self.g = np.array(self.g, dtype=object)
        self.tree = shapely.STRtree(self.g)

    def at(self, p, d, side: bool = False):
        out = []
        for i in self.tree.query(p, predicate="dwithin", distance=BUFFER):
            g = self.g[i]
            s = g.project(p)
            c = float(np.dot(_dir(g, s), d))
            if abs(c) < math.cos(math.radians(MAX_ANGLE)):
                continue
            if not side:
                out.append((self.v[i], c))
                continue
            q = g.interpolate(s)
            o = (q.x - p.x, q.y - p.y)
            dist = math.hypot(*o)
            # +1 left of the road direction d, -1 right, 0 on it
            cross = d[0] * o[1] - d[1] * o[0]
            out.append((self.v[i], c, dist, 0 if dist < NEAR else (1 if cross > 0 else -1)))
        return out


@dataclass
class Stats:
    km: float = 0.0
    oneway_km: float = 0.0
    oneway_mixed: int = 0
    speed_km: float = 0.0
    pieces: int = 0
    by_speed: Counter = field(default_factory=Counter)

    def as_dict(self) -> dict:
        return {
            "km": round(self.km / 1000, 1),
            "oneway_km": round(self.oneway_km / 1000, 1),
            "oneway_mixed_pieces": self.oneway_mixed,
            "speed_share": round(self.speed_km / self.km, 4) if self.km else 0.0,
            "pieces": self.pieces,
            "speed_km": {k: round(v / 1000, 1) for k, v in self.by_speed.most_common()},
        }


class Traffic:
    def __init__(self, paths: list[Path], bbox) -> None:
        pad = (bbox[0] - 50, bbox[1] - 50, bbox[2] + 50, bbox[3] + 50)
        self.ow, self.sp, self.net = _Layer(), _Layer(), _Layer()
        self.stats = Stats()
        for path in paths:
            meta, _, wkb, f = pyogrio.raw.read(
                path, layer=ONEWAY, bbox=pad, columns=["DIRECTION", *TIMED]
            )
            if wkb is not None and len(wkb):
                cols = dict(zip(meta["fields"], f, strict=True))
                timed = [
                    bool(a) or (b is not None and b == b and b != 0)
                    for a, b in zip(cols[TIMED[0]], cols[TIMED[1]], strict=True)
                ]
                keep = [d for d, t in zip(cols["DIRECTION"], timed, strict=True)]
                geoms = [
                    g if not t else None
                    for g, t in zip(shapely.force_2d(shapely.from_wkb(wkb)), timed, strict=True)
                ]
                self.ow.add(geoms, keep)
            _, _, wkb, _ = pyogrio.raw.read(
                path, layer=NET, bbox=pad, columns=[], where="Nattyp = 'bilnät'"
            )
            if wkb is not None and len(wkb):
                self.net.add(shapely.force_2d(shapely.from_wkb(wkb)), [None] * len(wkb))
            meta, _, wkb, f = pyogrio.raw.read(
                path, layer=SPEED, bbox=pad, columns=["Hogsta_tillatna_hastighet"]
            )
            if wkb is not None and len(wkb):
                self.sp.add(shapely.force_2d(shapely.from_wkb(wkb)), list(f[0]))
        self.ow.done()
        self.sp.done()
        self.net.done()

    def tags(self, line) -> dict[str, str]:
        """`oneway` and `lm:maxspeed` for one road piece (EPSG:3006)."""
        length = line.length
        n = max(1, int(length // STEP))
        ow: list[str] = []
        sp: list[int] = []
        for k in range(n):
            s = (k + 0.5) * length / n
            p = shapely.line_interpolate_point(line, s)
            d = _dir(line, s)
            # Only NVDB lines about as near as the nearest car link describe this road: a
            # parallel parking street a few metres away must not lend it its one-way (#99, C1).
            links = [dist for *_, dist, _ in self.net.at(p, d, side=True)]
            reach = max(min(links) + NEAR, 1.5 * min(links)) if links else BUFFER
            ow.append(_direction([c for c in self.ow.at(p, d, side=True) if c[2] <= reach]))
            v = [(dist, _kmh(val)) for val, _, dist, _ in self.sp.at(p, d, side=True)]
            v = [x for x in v if x[1] and x[0] <= reach]
            if v:
                sp.append(min(v)[1])
        out: dict[str, str] = {}
        st = self.stats
        st.km += length
        st.pieces += 1
        top, cnt = Counter(ow).most_common(1)[0]
        if top != "no" and cnt / n >= AGREE:
            out["oneway"] = top
            st.oneway_km += length
        elif len(set(ow) - {"no"}) and cnt / n < AGREE:
            st.oneway_mixed += 1
        if sp:
            speed = Counter(sp).most_common(1)[0][0]
            out["lm:maxspeed"] = str(speed)
            st.speed_km += length
            st.by_speed[speed] += length
        return out


def _direction(cands) -> str:
    """Allowed direction at one sample from (DIRECTION, cos, distance, side) candidates.

    Bans in both directions mean either a divided road drawn as one line (NVDB carriageways
    on both sides of it: two-way) or a ramp running next to another one (the nearest NVDB
    line is the ramp itself).
    """
    fwd = [(dist, sd) for direction, c, dist, sd in cands if (direction == "Med") == (c > 0)]
    bwd = [(dist, sd) for direction, c, dist, sd in cands if (direction == "Med") != (c > 0)]
    if fwd and bwd:
        f, b = min(fwd), min(bwd)
        if f[1] and b[1] and f[1] != b[1]:
            return "no"  # carriageways on both sides
        fwd, bwd = (fwd, []) if f[0] < b[0] else ([], bwd)
    return "-1" if fwd else "yes" if bwd else "no"


def _kmh(v) -> int | None:
    if v is None:
        return None
    s = str(v).strip()
    if s == "gångfart":
        return 7
    return int(s) if s.isdigit() else None


# mkgmap road_speed class for a speed limit (mkgmap's default style table).
SPEED_CLASS = ((10, 0), (25, 1), (40, 2), (60, 3), (80, 4), (90, 5), (110, 6))


def style_rules() -> str:
    """Rules at the top of `lines` that turn lm:maxspeed into mkgmap:road-speed-class."""
    out = []
    lo = 0
    for hi, cls in SPEED_CLASS:
        out.append(
            f"lm:maxspeed=* & lm:maxspeed>{lo} & lm:maxspeed<={hi} "
            f"{{ set mkgmap:road-speed-class={cls} }}\n"
        )
        lo = hi
    out.append(f"lm:maxspeed=* & lm:maxspeed>{lo} {{ set mkgmap:road-speed-class=7 }}\n")
    return "".join(out)
