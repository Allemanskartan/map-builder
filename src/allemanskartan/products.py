"""Map products built by allemanskartan, with fixed Garmin ids (issue #3).

Every map file on a device needs its own family id and its own tile (map) numbers – a
device silently skips a map whose tile numbers are already loaded (docs/device-testing.md).
Family ids 5730–5736 were used by the planning test kits and are not reused.

`--dev` builds use their own family ids and tile numbers (+2 on the family id), so a small
development map can sit next to the full map on the device without clashing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

STYLES_DIR = Path(__file__).resolve().parents[2] / "styles"


@dataclass(frozen=True)
class Product:
    key: str
    style: str
    family_id: int
    mapid_base: int  # first 8-digit tile number; splitter counts up from here
    name: str
    levels: str
    transparent: bool = False
    draw_priority: int = 25
    output: str = ""
    # Data sources and licence for the copyright message; `copyright_note` is appended.
    sources: str = "Lantmäteriet"
    licence: str = "CC0"
    copyright_note: str = ""

    @property
    def copyright(self) -> str:
        """Copyright message; the device prints "©" before it itself.

        A source notice, not an owner: "Kartdata: Lantmäteriet (CC0)" (#131).
        """
        return f"Kartdata: {self.sources} ({self.licence}){self.copyright_note}"

    def label(self, version: str) -> str:
        """The map's name on the device with the tool version, e.g. "Allemanskartan 0.9.0".

        Two builds side by side (internal memory and SD card) are then told apart in
        *Map Manager* (#184). Family id and tile numbers stay the same across versions.
        """
        return f"{self.name} {version}"

    @property
    def style_dir(self) -> Path:
        return STYLES_DIR / self.style

    @property
    def typ(self) -> Path:
        return self.style_dir / "typ" / f"{self.style}.txt"

    @property
    def filename(self) -> str:
        return self.output or f"allemanskartan-{self.key}.img"


PRODUCTS: dict[str, Product] = {
    "topo50": Product(
        key="topo50",
        style="topo50",
        family_id=5750,
        mapid_base=57500001,
        name="Allemanskartan",
        levels="0:24, 1:23, 2:22, 3:21, 4:20, 5:18, 6:16",
        output="allemanskartan.img",
    ),
    "skoter": Product(
        key="skoter",
        style="skoter",
        family_id=5751,
        mapid_base=57510001,
        name="Allemanskartan Skoter",
        levels="0:24, 1:22, 2:20, 3:18, 4:16",
        transparent=True,
        draw_priority=30,
    ),
    "skoter-osm": Product(
        key="skoter-osm",
        style="skoter-osm",
        family_id=5754,
        mapid_base=57540001,
        name="Allemanskartan OSM-skoter",
        levels="0:24, 1:22, 2:20, 3:18, 4:16",
        transparent=True,
        draw_priority=29,
        output="allemanskartan-osm-skoter.img",
        sources="OpenStreetMap contributors",
        licence="ODbL",
        copyright_note=" | openstreetmap.org/copyright",
    ),
}

DEFAULT_PRODUCTS = ("topo50", "skoter")


def product_version(version: str) -> int:
    """mkgmap's `--product-version` for a tool version: major * 100 + minor.

    mkgmap reads the integer as hundredths (100 is "1.00"), so 0.9.0 becomes 9 ("0.09")
    and 1.2.3 becomes 102; the patch number is left out. The readable version is in the
    names (`Product.label`).
    """
    m = re.match(r"(\d+)\.(\d+)", version)
    if not m:
        raise ValueError(f"not a version: {version!r}")
    major, minor = int(m[1]), int(m[2])
    if minor > 99:
        raise ValueError(f"minor version above 99: {version!r}")
    return major * 100 + minor


DEV_OFFSET = 2


def dev_variant(p: Product) -> Product:
    """Same product with dev ids and names, e.g. allemanskartan-dev.img."""
    fid = p.family_id + DEV_OFFSET
    return replace(
        p,
        family_id=fid,
        mapid_base=fid * 10_000 + 1,
        name=f"{p.name} (dev)",
        output=p.filename.removesuffix(".img") + "-dev.img",
    )
