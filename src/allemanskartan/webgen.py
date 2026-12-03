"""Web targets from `mapping.csv` (ADR-0012): the Planetiler schema for `vector.pmtiles`
and the MapLibre style that draws it.

A row with a `web` value is written to a vector tile layer. The value is `layer` or
`layer:minzoom`; without a zoom it follows the mkgmap resolution (a Garmin resolution r is
about web zoom r − 8: one unit is 360°/2^r, one pixel of a 256-pixel tile at zoom z is
360°/2^(z+8)). Features stay up to the maximum zoom; Planetiler has no maximum per feature,
so overview-only rows (a resolution range) are not marked for the web.

mkgmap applies the first matching rule per object (unless the rule says `continue`), while
Planetiler emits every matching feature. Each web feature therefore excludes the objects an
earlier rule for the same table and object type already took.

Every feature carries `type`, the Garmin type of its row; the MapLibre style selects features
by it and, for lines, by `t`, the objekttypnr. How they look comes from `web.csv`.
"""

from __future__ import annotations

import csv
import json
import math
import re
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

from .stylegen import HEADER, Rule, load

MAX_ZOOM = 14
SCHEMA_FILE = "planetiler.yml"
STYLE_FILE = "maplibre.json"
LOOK_FILE = "web.csv"
TILES_URL = "pmtiles://vector.pmtiles"
SOURCE = "allemanskartan"
CONTOUR_LABELS = "hojdkurvstext"
ATTRIBUTION = (
    '<a href="https://www.lantmateriet.se/">Lantmäteriet</a> Topografi 50 (CC0), '
    '<a href="https://www.trafikverket.se/">Trafikverket</a> NVDB (CC0)'
)
GEOMETRY = {"point": "point", "line": "line", "polygon": "polygon"}


def zooms(rule: Rule) -> tuple[str, int, int]:
    """Tile layer and zoom range of a rule with a `web` value: `layer[:min[-max]]`.

    Without a zoom, the minimum follows the Garmin resolution (resolution - 8). A maximum
    hands a zoom range to another source, such as Topografi 250 below Topografi 100.
    """
    m = re.fullmatch(r"([a-z_]+)(?::(\d+)(?:-(\d+))?)?", rule.web)
    if not m:
        raise ValueError(f"{rule.layer}/{rule.t}: bad web value {rule.web!r}")
    layer, lo, hi = m.groups()
    min_zoom = int(lo) if lo else min(int(rule.resolution.partition("-")[0]) - 8, MAX_ZOOM)
    max_zoom = int(hi) if hi else MAX_ZOOM
    if not 0 <= min_zoom <= max_zoom <= MAX_ZOOM:
        raise ValueError(f"{rule.layer}/{rule.t}: bad web zoom range {rule.web!r}")
    return layer, min_zoom, max_zoom


_TOKEN = re.compile(
    r"\s*(?:(?P<op>[()&|])|(?P<cmp>[\w:]+)\s*(?P<rel>!=|<=|>=|=|<|>|~)\s*"
    r"(?P<val>'[^']*'|[^\s&|()]+))"
)


def condition(text: str):
    """A mkgmap rule condition as a Planetiler boolean expression."""
    tokens = []
    pos = 0
    while pos < len(text.rstrip()):
        m = _TOKEN.match(text, pos)
        if not m:
            raise ValueError(f"unsupported condition {text!r} at {text[pos:]!r}")
        tokens.append(m)
        pos = m.end()

    def unquote(v: str) -> str:
        return v[1:-1] if v.startswith("'") else v

    def comparison(m):
        key, rel, val = m["cmp"], m["rel"], unquote(m["val"])
        if rel == "=":
            return {key: "__any__" if val == "*" else val}
        if rel == "!=":
            return {key: ""} if val == "*" else {"__not__": {key: val}}
        tag = f"feature.tags[{json.dumps(key)}]"
        if rel == "~":
            script = f"${{ {tag}.matches({json.dumps('^(' + val + ')$')}) }}"
        else:
            script = f"${{ double({tag}) {rel} {float(val)} }}"
        # The structured part runs first, so the script never sees a missing tag.
        return {"__all__": [{key: "__any__"}, script]}

    def parse(i: int, stop: str | None):
        terms, any_of = [], []
        while i < len(tokens):
            m = tokens[i]
            if m["op"] == ")":
                break
            if m["op"] == "(":
                expr, i = parse(i + 1, ")")
                terms.append(expr)
            elif m["op"] == "&":
                pass
            elif m["op"] == "|":
                any_of.append(_all(terms))
                terms = []
            else:
                terms.append(comparison(m))
            i += 1
        if stop and (i >= len(tokens) or tokens[i]["op"] != stop):
            raise ValueError(f"unbalanced parentheses in {text!r}")
        any_of.append(_all(terms))
        return (any_of[0] if len(any_of) == 1 else {"__any__": any_of}), i

    expr, i = parse(0, None)
    if i != len(tokens):
        raise ValueError(f"unbalanced parentheses in {text!r}")
    return expr


