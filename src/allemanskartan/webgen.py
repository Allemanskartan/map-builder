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

Every feature carries `type`, the Garmin type of its row. The TYP draws by type, so the
MapLibre style can draw by it too.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .stylegen import HEADER, ROADS, Rule, load, typ_rules

MAX_ZOOM = 14
SCHEMA_FILE = "planetiler.yml"
STYLE_FILE = "maplibre.json"
SOURCE = "allemanskartan"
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


def _attributes(rule: Rule, layer: str = "") -> list[dict]:
    attrs = [{"key": "type", "value": rule.type}]
    if layer == "landcover":
        return attrs  # the style draws no land-cover names
    if rule.kind == "point":
        attrs += [
            {"key": "name", "tag_value": "name"},
            {"key": "size", "tag_value": "lm:textstorleksklass", "type": "integer"},
            {"key": "pos", "tag_value": "lm:textlage", "type": "integer"},
        ]
    elif rule.kind == "line":
        attrs += [
            {"key": "name", "coalesce": [{"tag_value": "name"}, {"tag_value": "lm:gatunamn_nvdb"}]},
            {"key": "ref", "tag_value": "ref"},
        ]
    else:
        attrs.append({"key": "name", "tag_value": "name"})
    return attrs


def schema(rules: list[Rule], name: str) -> dict:
    """The Planetiler custom-map schema, without `sources` (they are set per build)."""
    layers: dict[str, list] = {}
    for i, rule in enumerate(rules):
        if not rule.web or rule.kind == "drop":
            continue
        layer, min_zoom, max_zoom = zooms(rule)
        feature = {
            "geometry": GEOMETRY[rule.kind],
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


# MapLibre style (#146). The look comes from the TYP rule of each type, the one the device
# draws (`typ_rules`), so both show the same colours. A TYP pixel on the Montana 700 is about
# 0.13 mm, a CSS pixel about 0.26 mm: a line is drawn at half its TYP width at zoom 14 and
# thinner further out, but never under half a pixel.
STYLE_BACKGROUND = "#FFFFEA"  # Öppen mark: land without a land-cover polygon
TEXT_COLOUR = "#1A1A1A"
HALO_COLOUR = "#FFFFFF"
# Inter, the website's UI font (allemanskartan.se design system); the website serves the
# glyph PBFs next to the style, so the URL is relative.
FONT = ["Inter Regular"]
FONT_BOLD = ["Inter SemiBold"]
GLYPHS = "glyphs/{fontstack}/{range}.pbf"
PATTERN_OPACITY = 0.35
MIN_WIDTH = 1.25  # px at zoom 14: thinner dashed paths vanish on a screen
DASH = {"dash": [3, 2], "dash-long": [6, 2], "dot": [1, 2]}
# Label size (px) per city type; the device picks the size by type too.
PLACE_SIZE = {"0x0400": 18, "0x0800": 15, "0x0a00": 13, "0x0c00": 11}
PLACE_SIZE_DEFAULT = 11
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
NAME_GAP = 0.2  # em between the point and the text, so a pair clears MapLibre's collision padding
# Line layers bottom to top; protected and restricted areas are drawn as outlines, not fills.
LINE_ORDER = {"water": 0, "boundaries": 1, "paths": 2, "roads": 3}
OUTLINED = {"boundaries"}


def _width(typ_width: str, min_zoom: int, casing: bool = False) -> list:
    """Line width: half the TYP width at zoom 14, growing past it as the map overzooms."""
    w = max(int(typ_width or 1) / 2, MIN_WIDTH)
    extra = (1.5, 1.5, 3) if casing else (0, 0, 0)
    stops = [(min_zoom, max(w / 4, 0.5)), (14, w), (18, w * 4)]
    out: list = ["interpolate", ["exponential", 1.5], ["zoom"]]
    for (zoom, width), add in zip(stops, extra, strict=True):
        out += [zoom, round(width + add, 2)]
    return out


def _web_types(rules: list[Rule]) -> dict[tuple[str, str, str], int]:
    """(tile layer, kind, Garmin type) → lowest zoom of any web row, in mapping.csv order."""
    out: dict[tuple[str, str, str], int] = {}
    for r in rules:
        if r.web and r.kind != "drop":
            layer, zoom, _ = zooms(r)
            key = (layer, r.kind, r.type)
            out[key] = min(out.get(key, zoom), zoom)
    return out


def _filter(kind: str, type_: str) -> list:
    geometry = {"polygon": "Polygon", "line": "LineString", "point": "Point"}[kind]
    return ["all", ["==", ["geometry-type"], geometry], ["==", ["get", "type"], type_]]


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


def style(rules: list[Rule], name: str, url: str = "pmtiles://vector.pmtiles") -> dict:
    """MapLibre GL style for `vector.pmtiles`, from the same rows as the schema and the TYP."""
    look = typ_rules(rules)
    types = _web_types(rules)
    layers: list[dict] = [
        {"id": "background", "type": "background", "paint": {"background-color": STYLE_BACKGROUND}}
    ]
    polygons = sorted(
        (k for k in types if k[1] == "polygon" and k[0] not in OUTLINED),
        key=lambda k: int(look[k[1:]].order or 0),
    )
    for layer, kind, type_ in polygons:
        r = look[(kind, type_)]
        layers.append(
            {
                "id": f"{layer}-{type_}",
                "type": "fill",
                "source": SOURCE,
                "source-layer": layer,
                "minzoom": types[(layer, kind, type_)],
                "filter": _filter(kind, type_),
                "paint": {
                    "fill-color": r.colour,
                    "fill-antialias": False,
                    # Patterns (stripes, dots, hatching) wait for sprites: a translucent fill
                    # keeps a wetland or facility from hiding what lies under it.
                    **({} if r.pattern in ("", "solid") else {"fill-opacity": PATTERN_OPACITY}),
                },
            }
        )
    for layer, kind, type_ in sorted(k for k in types if k[1] == "polygon" and k[0] in OUTLINED):
        r = look[(kind, type_)]
        min_zoom = types[(layer, kind, type_)]
        layers.append(
            {
                "id": f"{layer}-{type_}-outline",
                "type": "line",
                "source": SOURCE,
                "source-layer": layer,
                "minzoom": min_zoom,
                "filter": _filter(kind, type_),
                "layout": {"line-join": "round"},
                "paint": {
                    "line-color": r.colour,
                    "line-width": _width("3", min_zoom),
                    "line-dasharray": DASH["dash-long"],
                },
            }
        )
    # Lines: water, boundaries, paths, then roads from the lowest road class up, so main
    # roads lie on top; every casing (colour2) below every line fill.
    lines = sorted(
        (k for k in types if k[1] == "line"),
        key=lambda k: (LINE_ORDER.get(k[0], 1), ROADS.get(k[2], (0, 0))[0], k[2]),
    )
    for casing in (True, False):
        for layer, kind, type_ in lines:
            r = look[(kind, type_)]
            if casing and not r.colour2:
                continue
            min_zoom = types[(layer, kind, type_)]
            paint = {
                "line-color": r.colour2 if casing else r.colour,
                "line-width": _width(r.width, min_zoom, casing),
            }
            if not casing and r.pattern in DASH:
                paint["line-dasharray"] = DASH[r.pattern]
            layers.append(
                {
                    "id": f"{layer}-{type_}" + ("-casing" if casing else ""),
                    "type": "line",
                    "source": SOURCE,
                    "source-layer": layer,
                    "minzoom": min_zoom,
                    "filter": _filter(kind, type_),
                    "layout": {"line-cap": "round", "line-join": "round"},
                    "paint": paint,
                }
            )
    if "roads" in {k[0] for k in lines}:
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
                    "text-color": TEXT_COLOUR,
                    "text-halo-color": HALO_COLOUR,
                    "text-halo-width": 1.5,
                },
            }
        )
    # Places: the biggest names first, so they win label collisions.
    points = sorted(
        (k for k in types if k[1] == "point"),
        key=lambda k: -PLACE_SIZE.get(k[2], PLACE_SIZE_DEFAULT),
    )
    for layer, kind, type_ in points:
        layers.append(
            {
                "id": f"{layer}-{type_}",
                "type": "symbol",
                "source": SOURCE,
                "source-layer": layer,
                "minzoom": types[(layer, kind, type_)],
                "filter": _filter(kind, type_),
                "layout": {
                    "text-field": ["get", "name"],
                    "text-font": FONT_BOLD if type_ in ("0x0400", "0x0800") else FONT,
                    "text-size": PLACE_SIZE.get(type_, PLACE_SIZE_DEFAULT),
                    "text-max-width": 8,
                    **_name_position(),
                    "symbol-sort-key": ["-", 0, ["coalesce", ["get", "size"], 0]],
                },
                "paint": {
                    "text-color": TEXT_COLOUR,
                    "text-halo-color": HALO_COLOUR,
                    "text-halo-width": 1.5,
                },
            }
        )
    return {
        "version": 8,
        "name": f"Allemanskartan {name}",
        "metadata": {"generator": "allemanskartan style generate (mapping.csv)"},
        "glyphs": GLYPHS,
        "sources": {
            SOURCE: {"type": "vector", "url": url, "attribution": ATTRIBUTION},
        },
        "layers": layers,
    }


def render_style(rules: list[Rule], name: str) -> str:
    """The style as JSON. JSON has no comments, so the generated-file note is in metadata."""
    return json.dumps(style(rules, name), ensure_ascii=False, indent=1) + "\n"


def generate(style_dir: Path) -> list[Path]:
    """Write the committed web files of a style; none when no row has a `web` value."""
    rules = load(style_dir / "mapping.csv")
    if not any(r.web for r in rules):
        return []
    schema_file = style_dir / SCHEMA_FILE
    schema_file.write_text(render_schema(rules, style_dir.name), encoding="utf-8")
    style_file = style_dir / STYLE_FILE
    style_file.write_text(render_style(rules, style_dir.name), encoding="utf-8")
    return [schema_file, style_file]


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
