"""Map names on the device carry the tool version (#184)."""

import json
from pathlib import Path

import pytest

from allemanskartan import __version__, build, offline
from allemanskartan.products import PRODUCTS, dev_variant, product_version

LAYOUT = Path(__file__).resolve().parents[2] / "layout" / "sweden" / "regions.json"


def options(args: list[str]) -> dict[str, str]:
    return dict(a.removeprefix("--").split("=", 1) for a in args)


def test_label_adds_version():
    assert PRODUCTS["topo50"].label("0.9.0") == "Allemanskartan 0.9.0"
    assert PRODUCTS["skoter"].label("0.9.0") == "Allemanskartan Skoter 0.9.0"
    assert dev_variant(PRODUCTS["topo50"]).label("0.9.0") == "Allemanskartan (dev) 0.9.0"


@pytest.mark.parametrize(
    ("version", "number"), [("0.9.0", 9), ("0.10.2", 10), ("1.0.0", 100), ("1.2.3", 102)]
)
def test_product_version(version, number):
    assert product_version(version) == number


def test_product_version_rejects_bad_input():
    with pytest.raises(ValueError):
        product_version("dev")
    with pytest.raises(ValueError):
        product_version("1.100.0")
    assert product_version(__version__) > 0


@pytest.mark.parametrize("key", ["topo50", "skoter"])
def test_map_names_carry_the_version(key):
    product = PRODUCTS[key]
    opts = options(build.map_names(product, version="0.9.0"))
    label = f"{product.name} 0.9.0"
    assert opts == {
        "family-name": label,
        "series-name": label,
        "description": label,
        "product-version": "9",
    }


def test_map_names_default_to_the_tool_version():
    opts = options(build.map_names(PRODUCTS["topo50"]))
    assert opts["family-name"] == f"Allemanskartan {__version__}"


def test_region_files_share_the_family_name():
    """Region files load as one map only with the same family; their description differs."""
    product = PRODUCTS["topo50"]
    a = options(build.map_names(product, "Allemanskartan 0.9.0 01 Skåne", version="0.9.0"))
    b = options(build.map_names(product, "Allemanskartan 0.9.0 08 Jämtland", version="0.9.0"))
    assert a["family-name"] == b["family-name"] == "Allemanskartan 0.9.0"
    assert a["series-name"] == b["series-name"]
    assert a["product-version"] == b["product-version"]
    assert a["description"] != b["description"]


@pytest.mark.parametrize("version", ["0.9.0", "10.10.10"])
def test_sweden_region_descriptions_fit_and_keep_the_version(version):
    regions = json.loads(LAYOUT.read_text(encoding="utf-8"))["regions"]
    prefix_of = {r["id"]: f"{PRODUCTS['topo50'].label(version)} {r['id']}" for r in regions}
    texts = {r["id"]: offline.description(prefix_of[r["id"]], r.get("name") or "") for r in regions}
    for rid, text in texts.items():
        assert len(text) <= offline.DESCRIPTION_LIMIT
        assert text.startswith(prefix_of[rid])
    assert len(set(texts.values())) == len(texts)