def _all(terms: list):
    return terms[0] if len(terms) == 1 else {"__all__": terms}


def match(rule: Rule):
    """Planetiler expression for the objects a rule's own condition selects."""
    terms = [{"lm:l": rule.layer}]
    if rule.t:
        terms.append({"lm:t": rule.t})
    if rule.condition:
        terms.append(condition(rule.condition))
    return _all(terms)


def _earlier(rules: list[Rule], index: int) -> list[Rule]:
    """Earlier rules that take an object before rule `index` (mkgmap: first match wins)."""
    r = rules[index]
    return [
        e
        for e in rules[:index]
        if e.kind == r.kind
        and e.layer == r.layer
        and (e.t == r.t or not e.t or not r.t)
        and "continue" not in e.options.split()
        and _translatable(e)
    ]


def _translatable(rule: Rule) -> bool:
    """Whether a rule's condition has a Planetiler expression.

    An earlier rule that cannot be expressed (`area_size()`) is left out of the exclusions,
    so the web row also takes its objects; such rows never carry a `web` value themselves.
    """
    try:
        match(rule)
    except ValueError:
        return False
    return True


# Overview polygons (rows with a zoom range ending below Topografi 50) are simplified more:
# at Planetiler's defaults (0.1 px, 1 px) the z4–z9 forest and wetland tiles of a Sweden
# build reached 650 kB gzipped; with these they stay under 140 kB and the low-zoom part
# shrinks from 98 to 27 MB (#147). Merging touching polygons made tiles bigger.
OVERVIEW_MIN_SIZE = 2  # px
OVERVIEW_TOLERANCE = 0.5  # px

# Topografi 50 cuts roads into short segments: half of the motorway segments in Stockholm
# County are under 77 m, one pixel at z10. Planetiler drops lines under 1 px below the maximum
# zoom, which left gaps in the main roads, railways and borders (27 % of the motorway length
# at z8). Every line is therefore kept, and lines with the same attributes are joined per
# tile. That also makes the file smaller than dropping them did.
LINE_MIN_SIZE = 0  # px
MERGE_LINES = {"merge_line_strings": {"min_length": 0, "buffer": 4}}


def _web_kind(rule: Rule) -> tuple[str, str] | None:
    """Geometry and type of a rule in the tiles, or None if the web does not have it.

    A `drop` row with a `web` value is a point that only the web draws, such as the contour
    labels. It has no Garmin type, so its type is the Lantmäteriet layer.
    """
    if not rule.web:
        return None
    return ("point", rule.layer) if rule.kind == "drop" else (rule.kind, rule.type)


def _attributes(rule: Rule, layer: str = "") -> list[dict]:
    if rule.layer == CONTOUR_LABELS:
        return [
            {"key": "type", "value": rule.layer},
            {"key": "ele", "tag_value": "lm:karttext"},
            {"key": "rot", "tag_value": "lm:textriktning", "type": "double"},
        ]
    attrs = [{"key": "type", "value": rule.type}]
    if layer == "landcover":
        return attrs  # the style draws no land-cover names
    if rule.kind == "point":
        attrs += [
            {"key": "name", "tag_value": "name"},
            {"key": "size", "tag_value": "lm:textstorleksklass", "type": "integer"},
            {"key": "pos", "tag_value": "lm:textlage", "type": "integer"},
            {"key": "class", "tag_value": "lm:textkategori"},
        ]
    elif rule.kind == "line":
        attrs += [
            {"key": "name", "coalesce": [{"tag_value": "name"}, {"tag_value": "lm:gatunamn_nvdb"}]},
            {"key": "ref", "tag_value": "ref"},
        ]
        # The web look can differ within a Garmin type (Huvudgata and Landsväg liten are both 0x04).
        attrs.append({"key": "t", "value": rule.t} if rule.t else {"key": "t", "tag_value": "lm:t"})
    else:
        attrs.append({"key": "name", "tag_value": "name"})
    return attrs


