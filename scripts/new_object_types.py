"""List the object types of a Topografi 50 delivery that mapping.csv does not know.

The build says nothing about them: a new type is converted, matches no rule and is not drawn.
See docs/data-refresh.md. Prints one line per type and exits with 1 if there are any.

Usage: uv run python scripts/new_object_types.py [GeoPackage folder, default <cache>/gpkg]
"""

import sqlite3
import sys
from pathlib import Path

from allemanskartan import stylegen
from allemanskartan.tools import cache_dir

MAPPING = Path(__file__).parent.parent / "styles" / "topo50" / "mapping.csv"


def new_types(folder: Path, known: set[tuple[str, str]]) -> list[tuple[str, str, str, int]]:
    """(layer, objekttypnr, objekttyp, objects) without a rule; a rule without a type takes all."""
    found = []
    for file in sorted(p for p in folder.glob("*.gpkg") if not p.name.startswith("._")):
        with sqlite3.connect(f"file:{file}?mode=ro", uri=True) as db:
            layers = [r[0] for r in db.execute("SELECT table_name FROM gpkg_geometry_columns")]
            for layer in layers:
                columns = {c[1] for c in db.execute(f'PRAGMA table_info("{layer}")')}
                if "objekttypnr" not in columns or (layer, "") in known:
                    continue
                types = db.execute(
                    f'SELECT objekttypnr, max(objekttyp), count(*) FROM "{layer}" GROUP BY 1'
                )
                found += [(layer, str(t), name, n) for t, name, n in types]
    return [f for f in found if f[:2] not in known]


if __name__ == "__main__":
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else cache_dir() / "gpkg"
    rules = stylegen.load(MAPPING)
    new = new_types(folder, {(r.layer, r.t) for r in rules})
    for layer, code, name, count in new:
        print(f"{layer} {code} {name}: {count} objects")
    print(f"{len(new)} object types without a row in {MAPPING.name}")
    sys.exit(bool(new))
