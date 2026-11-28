"""GPX test routes for the car-routing device test (#99, spike).

Writes one <rte> per test case with its start and end snapped to the nearest level-0 road of
the given .img. Copy the file to Garmin/GPX/ on the device; navigate each route with the
driving profile and take a screenshot.

usage: uv run python spikes/14-car-routing/routes.py dist/car-b/lm-dev-topo50.img OUT.gpx
"""

import math
import sys
from pathlib import Path
from xml.sax.saxutils import escape

from lm_garmin.verify import decode

# name, description, [(label, lat, lon), ...]
TESTS = [
    ("C1 Marknadsv NO", "Stora Marknadsvägen between the roundabouts is two-way: expect the direct way",
     [("C1 start", 59.44303, 18.07114), ("C1 mal", 59.44492, 18.07523)]),
    ("C2 Marknadsv SW", "Stora Marknadsvägen the other way: expect the direct way",
     [("C2 start", 59.44492, 18.07523), ("C2 mal", 59.44303, 18.07114)]),
    ("C3 Jarnvagsall mot", "Järnvägsallén against the one-way: expect a detour",
     [("C3 start", 59.44661, 18.10347), ("C3 mal", 59.44844, 18.10549)]),
    ("C4 TabyC Arninge", "Täby C → Arninge: right ramps and carriageway on E18",
     [("C4 start", 59.4439, 18.0700), ("C4 mal", 59.4598, 18.1360)]),
    ("C5 Arninge TabyC", "Arninge → Täby C: the other carriageway",
     [("C5 start", 59.4598, 18.1360), ("C5 mal", 59.4439, 18.0700)]),
    ("C6 Storuman Hemavan", "E12 Storuman → Hemavan: time estimate (real ≈ 1 h 30)",
     [("C6 start", 65.0960, 17.1090), ("C6 mal", 65.8150, 15.0900)]),
    ("C7 Tarnaby Joesjo", "Tärnaby → end of road 1116 at Joesjö (dead end)",
     [("C7 start", 65.7150, 15.2700), ("C7 mal", 65.742188, 14.830749)]),
]


def main():
    img, out = Path(sys.argv[1]), Path(sys.argv[2])
    verts = []
    for f in decode(img):
        p = f["properties"]
        if p.get("road") and p["level"] == 0 and p["type"] in {hex(t) for t in range(1, 0x0c)}:
            verts.extend((c[1], c[0], p["label"]) for c in f["geometry"]["coordinates"])

    def snap(lat, lon):
        k = math.cos(math.radians(lat))
        return min(verts, key=lambda v: (v[0] - lat) ** 2 + ((v[1] - lon) * k) ** 2)

    rtes = []
    for name, desc, pts in TESTS:
        rp = []
        for label, lat, lon in pts:
            la, lo, road = snap(lat, lon)
            d = math.hypot((la - lat) * 111e3, (lo - lon) * 111e3 * math.cos(math.radians(lat)))
            print(f"{label:10s} → {la:.6f},{lo:.6f} on {road.strip(chr(4)) or '(unnamed)'} ({d:.0f} m)")
            rp.append(f'    <rtept lat="{la:.6f}" lon="{lo:.6f}"><name>{escape(label)}</name></rtept>')
        rtes.append(
            f"  <rte>\n    <name>{escape(name)}</name>\n    <desc>{escape(desc)}</desc>\n"
            + "\n".join(rp) + "\n  </rte>"
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<gpx version="1.1" creator="lm-garmin spike #99" xmlns="http://www.topografix.com/GPX/1/1">\n'
        + "\n".join(rtes) + "\n</gpx>\n",
        encoding="utf-8",
    )
    print(f"wrote {out} ({len(rtes)} routes)")


main()