def schema(rules: list[Rule], name: str) -> dict:
    """The Planetiler custom-map schema, without `sources` (they are set per build)."""
    layers: dict[str, list] = {}
    for i, rule in enumerate(rules):
        if not (web := _web_kind(rule)):
            continue
        layer, min_zoom, max_zoom = zooms(rule)
        feature = {
            "geometry": GEOMETRY[web[0]],
            "min_zoom": min_zoom,
            **({"max_zoom": max_zoom} if max_zoom < MAX_ZOOM else {}),
            **(
                {"min_size": OVERVIEW_MIN_SIZE, "tolerance": OVERVIEW_TOLERANCE}
                if max_zoom < MAX_ZOOM and rule.kind == "polygon"
                else {}
            ),
            **({"min_size": LINE_MIN_SIZE} if rule.kind == "line" else {}),
            "include_when": match(rule),
            "attributes": _attributes(rule, layer),
        }
        earlier = [match(e) for e in _earlier(rules, i)]
        if earlier:
            feature["exclude_when"] = earlier[0] if len(earlier) == 1 else {"__any__": earlier}
        layers.setdefault(layer, []).append(feature)
    return {
        "schema_name": f"Allemanskartan {name}",
        "schema_description": "Generated from mapping.csv by `allemanskartan style generate`.",
        "attribution": ATTRIBUTION,
        "layers": [
            {
                "id": layer,
                "features": features,
                **(
                    {"tile_post_process": MERGE_LINES}
                    if any(f["geometry"] == "line" for f in features)
                    else {}
                ),
            }
            for layer, features in layers.items()
        ],
    }


def render_schema(rules: list[Rule], name: str) -> str:
    """The schema as YAML text (JSON is YAML 1.2), with the generated-file header."""
    return HEADER + json.dumps(schema(rules, name), ensure_ascii=False, indent=1) + "\n"


# MapLibre style (#146). Both the Garmin map and the web map imitate Lantmäteriet's raster map
# Karta 1:50 000, each directly: the web look is measured there and kept in `web.csv`, and
# nothing is taken from the TYP. One raster pixel (5 m) is one CSS pixel at about zoom 12.7 in
# Sweden, so symbols have the raster's size there. Karta 1:10 000 draws symbols at about the same
# pixel size at zoom 15, so they hardly grow in between.
STYLE_BACKGROUND = "#FFFFEA"  # Öppen mark: land without a land-cover polygon
WIDTH_SCALE = ((6, 0.2), (8, 0.3), (10, 0.5), (12, 0.85), (13, 1), (15, 1.15), (18, 2.5))
MIN_WIDTH = 0.5  # px
HALO_COLOUR = "#FFFFFF"
# Inter, the website's UI font (allemanskartan.se design system); the website serves the
# glyph PBFs next to the style, so the URL is relative.
FONT = ["Inter Regular"]
FONT_BOLD = ["Inter SemiBold"]
FONT_ITALIC = ["Inter Italic"]
GLYPHS = "glyphs/{fontstack}/{range}.pbf"
SPRITE = "sprite"
# Text colours by `textkategori`; settlement names are upright, all others italic.
TEXT_COLOURS = {
    "Tätort": "#000000",
    "Bebyggelse": "#000000",
    "Kyrka": "#000000",
    "Hydrografi": "#0080E6",
    "Skyddad natur": "#3F9A2B",
}
TEXT_COLOUR = "#464646"
CONTOUR_COLOUR = "#A48061"
CONTOUR_TEXT_SIZE = 12  # px
UPRIGHT = ["Tätort", "Bebyggelse", "Kyrka"]
# The raster's text (`textstorleksklass` 2 is about 22 px high) is too big for a screen full of
# names; the web uses about 65 % of it and keeps the proportions between the classes.
TEXT_SIZE = (10, 2.2)  # px at zoom 13: base + step per size class
TEXT_SCALE = ((5, 0.6), (9, 0.7), (13, 1), (17, 1.2))

KINDS = ("fill", "outline", "line")


@dataclass(frozen=True)
class Look:
    """One fill or stroke of the web map: a row of `web.csv`."""

    kind: str
    type: str
    t: str
    name: str
    colour: str
    opacity: str
    width: str
    dash: str
    offset: str
    gap: str
    cap: str
    pattern: str
    source: str


