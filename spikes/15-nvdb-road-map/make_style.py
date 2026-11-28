# ruff: noqa: E501  (mkgmap style rules read best on one line)
"""SPIKE (#105 step 2): style for the merged map – Topografi 50 picture, NVDB routing.

Starts from styles/topo50/mapping.csv and
- turns Topografi 50 roads (`vaglinje`) into plain, non-routable lines (they keep their look
  and street-name labels);
- adds the NVDB ways as routable roads on types that are nearly invisible (TYP: one faint
  pixel in 32, as for label-only lines – mkgmap rejects a fully transparent line), with road
  class, speed class, one-way streets and the NVDB street name for routing instructions;
- adds `lm:connector` ways (Topografi 50 path end → NVDB line) for walking and cycling.

Usage: uv run python spikes/15-nvdb-road-map/make_style.py <out style dir> [family id]
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from lm_garmin import stylegen

ROOT = Path(__file__).resolve().parents[2]
CAR, GC = "0x13", "0x12"  # routable types the Topografi 50 style does not use
NO_MOTOR = "set mkgmap:car=no; set mkgmap:truck=no; set mkgmap:bus=no; set mkgmap:taxi=no; " \
           "set mkgmap:emergency=no; set mkgmap:delivery=no"

NVDB_RULES = f"""
# ---- SPIKE #105: NVDB road network (routing only, nearly invisible) ----
maxspeed=* & maxspeed<=10 {{ set mkgmap:road-speed-class=0 }}
maxspeed=* & maxspeed>10 & maxspeed<=25 {{ set mkgmap:road-speed-class=1 }}
maxspeed=* & maxspeed>25 & maxspeed<=45 {{ set mkgmap:road-speed-class=2 }}
maxspeed=* & maxspeed>45 & maxspeed<=60 {{ set mkgmap:road-speed-class=3 }}
maxspeed=* & maxspeed>60 & maxspeed<=80 {{ set mkgmap:road-speed-class=4 }}
maxspeed=* & maxspeed>80 & maxspeed<=90 {{ set mkgmap:road-speed-class=5 }}
maxspeed=* & maxspeed>90 & maxspeed<=110 {{ set mkgmap:road-speed-class=6 }}
maxspeed=* & maxspeed>110 {{ set mkgmap:road-speed-class=7 }}
nvdb:net=bil & nvdb:motorway=* {{ name '${{name}}'; set mkgmap:foot=no; set mkgmap:bicycle=no }} [{CAR} road_class=4 road_speed=6 resolution 24]
nvdb:net=bil & nvdb:class<=1 {{ name '${{name}}' }} [{CAR} road_class=4 road_speed=5 resolution 24]
nvdb:net=bil & nvdb:class=2 {{ name '${{name}}' }} [{CAR} road_class=3 road_speed=5 resolution 24]
nvdb:net=bil & nvdb:class>=3 & nvdb:class<=4 {{ name '${{name}}' }} [{CAR} road_class=2 road_speed=4 resolution 24]
nvdb:net=bil & nvdb:class>=5 & nvdb:class<=6 {{ name '${{name}}' }} [{CAR} road_class=1 road_speed=3 resolution 24]
nvdb:net=bil {{ name '${{name}}' }} [{CAR} road_class=0 road_speed=2 resolution 24]
nvdb:net=cykel {{ name '${{name}}'; {NO_MOTOR} }} [{GC} road_class=0 road_speed=1 resolution 24]
nvdb:net=gang {{ name '${{name}}'; set mkgmap:bicycle=no; {NO_MOTOR} }} [{GC} road_class=0 road_speed=0 resolution 24]
lm:connector=yes {{ {NO_MOTOR} }} [{GC} road_class=0 road_speed=0 resolution 24]
"""


def faint(type_: str, name: str) -> str:
    return (f"[_line]\nType={type_}\nString1=0x04,{name}\nUseOrientation=Y\n"
            'Xpm="32 1 2 1"\n"a c #C8C8C8"\n"b c none"\n'
            '"abbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"\n[end]\n')


def main() -> None:
    out = Path(sys.argv[1])
    family = int(sys.argv[2]) if len(sys.argv) > 2 else 5752
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    src = (ROOT / "styles/topo50/mapping.csv").read_text(encoding="utf-8")
    rows = []
    for line in src.split("\n"):
        if line.startswith("line,vaglinje,18"):
            for opt in ('"font=small road route access=foot,bicycle"',
                        '"route access=foot,bicycle"', "route access=none"):
                line = line.replace(opt, "font=small" if "font" in opt else "")
        rows.append(line)
    (out / "mapping.csv").write_text("\n".join(rows), encoding="utf-8")
    levels = (ROOT / "styles/topo50/options").read_text().split("levels = ")[1].strip()
    files = stylegen.generated_files(out, family, levels)
    files["lines"] += NVDB_RULES
    typ_name = f"typ/{out.name}.txt"
    files[typ_name] += "\n" + faint(CAR, "NVDB väg (routing)") + "\n" + faint(GC, "NVDB gc (routing)")
    for rel, text in files.items():
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    print(f"wrote {out}: {sorted(files)}")


if __name__ == "__main__":
    main()
