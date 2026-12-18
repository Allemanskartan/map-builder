"""Generate two Montana screens for #80. Run with the project venv from the repo root."""

import subprocess
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

from pyproj import Geod

from allemanskartan.tools import find_java
from allemanskartan.verify import decode

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent / "out-settlements"
STYLE = OUT / "style"
FID = 5761
TITLE = "AK80 Typetest"
# Rows north to south. A separate grey marker shows the row even if its label is hidden.
ROWS = {
    "A": (("0x0a00", 20),),
    "B": (("0x2800", 20),),
    "C": (("0x0e00", 20),),
    "D": (("0x0e00", 24), ("0x2800", 20)),
    "E": (("0x0e00", 20), ("0x2800", 20)),
    "F": (("0x0f00", 20),),
}
# Keep away from the earlier A/F waypoints and from each other's screenshot extents.
SITES = [(80, 18.106, 59.463), (250, 18.040, 59.484)]
GEO = Geod(ellps="WGS84")


def main():
    java = find_java()
    if not java:
        raise SystemExit("Java is required to build the settlement kit")
    STYLE.mkdir(parents=True, exist_ok=True)
    osm = ET.Element("osm", version="0.6")
    gpx = ET.Element(
        "gpx", version="1.1", creator="AK80", xmlns="http://www.topografix.com/GPX/1/1"
    )
    expected = Counter()
    for scale, lon, lat in SITES:
        wp = ET.SubElement(gpx, "wpt", lat=str(lat), lon=str(lon))
        ET.SubElement(wp, "name").text = f"AK80 TEST {scale}m"
        for row, offset in zip(ROWS, (4.8, 3.3, 1.8, -1.8, -3.3, -4.8), strict=True):
            x, y, _ = GEO.fwd(lon, lat, 0, scale * offset)
            name = f"{row} Grindtorp {scale}"
            for kind, west in [(row, 0.6), ("tick", 2.8)]:
                e, n, _ = GEO.fwd(x, y, 270, west * scale)
                node = ET.SubElement(
                    osm, "node", id=str(len(osm) + 1), lat=str(n), lon=str(e), version="1"
                )
                ET.SubElement(node, "tag", k="probe", v=kind)
                if kind != "tick":
                    ET.SubElement(node, "tag", k="name", v=name)
            for typ, res in ROWS[row]:
                for level in range(25 - res):
                    expected[level, int(typ, 16), name] += 1
    for root, filename in [(osm, "test.osm"), (gpx, "AK80TEST.gpx")]:
        ET.ElementTree(root).write(OUT / filename, encoding="utf-8", xml_declaration=True)

    rules = ["probe=tick [0x2f00 resolution 20]"]
    for row, entries in ROWS.items():
        for i, (typ, res) in enumerate(entries):
            more = " continue" if i + 1 < len(entries) else ""
            rules.append(f"probe={row} {{ name '${{name}}' }} [{typ} resolution {res}{more}]")
    for filename in ["version", "info", "options"]:
        (STYLE / filename).write_bytes((ROOT / "styles/topo50" / filename).read_bytes())
    for filename in ["lines", "polygons", "relations"]:
        (STYLE / filename).write_text("")
    (STYLE / "points").write_text("\n".join(rules) + "\n")
    typfile = OUT / "AK80TEST.txt"
    data = f"[_id]\nFID={FID}\nProductCode=1\nCodePage=65001\n[end]\n"
    for typ in ("0x0a00", "0x0e00", "0x0f00"):
        data += f'[_point]\nType={typ}\nXpm="1 1 1 1"\n"a c none"\n"a"\n[end]\n'
    data += '[_point]\nType=0x2f00\nXpm="7 3 1 1"\n"a c #707070"\n' + '"aaaaaaa"\n' * 3 + "[end]\n"
    typfile.write_text(data)
    subprocess.run(
        [
            java,
            "-jar",
            ROOT / "tools/mkgmap-r4924/mkgmap.jar",
            f"--output-dir={OUT}",
            f"--style-file={STYLE}",
            f"--family-id={FID}",
            "--product-id=1",
            f"--mapname={FID}0001",
            f"--family-name={TITLE}",
            f"--series-name={TITLE}",
            f"--description={TITLE}",
            "--unicode",
            "--lower-case",
            "--country-name=Sweden",
            "--country-abbr=SWE",
            "--index",
            "--gmapsupp",
            OUT / "test.osm",
            typfile,
        ],
        check=True,
    )
    img = OUT / "ak80-test.img"
    (OUT / "gmapsupp.img").replace(img)
    actual = Counter()
    for feature in decode(img):
        p = feature["properties"]
        if p["kind"] == "point" and p["label"]:
            actual[p["level"], int(p["type"], 16), p["label"]] += 1
    assert actual == expected, (expected - actual, actual - expected)
    print(img, actual.total(), "verified label records")


if __name__ == "__main__":
    main()
