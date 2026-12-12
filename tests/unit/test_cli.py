import pytest

from allemanskartan import cli


def test_build_requires_a_region():
    with pytest.raises(SystemExit) as e:
        cli.main(["build"])
    assert e.value.code == 2


def test_version(capsys):
    with pytest.raises(SystemExit):
        cli.main(["--version"])
    assert "allemanskartan" in capsys.readouterr().out


def test_coverage_requires_gpx_files(tmp_path, capsys):
    args = ["coverage", "--img", str(tmp_path / "missing.img"), "--gpx", str(tmp_path)]
    assert cli.main(args) == 1
    assert "No GPX files found" in capsys.readouterr().err


def test_package_version_matches_pyproject():
    import tomllib
    from pathlib import Path

    import allemanskartan

    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    assert allemanskartan.__version__ == tomllib.loads(pyproject.read_text())["project"]["version"]


@pytest.mark.parametrize(
    ("products", "dem_dir", "nvdb_dir", "expected"),
    [
        (None, None, None, ["topo50", "skoter", "vector", "search"]),
        (None, "dem", None, ["topo50", "skoter", "vector", "terrain", "search"]),
        ("topo50", None, None, ["topo50", "vector", "search"]),
        ("topo50", None, "nvdb", ["topo50", "vector", "search", "car-graph"]),
    ],
)
def test_web_adds_terrain_and_car_graph_only_with_their_data(products, dem_dir, nvdb_dir, expected):
    import argparse

    a = argparse.Namespace(
        products=products, web=True, osm=None, dem_dir=dem_dir, nvdb_dir=nvdb_dir
    )
    assert cli._products(a) == expected