def load_look(path: Path) -> list[Look]:
    lines = [
        ln
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    looks = []
    for row in csv.DictReader(lines):
        look = Look(**{k: (v or "").strip() for k, v in row.items()})
        where = f"{path.name}: {look.kind} {look.type} {look.t}".rstrip()
        if look.kind not in KINDS:
            raise ValueError(f"{where}: unknown kind")
        if look.source not in ("50k", "est"):
            raise ValueError(f"{where}: source must be 50k or est")
        if look.pattern and look.pattern not in PATTERNS:
            raise ValueError(f"{where}: unknown pattern {look.pattern!r}")
        if bool(look.colour) == bool(look.pattern):
            raise ValueError(f"{where}: needs a colour or a pattern")
        if (look.kind == "fill") == bool(look.width):
            raise ValueError(f"{where}: strokes need a width, fills have none")
        looks.append(look)
    return looks


# `textlage` says which part of the text sits on the point, numbered like a numeric keypad: 1 is
# the lower left corner, 9 the upper right. Places with a Swedish and a Sami name have two points
# a few pixels apart, one name above (1–3) and one below (7–9); centred, they collide and only
# one is drawn (Hemavan/Bïerke).
ANCHORS = {
    1: "bottom-left",
    2: "bottom",
    3: "bottom-right",
    4: "left",
    6: "right",
    7: "top-left",
    8: "top",
    9: "top-right",
}
# Below this zoom the text is far larger than the place, so only above/below is used and the
# name stays centred on it.
ANCHOR_ZOOM = 12
NAME_GAP = 0.05  # em between the point and the text, so a pair clears the collision padding


def _scaled(value: float, floor: float = 0) -> list:
    """A length in raster pixels as a zoom expression."""
    out: list = ["interpolate", ["linear"], ["zoom"]]
    for zoom, scale in WIDTH_SCALE:
        out += [zoom, round(max(value * scale, floor), 2)]
    return out


# Fill patterns of the raster map, drawn here and written as a MapLibre sprite sheet:
# (width, height, colour, how). `line` is one horizontal line per tile, `blots` irregular spots
# covering a quarter of the area, and a number is the radius of scattered stones.
PATTERNS: dict[str, tuple[int, int, str, str | float]] = {
    "marsh": (16, 5, "#D06A08", "line"),
    "marsh-wet": (16, 4, "#00A6FF", "line"),
    "thicket": (64, 64, "#B6E7A5", "blots"),
    "boulders": (24, 24, "#7F7F7F", 0.9),
}
STONES = ((4, 5), (14, 3), (20, 12), (8, 15), (15, 20))
# Waves (cycles per tile in x and y, phase) whose sum makes the blots; whole cycles tile seamlessly.
WAVES = ((3, 5, 0.4), (-5, 4, 2.1), (7, 2, 4.4), (-2, 8, 1.3), (6, -7, 5.2), (9, 5, 3.0))
BLOT_LEVEL = 1.15  # sum of the waves above which a point is inside a blot


def _pattern_rgba(name: str, ratio: int) -> tuple[int, int, bytes]:
    """Pixels of a pattern at a pixel ratio, antialiased by 4 x 4 samples."""
    w, h, colour, how = PATTERNS[name]

    def inside(x: float, y: float) -> bool:
        if how == "line":
            return y < 1
        if how == "blots":
            turn = 2 * math.pi
            waves = (math.sin(turn * (a * x / w + b * y / h) + p) for a, b, p in WAVES)
            return sum(waves) > BLOT_LEVEL
        return any((x - a) ** 2 + (y - b) ** 2 <= how**2 for a, b in STONES)

    rgb, out = bytes.fromhex(colour[1:]), bytearray()
    for y in range(h * ratio):
        for x in range(w * ratio):
            hits = sum(
                inside((x + (i % 4 + 0.5) / 4) / ratio, (y + (i // 4 + 0.5) / 4) / ratio)
                for i in range(16)
            )
            out += rgb + bytes([round(hits * 255 / 16)])
    return w * ratio, h * ratio, bytes(out)


def sprite_sheet(ratio: int) -> tuple[int, int, bytes, dict]:
    """All patterns under each other: width, height, RGBA pixels and the MapLibre index."""
    images = {name: _pattern_rgba(name, ratio) for name in PATTERNS}
    width = max(w for w, _, _ in images.values())
    pixels, index, top = bytearray(), {}, 0
    for name, (w, h, data) in images.items():
        index[name] = {"x": 0, "y": top, "width": w, "height": h, "pixelRatio": ratio}
        for y in range(h):
            pixels += data[y * w * 4 : (y + 1) * w * 4] + bytes((width - w) * 4)
        top += h
    return width, top, bytes(pixels), index


def png(width: int, height: int, rgba: bytes) -> bytes:
    """A minimal RGBA PNG."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    rows = b"".join(b"\0" + rgba[y * width * 4 : (y + 1) * width * 4] for y in range(height))
    head = struct.pack(">2I5B", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def write_sprites(dest: Path) -> list[Path]:
    """Write `sprite.png`/`.json` and the `@2x` pair; MapLibre picks by screen density."""
    out = []
    for ratio, suffix in ((1, ""), (2, "@2x")):
        width, height, rgba, index = sprite_sheet(ratio)
        image, meta = dest / f"{SPRITE}{suffix}.png", dest / f"{SPRITE}{suffix}.json"
        image.write_bytes(png(width, height, rgba))
        meta.write_text(json.dumps(index, indent=1) + "\n", encoding="utf-8")
        out += [image, meta]
    return out


def _web_types(rules: list[Rule]) -> dict[tuple[str, str, str], int]:
    """(tile layer, kind, Garmin type) → lowest zoom of any web row, in mapping.csv order."""
    out: dict[tuple[str, str, str], int] = {}
    for r in rules:
        if web := _web_kind(r):
            layer, zoom, _ = zooms(r)
            key = (layer, *web)
            out[key] = min(out.get(key, zoom), zoom)
    return out


def _filter(geometry: str, look: Look) -> list:
    out = ["all", ["==", ["geometry-type"], geometry], ["==", ["get", "type"], look.type]]
    return [*out, ["==", ["get", "t"], look.t]] if look.t else out


def _look_layer(look: Look, layer: str, min_zoom: int, id_: str) -> dict:
    """The MapLibre layer of one row of `web.csv`."""
    polygon = look.kind != "line"
    out: dict = {
        "id": id_,
        "type": "fill" if look.kind == "fill" else "line",
        "source": SOURCE,
        "source-layer": layer,
        "minzoom": min_zoom,
        "filter": _filter("Polygon" if polygon else "LineString", look),
    }
    if look.name:
        out["metadata"] = {"name": look.name}
    opacity = float(look.opacity or 1)
    if look.kind == "fill":
        paint: dict = {"fill-antialias": False}
        paint |= {"fill-pattern": look.pattern} if look.pattern else {"fill-color": look.colour}
        if opacity < 1:
            paint["fill-opacity"] = opacity
        return {**out, "paint": paint}
    width = float(look.width)
    out["layout"] = {"line-cap": look.cap or "round", "line-join": "round"}
    paint = {"line-color": look.colour, "line-width": _scaled(width, MIN_WIDTH)}
    if opacity < 1:
        paint["line-opacity"] = opacity
        out["layout"]["line-cap"] = look.cap or "butt"  # round caps overlap and show as spots
    if look.dash:  # in line widths, so dashes scale with the symbol
        paint["line-dasharray"] = [round(float(v) / width, 2) for v in look.dash.split()]
    if look.offset:
        paint["line-offset"] = _scaled(float(look.offset))
    if look.gap:
        paint["line-gap-width"] = _scaled(float(look.gap))
    return {**out, "paint": paint}


def _name_position() -> dict:
    """Layout that puts a name where `textlage` (`pos`) says, for `places` symbol layers."""
    pos = ["get", "pos"]
    above, below = [1, 2, 3], [7, 8, 9]
    full: list = ["match", pos]
    for key, anchor in ANCHORS.items():
        full += [key, anchor]
    return {
        "text-anchor": [
            "step",
            ["zoom"],
            ["match", pos, above, "bottom", below, "top", "center"],
            ANCHOR_ZOOM,
            [*full, "center"],
        ],
        "text-offset": [
            "match",
            pos,
            above,
            ["literal", [0, -NAME_GAP]],
            below,
            ["literal", [0, NAME_GAP]],
            ["literal", [0, 0]],
        ],
        "text-justify": "auto",
    }


def _text_size() -> list:
    base, step = TEXT_SIZE
    size = ["+", base, ["*", step, ["coalesce", ["get", "size"], 2]]]
    out: list = ["interpolate", ["linear"], ["zoom"]]
    for zoom, scale in TEXT_SCALE:
        out += [zoom, ["max", 10, ["*", scale, size]]]
    return out


def style(rules: list[Rule], looks: list[Look], name: str, url: str = TILES_URL) -> dict:
    """MapLibre GL style for `vector.pmtiles`: what the tiles hold, drawn as `web.csv` says."""
    types = _web_types(rules)
    kind_of = {"fill": "polygon", "outline": "polygon", "line": "line"}
    layers: list[dict] = [
        {"id": "background", "type": "background", "paint": {"background-color": STYLE_BACKGROUND}}
    ]
    drawn: set[tuple[str, str, str]] = set()
    ids: set[str] = set()
    for kinds in (("fill",), ("outline", "line")):
        for look in (x for x in looks if x.kind in kinds):
            keys = [k for k in types if k[1:] == (kind_of[look.kind], look.type)]
            if not keys:
                raise ValueError(f"web.csv: {look.kind} {look.type} is not in the tiles")
            for key in keys:
                base = "-".join(x for x in (key[0], look.type, look.t) if x)
                if look.kind == "outline":
                    base += "-outline"
                id_, n = base, 2
                while id_ in ids:
                    id_, n = f"{base}-{n}", n + 1
                ids.add(id_)
                drawn.add(key)
                layers.append(_look_layer(look, key[0], types[key], id_))
    if missing := sorted(k for k in types if k[1] != "point" and k not in drawn):
        raise ValueError(f"web.csv has no look for {missing}")
    if key := next((k for k in types if k[2] == CONTOUR_LABELS), None):
        layers.append(
            {
                "id": "contours-label",
                "type": "symbol",
                "source": SOURCE,
                "source-layer": key[0],
                "minzoom": types[key],
                "filter": ["==", ["get", "type"], CONTOUR_LABELS],
                "layout": {
                    "text-field": ["get", "ele"],
                    "text-font": FONT,
                    "text-size": CONTOUR_TEXT_SIZE,
                    # `textriktning` is the direction of the top of the figures, counter-clockwise
                    # from east; MapLibre turns the text clockwise from its upright position.
                    "text-rotate": ["-", 90, ["coalesce", ["get", "rot"], 90]],
                    "text-rotation-alignment": "map",
                    "text-padding": 0,
                },
                "paint": {
                    "text-color": CONTOUR_COLOUR,
                    "text-halo-color": "rgba(255, 255, 255, 0.7)",
                    "text-halo-width": 1.5,
                },
            }
        )
    if "roads" in {k[0] for k in types}:
        layers.append(
            {
                "id": "roads-label",
                "type": "symbol",
                "source": SOURCE,
                "source-layer": "roads",
                "minzoom": 13,
                "filter": ["has", "name"],
                "layout": {
                    "symbol-placement": "line",
                    "text-field": ["get", "name"],
                    "text-font": FONT,
                    "text-size": 11,
                },
                "paint": {
                    "text-color": "#000000",
                    "text-halo-color": HALO_COLOUR,
                    "text-halo-width": 1.5,
                },
            }
        )
    # Places: the biggest names first, so they win label collisions.
    category = ["coalesce", ["get", "class"], ""]
    colours: list = ["match", category]
    for key, colour in TEXT_COLOURS.items():
        colours += [key, colour]
    for layer, kind, type_ in sorted(
        k for k in types if k[1] == "point" and k[2] != CONTOUR_LABELS
    ):
        font = (
            FONT_BOLD
            if type_ in ("0x0400", "0x0800")
            else ["match", category, UPRIGHT, ["literal", FONT], ["literal", FONT_ITALIC]]
        )
        layers.append(
            {
                "id": f"{layer}-{type_}",
                "type": "symbol",
                "source": SOURCE,
                "source-layer": layer,
                "minzoom": types[(layer, kind, type_)],
                "filter": [
                    "all",
                    ["==", ["geometry-type"], "Point"],
                    ["==", ["get", "type"], type_],
                ],
                "layout": {
                    "text-field": ["get", "name"],
                    "text-font": font,
                    "text-size": _text_size(),
                    "text-max-width": 8,
                    "text-padding": 0,  # the raster map sets names close, and pairs must fit
                    **_name_position(),
                    "symbol-sort-key": ["-", 0, ["coalesce", ["get", "size"], 0]],
                },
                "paint": {
                    "text-color": [*colours, TEXT_COLOUR],
                    "text-halo-color": HALO_COLOUR,
                    "text-halo-width": 1,
                },
            }
        )
    return {
        "version": 8,
        "name": f"Allemanskartan {name}",
        "metadata": {"generator": "allemanskartan style generate (mapping.csv, web.csv)"},
        "sprite": SPRITE,
        "glyphs": GLYPHS,
        "sources": {
            SOURCE: {"type": "vector", "url": url, "attribution": ATTRIBUTION},
        },
        "layers": layers,
    }


def render_style(rules: list[Rule], looks: list[Look], name: str) -> str:
    """The style as JSON. JSON has no comments, so the generated-file note is in metadata."""
    return json.dumps(style(rules, looks, name), ensure_ascii=False, indent=1) + "\n"


def generate(style_dir: Path) -> list[Path]:
    """Write the committed web files of a style; none when no row has a `web` value."""
    rules = load(style_dir / "mapping.csv")
    if not any(r.web for r in rules):
        return []
    schema_file = style_dir / SCHEMA_FILE
    schema_file.write_text(render_schema(rules, style_dir.name), encoding="utf-8")
    style_file = style_dir / STYLE_FILE
    looks = load_look(style_dir / LOOK_FILE)
    style_file.write_text(render_style(rules, looks, style_dir.name), encoding="utf-8")
    return [schema_file, style_file, *write_sprites(style_dir)]


def bounds_wgs84(bboxes: list[tuple[float, float, float, float]]) -> tuple[float, ...]:
    """Union of SWEREF 99 TM boxes as lon/lat bounds for Planetiler, rounded outwards."""
    import math

    from pyproj import Transformer

    to_wgs84 = Transformer.from_crs(3006, 4326, always_xy=True)
    boxes = [to_wgs84.transform_bounds(*b) for b in bboxes]
    return (
        math.floor(min(b[0] for b in boxes) * 1e5) / 1e5,
        math.floor(min(b[1] for b in boxes) * 1e5) / 1e5,
        math.ceil(max(b[2] for b in boxes) * 1e5) / 1e5,
        math.ceil(max(b[3] for b in boxes) * 1e5) / 1e5,
    )


def merge_pbf(inputs: list[Path], out: Path) -> Path:
    """Merge the theme PBFs into one file: Planetiler reads a single OSM input.

    The themes use disjoint id ranges (docs/tag-schema.md), so nothing collides.
    """
    import osmium

    reader = osmium.MergeInputReader()
    for path in inputs:
        reader.add_file(str(path))
    writer = osmium.SimpleWriter(str(out), overwrite=True)
    try:
        reader.apply(writer, simplify=True)
    finally:
        writer.close()
    return out


def build_schema(style_dir: Path, osm: Path, out: Path) -> Path:
    """Write the schema for one build: the generated layers plus this build's OSM input."""
    data = schema(load(style_dir / "mapping.csv"), style_dir.name)
    data["sources"] = {"lm": {"type": "osm", "local_path": str(osm.resolve())}}
    out.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return out


def pmtiles_info(path: Path) -> dict:
    """Header and metadata of a PMTiles v3 archive (spec: github.com/protomaps/PMTiles)."""
    import gzip
    import struct

    with path.open("rb") as f:
        head = f.read(127)
        if head[:7] != b"PMTiles" or head[7] != 3:
            raise ValueError(f"{path}: not a PMTiles v3 archive")
        offsets = struct.unpack("<11Q", head[8:96])
        clustered, internal, tile_comp, tile_type, min_zoom, max_zoom = head[96:102]
        bounds = [v / 1e7 for v in struct.unpack("<4i", head[102:118])]
        f.seek(offsets[2])
        meta = f.read(offsets[3])
    if internal == 2:
        meta = gzip.decompress(meta)
    return {
        "tile_type": {1: "mvt", 2: "png", 3: "jpeg", 4: "webp", 5: "avif"}.get(tile_type, "?"),
        "min_zoom": min_zoom,
        "max_zoom": max_zoom,
        "bounds": bounds,
        "addressed_tiles": offsets[8],
        "clustered": bool(clustered),
        "metadata": json.loads(meta),
    }
