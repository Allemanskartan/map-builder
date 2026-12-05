"""scripts/new_object_types.py finds types of a delivery that the style has no row for."""

import runpy
import sqlite3
from pathlib import Path

ROOT = Path(__file__).parents[2]


def test_types_without_a_rule_are_listed(tmp_path):
    with sqlite3.connect(tmp_path / "kommunikation_sverige.gpkg") as db:
        db.execute("CREATE TABLE gpkg_geometry_columns (table_name TEXT)")
        for layer in ("vaglinje", "farjeled", "utan_typ"):
            db.execute("INSERT INTO gpkg_geometry_columns VALUES (?)", (layer,))
        db.execute("CREATE TABLE vaglinje (objekttypnr INTEGER, objekttyp TEXT)")
        db.executemany("INSERT INTO vaglinje VALUES (?, ?)", [(1801, "Motorväg"), (1899, "Ny")] * 2)
        db.execute("CREATE TABLE farjeled (objekttypnr INTEGER, objekttyp TEXT)")
        db.execute("INSERT INTO farjeled VALUES (1898, 'Ny färja')")
        db.execute("CREATE TABLE utan_typ (namn TEXT)")
    new_types = runpy.run_path(str(ROOT / "scripts" / "new_object_types.py"))["new_types"]
    known = {("vaglinje", "1801"), ("farjeled", "")}  # "" takes every type of the layer
    assert new_types(tmp_path, known) == [("vaglinje", "1899", "Ny", 2)]
