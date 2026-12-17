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

The dark web map (`maplibre-night.json`) is not a second style: it lists, per layer, the paint
colours that differ, taken from the day colours with the Garmin map's `stylegen.night`, and names
the dark sprite sheet. A site applies it over the day style.
"""

from __future__ import annotations

import colorsys
import csv
import itertools
import json
import math
import re
import shutil
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path

from .convert import ID_STRIDE
from .overview import SMALL_SCALE, TOWNS
from .stylegen import HEADER, Rule, load, night
from .websymbols import NIGHT, PATTERNS, SPRITE, SYMBOLS, write_sprites

MAX_ZOOM = 14
SCHEMA_FILE = "planetiler.yml"
STYLE_FILE = "maplibre.json"
NIGHT_FILE = "maplibre-night.json"
LOOK_FILE = "web.csv"
TILES_URL = "pmtiles://vector.pmtiles"
SOURCE = "allemanskartan"
CONTOUR_LABELS = "hojdkurvstext"
LINE_NAME_ZOOM = 13  # street names
TEXT_POINTS = ("textpunkt", TOWNS, f"textpunkt{SMALL_SCALE}")
ROAD_NUMBERS_BEFORE = "0x0a00"  # Bebyggelse stor
TEXT_LAYER = "places"  # the tile layer of the names
TEXT_LINES = "textlinje"
HEIGHTS = ("hojdpunkt", "hojdpunkt250")
LINE_NAMES = "line_names"  # the tile layer of the names along a line
# The tag written as `t`, the value that tells objects of one Garmin type apart in `web.csv`,
# where it is not the objekttypnr.
T_TAGS = {
    "hojdlinje": "lm:i_glaciar",
    "hojdlinje250": "lm:i_glaciar",
    "anlaggningsomradespunkt": "lm:andamal",
}
# More that the raster map draws differently within a type: `web.csv` can ask for these attributes.
TRAILS = ("1846", "1847", "1848")  # Vandringsled, Vandrings- och vinterled, Vinterled
TRAIL_ATTRIBUTES = {
    "skoter": "lm:skoterkorning_tillaten",
    "side": "lm:alternativt_maner",  # Ja: the trail follows a road and is drawn beside it
    "rusk": "lm:ruskmarkering",  # Ja: marked with brushwood over a lake
}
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

# A name along a line is drawn once, in the tile that has the middle of the line, and follows the
# line as far as that tile knows it. The tiles therefore hold the lines whole: this far outside
# the edge, enough for a line of two tile widths at zoom 14 (2.4 km at 60° N).
LINE_NAME_BUFFER = 256  # px


# Polygons are cut this far outside the tile, and the cut gets an outline too. The widest band
# inside an edge (Civilt skjutfält, 16.5 px) must not reach into the tile.
BOUNDARY_BUFFER = 10  # px of 256


def _web_kind(rule: Rule) -> tuple[str, str] | None:
    """Geometry and type of a rule in the tiles, or None if the web does not have it.

    A `drop` row with a `web` value is an object that only the web draws. Its type is the one whose
    look it shares, or the Lantmäteriet layer if it has a look of its own (the contour labels).
    """
    if not rule.web:
        return None
    if "outline" in rule.options.split():
        return ("polygon", rule.type)  # a side of the edge can only be told on a polygon
    if rule.kind != "drop":
        return (rule.kind, rule.type)
    if rule.layer.startswith(("mark", "sankmark")):
        return ("polygon", rule.type)
    if rule.layer in (*TEXT_POINTS, *HEIGHTS, CONTOUR_LABELS):
        return ("point", rule.type or rule.layer)
    return ("line", rule.type)


def _t_attribute(rule: Rule) -> dict:
    if tag := T_TAGS.get(rule.layer):
        return {"key": "t", "tag_value": tag}
    return {"key": "t", "value": rule.t} if rule.t else {"key": "t", "tag_value": "lm:t"}


def _attributes(rule: Rule, layer: str = "") -> list[dict]:
    if rule.layer == CONTOUR_LABELS:
        return [
            {"key": "type", "value": rule.layer},
            {"key": "ele", "tag_value": "lm:karttext"},
            {"key": "rot", "tag_value": "lm:textriktning", "type": "double"},
        ]
    kind, type_ = _web_kind(rule) or (rule.kind, rule.type)
    attrs = [{"key": "type", "value": type_}]
    text = [
        {"key": "size", "tag_value": "lm:textstorleksklass", "type": "integer"},
        {"key": "pos", "tag_value": "lm:textlage", "type": "integer"},
        {"key": "class", "tag_value": "lm:textkategori"},
    ]
    if rule.layer == TEXT_LINES:
        # The text as printed: a name in several parts has a line for each part.
        return [*attrs, {"key": "name", "tag_value": "lm:karttext"}, *text]
    if layer == "landcover":
        return attrs  # the style draws no land-cover names
    if kind == "point" and rule.layer not in TEXT_POINTS:
        attrs += [_t_attribute(rule), {"key": "rot", "tag_value": "lm:rotation", "type": "integer"}]
        if rule.layer in HEIGHTS:
            attrs.append({"key": "ele", "tag_value": "ele"})
    elif rule.layer in TEXT_POINTS:
        attrs += [
            {"key": "name", "tag_value": "name"},
            *text,
            {"key": "rot", "tag_value": "lm:textriktning", "type": "double"},
        ]
    elif kind == "line":
        attrs += [
            {
                "key": "name",
                "coalesce": [{"tag_value": "name"}, {"tag_value": "lm:gatunamn_nvdb"}],
                # Without names, roads join into longer lines, with room for the road number.
                "min_zoom": LINE_NAME_ZOOM,
            },
            {"key": "ref", "tag_value": "ref"},
        ]
        # The web look can differ within a Garmin type (Huvudgata and Landsväg liten are both 0x04).
        attrs.append(_t_attribute(rule))
        if rule.layer == "ovrig_vag" and rule.t in TRAILS:
            attrs += [{"key": k, "tag_value": tag} for k, tag in TRAIL_ATTRIBUTES.items()]
    else:
        attrs.append({"key": "name", "tag_value": "name"})
        if layer == "boundaries":  # the raster has one look per kind of restriction
            attrs.append(_t_attribute(rule))
    return attrs


def _line_handling(layer: str, features: list[dict]) -> dict:
    if layer == LINE_NAMES:
        return {"buffer": LINE_NAME_BUFFER}
    buffer = {"buffer": BOUNDARY_BUFFER} if layer == "boundaries" else {}
    if any(f["geometry"] == "line" for f in features):
        return {"tile_post_process": MERGE_LINES, **buffer}
    return {}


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
                if max_zoom < MAX_ZOOM and web[0] == "polygon"
                else {}
            ),
            **({"min_size": LINE_MIN_SIZE} if web[0] == "line" else {}),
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
                **_line_handling(layer, features),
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
# Trails and the bands along boundaries are measured for a map full of detail. Below zoom 12 they
# would cover the little there is, so they are thinner (#168).
# So is Landsväg liten, which would hide the main roads.
THIN_LAYERS = ("boundaries", "paths")
THIN_ROADS = ("1805",)
THIN_SCALE = ((6, 0.2), (8, 0.2), (10, 0.3), (12, 0.75), (13, 1), (15, 1.15), (18, 2.5))
MIN_WIDTH = 0.5  # px
# Zoomed in, road bands follow Karta 1:10 000 (#155), the colours and symbols staying those of
# 1:50 000 so that the legend holds at every zoom. Its pixel (1 m) is one CSS pixel at about zoom
# 15.25 at 60° N, where a band has its `width10k`. Further in, it grows by √2 per zoom, half as
# fast as the ground: at true width it would cover the trails drawn beside the road.
# Karta 1:10 000 draws streets wider than main roads; here no road is narrower than one that is
# narrower in 1:50 000, so the order of the legend holds (#155).
ROAD_ZOOM = 15.25
ROAD_FROM = 14  # the last zoom with the 1:50 000 width
ROAD_GROWTH = math.sqrt(2)
# A trail beside a road (side=Ja) is drawn at an offset measured from a road of this width; it
# moves out by half of what that road gains, so its distance to the edge stays.
SIDE_ROAD = ("5.5", "10")  # Landsväg liten: width, width10k
HALO_COLOUR = "#FFFFFF"
# Inter, the website's UI font (allemanskartan.se design system); the website serves the
# glyph PBFs next to the style, so the URL is relative.
FONT = ["Inter Regular"]
FONT_BOLD = ["Inter SemiBold"]
FONT_ITALIC = ["Inter Italic"]
GLYPHS = "glyphs/{fontstack}/{range}.pbf"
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

# MapLibre spaces symbols along a line per tile zoom, so the distance doubles up to the next whole
# zoom. Starting at 3/4 keeps it near the raster's in between.
TILE_SPACING = 0.75

KINDS = ("fill", "outline", "line", "along", "icon")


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
    zoom: str = ""
    width10k: str = ""


_TEST = re.compile(r"(\w+)(!?=)(.+)")


def _tests(t: str) -> list[tuple[str, str, list[str]]]:
    """The `t` column as (attribute, operator, values): `5606|5607` or `side!=Ja&skoter=Ja`."""
    if not t:
        return []
    if "=" not in t:
        return [("t", "=", t.split("|"))]
    out = []
    for part in t.split("&"):
        m = _TEST.fullmatch(part)
        if not m or m[1] not in TRAIL_ATTRIBUTES:
            raise ValueError(f"bad test {part!r} in t")
        out.append((m[1], m[2], m[3].split("|")))
    return out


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
        if look.pattern and look.pattern not in (
            SYMBOLS if look.kind in ("along", "icon") else PATTERNS
        ):
            raise ValueError(f"{where}: unknown pattern {look.pattern!r}")
        if bool(look.colour) == bool(look.pattern):
            raise ValueError(f"{where}: needs a colour or a pattern")
        if look.kind == "along" and not look.dash:
            raise ValueError(f"{where}: needs a spacing in dash")
        if (look.kind in ("fill", "along", "icon")) == bool(look.width):
            raise ValueError(f"{where}: strokes need a width, fills have none")
        if look.kind == "icon" and set(look.t) & set("=|"):
            raise ValueError(f"{where}: an icon takes one value in t")
        _tests(look.t)
        if look.zoom and not re.fullmatch(r"\d+-\d+", look.zoom):
            raise ValueError(f"{where}: zoom must be min-max")
        if look.width10k and (look.kind != "line" or look.dash or look.offset or look.gap):
            raise ValueError(f"{where}: width10k is for solid lines")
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


def _scaled(value: float, floor: float = -math.inf, scales=WIDTH_SCALE) -> list:
    """A length in raster pixels as a zoom expression."""
    out: list = ["interpolate", ["linear"], ["zoom"]]
    for zoom, scale in scales:
        out += [zoom, round(max(value * scale, floor), 2)]
    return out


def _road_width(width: float, width10k: float, scales=WIDTH_SCALE) -> list:
    """A road band: the 1:50 000 width up to ROAD_FROM, then towards the 1:10 000 width."""
    low = _scaled(width, MIN_WIDTH, scales)
    stops = [(z, v) for z, v in zip(low[3::2], low[4::2], strict=True) if z < ROAD_FROM]
    at_from = width * _interpolate(scales, ROAD_FROM)
    stops.append((ROAD_FROM, round(max(at_from, MIN_WIDTH), 2)))
    last = scales[-1][0]
    for zoom in (ROAD_ZOOM, *range(math.ceil(ROAD_ZOOM), last + 1)):
        stops.append((zoom, round(width10k * ROAD_GROWTH ** (zoom - ROAD_ZOOM), 2)))
    out: list = ["interpolate", ["linear"], ["zoom"]]
    for zoom, value in stops:
        out += [zoom, value]
    return out


def _at(expression: list, zoom: float) -> float:
    """The value of a linear `interpolate` expression at a zoom."""
    stops = list(zip(expression[3::2], expression[4::2], strict=True))
    if zoom <= stops[0][0]:
        return stops[0][1]
    for (z0, v0), (z1, v1) in itertools.pairwise(stops):
        if z0 <= zoom <= z1:
            return v0 + (v1 - v0) * (zoom - z0) / (z1 - z0)
    return stops[-1][1]


def _side_offset(offset: float, scales) -> list:
    """The offset of a trail beside a road, moved out as far as the road band grows."""
    width, width10k = (float(v) for v in SIDE_ROAD)
    road, plain = _road_width(width, width10k), _scaled(width)
    own = _scaled(offset, scales=scales)
    zooms = sorted({*own[3::2], *road[3::2]})
    out: list = ["interpolate", ["linear"], ["zoom"]]
    for zoom in zooms:
        extra = max(0.0, (_at(road, zoom) - _at(plain, zoom)) / 2)
        out += [zoom, round(_at(own, zoom) + math.copysign(extra, offset), 2)]
    return out


def _keep_road_order(looks: list[Look]) -> list[Look]:
    """Raise `width10k` of each named band to the widest one of the bands narrower in 1:50 000."""
    bands = sorted((x for x in looks if x.width10k and x.name), key=lambda x: float(x.width))
    floor, raised = 0.0, {}
    for look in bands:
        floor = max(floor, float(look.width10k))
        raised[id(look)] = replace(look, width10k=f"{floor:g}")
    return [raised.get(id(x), x) for x in looks]


def _interpolate(scales, zoom: float) -> float:
    """The scale factor at a zoom between the stops."""
    for (z0, v0), (z1, v1) in itertools.pairwise(scales):
        if z0 <= zoom <= z1:
            return v0 + (v1 - v0) * (zoom - z0) / (z1 - z0)
    raise ValueError(f"zoom {zoom} outside the scale")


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
    for key, operator, values in _tests(look.t):
        if len(values) == 1:
            test: list = ["==", ["get", key], values[0]]
        else:
            test = ["in", ["get", key], ["literal", values]]
        out.append(test if operator == "=" else ["!", test])
    return out


def _icon_layer(looks: list[Look], layer: str, min_zoom: int) -> dict:
    """One MapLibre layer for all point symbols of a tile layer, drawn in the order of `looks`.

    Like in the raster map, symbols never give way to each other or to names.
    """

    def pick(value) -> list:
        """A `match` on type, and on `t` where a type has several symbols."""
        by_type: dict[str, list[tuple[str, object]]] = {}
        for i, look in enumerate(looks):
            by_type.setdefault(look.type, []).append((look.t, value(i, look)))
        none = value(0, None)
        out: list = ["match", ["get", "type"]]
        for type_, cases in by_type.items():
            rest = next((v for t, v in cases if not t), none)
            named = [x for t, v in cases if t for x in (t, v)]
            out += [type_, ["match", ["get", "t"], *named, rest] if named else rest]
        return [*out, none]

    return {
        "id": f"{layer}-icon",
        "type": "symbol",
        "source": SOURCE,
        "source-layer": layer,
        "minzoom": min_zoom,
        "filter": ["==", ["geometry-type"], "Point"],
        "metadata": {"icons": [{"name": x.name, "image": x.pattern} for x in looks if x.name]},
        "layout": {
            "icon-image": pick(lambda _, look: look.pattern if look else ""),
            "symbol-sort-key": pick(lambda i, _: i),
            "icon-size": _scaled(1),
            # `rotation` is counter-clockwise, MapLibre turns clockwise.
            "icon-rotate": ["-", 0, ["coalesce", ["get", "rot"], 0]],
            "icon-rotation-alignment": "map",
            "icon-allow-overlap": True,
            "icon-ignore-placement": True,
        },
    }


def _height_layer(layer: str, min_zoom: int) -> dict:
    """The heights of trig points and spot heights, to the lower right of their symbols."""
    return {
        "id": f"{layer}-height",
        "type": "symbol",
        "source": SOURCE,
        "source-layer": layer,
        "minzoom": min_zoom,
        "filter": ["has", "ele"],
        "layout": {
            "text-field": ["get", "ele"],
            "text-font": FONT_ITALIC,
            "text-size": 12,
            "text-anchor": "top-left",
            "text-offset": [0.5, 0.2],
        },
        "paint": {
            "text-color": TEXT_COLOUR,
            "text-halo-color": HALO_COLOUR,
            "text-halo-width": 1,
        },
    }


def _shield_layers(min_zoom: int) -> list[dict]:
    """Road numbers on blue shields, European roads (E4) on green ones."""
    european = ["==", ["slice", ["get", "ref"], 0, 1], "E"]
    # The numbers of the minor county roads (Landsväg liten) wait for zoom 11.
    main = ["any", ["!=", ["get", "t"], "1805"], [">=", ["zoom"], 11]]
    return [
        {
            "id": id_,
            "type": "symbol",
            "source": SOURCE,
            "source-layer": "roads",
            "minzoom": zoom,
            "filter": ["all", ["has", "ref"], condition],
            "layout": {
                "symbol-placement": "line",
                "symbol-spacing": 250,
                "icon-image": image,
                "icon-text-fit": "both",
                "icon-text-fit-padding": [1, 4, 1, 4],
                "icon-rotation-alignment": "viewport",
                "text-rotation-alignment": "viewport",
                "text-field": ["get", "ref"],
                "text-font": FONT,
                "text-size": 11,
                "text-padding": 8,
                "text-max-angle": 180,  # the shield stands upright, so a bend does not matter
            },
            "paint": {"text-color": "#FFFFFF"},
        }
        for id_, image, zoom, condition in (
            ("roads-shield", "shield", max(min_zoom, 10), ["all", ["!", european], main]),
            ("roads-shield-e", "shield-e", min_zoom, european),
        )
    ]


def _look_layer(look: Look, layer: str, min_zoom: int, id_: str) -> dict:
    """The MapLibre layer of one row of `web.csv`."""
    polygon = look.kind in ("fill", "outline")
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
    if look.zoom:  # both included, while MapLibre's maxzoom is not
        low, high = (int(z) for z in look.zoom.split("-"))
        out["minzoom"] = max(low, min_zoom)
        if high < MAX_ZOOM:
            out["maxzoom"] = high + 1
    opacity = float(look.opacity or 1)
    if look.kind == "along":
        # A dash pattern stretches between whole zooms, which makes big dots oval.
        out["type"] = "symbol"
        out["layout"] = {
            "symbol-placement": "line",
            "symbol-spacing": round(float(look.dash) * TILE_SPACING),
            "icon-image": look.pattern,
            "icon-size": _scaled(1),
            "icon-allow-overlap": True,
            "icon-ignore-placement": True,
        }
        return {**out, "paint": {"icon-opacity": opacity}}
    if look.kind == "fill":
        paint: dict = {"fill-antialias": False}
        paint |= {"fill-pattern": look.pattern} if look.pattern else {"fill-color": look.colour}
        if opacity < 1:
            paint["fill-opacity"] = opacity
        return {**out, "paint": paint}
    width = float(look.width)
    thin = layer in THIN_LAYERS or look.t in THIN_ROADS
    scales = THIN_SCALE if thin else WIDTH_SCALE
    out["layout"] = {"line-cap": look.cap or "round", "line-join": "round"}
    paint = {
        "line-color": look.colour,
        "line-width": (
            _road_width(width, float(look.width10k), scales)
            if look.width10k
            else _scaled(width, MIN_WIDTH, scales)
        ),
    }
    if opacity < 1:
        paint["line-opacity"] = opacity
        out["layout"]["line-cap"] = look.cap or "butt"  # round caps overlap and show as spots
    if look.dash:  # in line widths, so dashes scale with the symbol
        dash = [float(v) / width for v in look.dash.split()]
        # Dashes too stretch up to the next whole zoom. So do dots, which then need their distance.
        stretch = TILE_SPACING if dash[0] else 1
        paint["line-dasharray"] = [round(v * stretch, 2) for v in dash]
    if look.offset:
        beside = ("side", "=", ["Ja"]) in _tests(look.t)
        paint["line-offset"] = (_side_offset if beside else _scaled)(
            float(look.offset), scales=scales
        )
    if look.gap:
        paint["line-gap-width"] = _scaled(float(look.gap), scales=scales)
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


# `textriktning` of a name is the direction it reads in, counter-clockwise from east. Some names
# are a fraction of a degree off; they stay with the upright ones.
TILTED = 3  # degrees
TILTED_TYPE = "0x2800"  # names of nature and notes; settlements are always upright

# A mountain or a lake with a name of this size comes before the villages, but not the towns: at
# zoom 9 the hut Syterstugan hid Norra Storfjället, and at zoom 11 Näsby hid Stora Värtan.
LARGE_NATURE = 5  # `textstorleksklass`
SMALL_PLACES = "0x0c00"
# South of the mountains the small villages cover the map at zoom 9. Space around each name thins
# them out there, and changes nothing where they are far apart.
SMALL_PLACES_PADDING = ["step", ["zoom"], 14, 10, 0]  # px


def _tilted() -> list:
    rot = ["coalesce", ["get", "rot"], 0]
    return ["all", [">", rot, TILTED], ["<", rot, 360 - TILTED]]


def _line_name_layer(layer: str, min_zoom: int, paint: dict, font: list) -> dict:
    """Names along watercourses and trails, once at the middle of the line Lantmäteriet drew."""
    return {
        "id": "line-names",
        "type": "symbol",
        "source": SOURCE,
        "source-layer": layer,
        "minzoom": min_zoom,
        "layout": {
            "symbol-placement": "line-center",
            "text-field": ["get", "name"],
            "text-font": font,
            "text-size": _text_size(),
            "text-anchor": [
                "match",
                ["get", "pos"],
                [7, 8, 9],
                "top",
                [4, 5, 6],
                "center",
                "bottom",
            ],
            "text-padding": 0,
        },
        "paint": paint,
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
    looks = _keep_road_order(looks)
    kind_of = {
        "fill": "polygon",
        "outline": "polygon",
        "line": "line",
        "along": "line",
        "icon": "point",
    }
    layers: list[dict] = [
        {"id": "background", "type": "background", "paint": {"background-color": STYLE_BACKGROUND}}
    ]
    drawn: set[tuple[str, str, str]] = set()
    ids: set[str] = set()
    for kinds in (("fill",), ("outline", "line", "along")):
        for look in (x for x in looks if x.kind in kinds):
            keys = [
                k for k in types if k[1:] == (kind_of[look.kind], look.type) and k[0] != TEXT_LAYER
            ]
            if not keys:
                raise ValueError(f"web.csv: {look.kind} {look.type} is not in the tiles")
            for key in keys:
                base = "-".join(x for x in (key[0], look.type, look.t) if x)
                base = re.sub(r"!=", "-not-", base)
                base = re.sub(r"[^\w-]+", "-", base)
                if look.kind == "outline":
                    base += "-outline"
                id_, n = base, 2
                while id_ in ids:
                    id_, n = f"{base}-{n}", n + 1
                ids.add(id_)
                drawn.add(key)
                layers.append(_look_layer(look, key[0], types[key], id_))
    icons: dict[str, list[Look]] = {}
    for look in (x for x in looks if x.kind == "icon"):
        keys = [k for k in types if k[1:] == ("point", look.type) and k[0] != TEXT_LAYER]
        if not keys:
            raise ValueError(f"web.csv: icon {look.type} is not in the tiles")
        for key in keys:
            drawn.add(key)
            icons.setdefault(key[0], []).append(look)
    for layer, symbols in icons.items():
        min_zoom = min(z for k, z in types.items() if k[0] == layer and k[1] == "point")
        layers.append(_icon_layer(symbols, layer, min_zoom))
    undrawn = (k for k in types if k not in drawn)
    if missing := sorted(
        k for k in undrawn if k[0] not in (TEXT_LAYER, LINE_NAMES) and k[2] != CONTOUR_LABELS
    ):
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
                "minzoom": LINE_NAME_ZOOM,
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
    # MapLibre places the labels of the last layer first, so what comes last wins: the big towns,
    # then the smaller places, the road numbers, other names, heights and street names.
    category = ["coalesce", ["get", "class"], ""]
    colours: list = ["match", category]
    for key, colour in TEXT_COLOURS.items():
        colours += [key, colour]
    if "symbols" in icons:
        heights = [zooms(r)[1] for r in rules if r.web and r.layer in HEIGHTS]
        layers.append(_height_layer("symbols", min(heights, default=12)))
    names = sorted((k for k in types if k[0] == TEXT_LAYER), key=lambda k: -int(k[2], 16))
    paint = {
        "text-color": [*colours, TEXT_COLOUR],
        "text-halo-color": HALO_COLOUR,
        "text-halo-width": 1,
    }
    by_class = ["match", category, UPRIGHT, ["literal", FONT], ["literal", FONT_ITALIC]]
    if key := next((k for k in types if k[0] == LINE_NAMES), None):
        layers.append(_line_name_layer(key[0], types[key], paint, by_class))
    nature = next((k for k in names if k[2] == TILTED_TYPE), None)
    villages = next((i for i, k in enumerate(names) if k[2] == ROAD_NUMBERS_BEFORE), None)
    order = [(k, False) for k in names]
    if nature and villages is not None:
        order.insert(villages + 1, (nature, True))
    for (layer, kind, type_), large in order:
        if type_ == ROAD_NUMBERS_BEFORE and "roads" in {k[0] for k in types}:
            layers += _shield_layers(min(z for k, z in types.items() if k[0] == "roads"))
        font = FONT_BOLD if type_ in ("0x0400", "0x0800") else by_class
        base = {
            "type": "symbol",
            "source": SOURCE,
            "source-layer": layer,
            "minzoom": types[(layer, kind, type_)],
        }
        of_type = [["==", ["geometry-type"], "Point"], ["==", ["get", "type"], type_]]
        layout = {
            "text-field": ["get", "name"],
            "text-font": font,
            "text-size": _text_size(),
            "text-max-width": 8,
            # The raster map sets names close, and pairs must fit.
            "text-padding": SMALL_PLACES_PADDING if type_ == SMALL_PLACES else 0,
            **_name_position(),
            "symbol-sort-key": ["-", 0, ["coalesce", ["get", "size"], 0]],
        }
        suffix = "-large" if large else ""
        if type_ == TILTED_TYPE and len(order) > len(names):
            is_large = [">=", ["coalesce", ["get", "size"], 0], LARGE_NATURE]
            of_type.append(is_large if large else ["!", is_large])
        if type_ == TILTED_TYPE:  # these turn with the map, the others stay upright
            layers.append(
                {
                    "id": f"{layer}-{type_}{suffix}-tilted",
                    **base,
                    "filter": ["all", *of_type, _tilted()],
                    "layout": layout
                    | {
                        "text-max-width": 100,  # one line along the watercourse
                        "text-rotate": ["-", 0, ["get", "rot"]],
                        "text-rotation-alignment": "map",
                        # The space a tilted text takes is upright, so two parallel names (Swedish
                        # and Sami) would collide. They may overlap each other, not other names.
                        "text-overlap": "cooperative",
                    },
                    "paint": paint,
                }
            )
            of_type.append(["!", _tilted()])
        layers.append(
            {
                "id": f"{layer}-{type_}{suffix}",
                **base,
                "filter": ["all", *of_type],
                "layout": layout,
                "paint": paint,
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


# Night colours of the web map. Areas and text halos turn dark ("fill"), lines and text light
# ("ink"). A line drawn over a wider band of the same row, in a grey or near-grey colour, is the
# centre of a road or path: on the light band of the night it turns dark, as the Garmin border does.
# So does a white line, which is a background.
NIGHT_ROLES = {
    "background-color": "fill",
    "fill-color": "fill",
    "line-color": "ink",
    "text-color": "ink",
    "text-halo-color": "fill",
}
NIGHT_CENTRE_CHROMA = 0.2  # max − min of r, g, b
NIGHT_LIGHT = 0.85  # lightness above which a line is a background
NIGHT_ZOOM = 13  # where widths are compared
_COLOUR = re.compile(r"#[0-9A-Fa-f]{6}|rgba\((\d+), (\d+), (\d+), ([\d.]+)\)")


def _night_value(value, role: str):
    """A paint value with every colour in it, also inside expressions, in its night colour."""
    if isinstance(value, list):
        return [_night_value(v, role) for v in value]
    if not isinstance(value, str) or not _COLOUR.fullmatch(value):
        return value
    if value.startswith("#"):
        return night(value.upper(), role)
    r, g, b, a = _COLOUR.fullmatch(value).groups()
    dark = night(f"#{int(r):02X}{int(g):02X}{int(b):02X}", role)
    return f"rgba({int(dark[1:3], 16)}, {int(dark[3:5], 16)}, {int(dark[5:7], 16)}, {a})"


def _line_role(colour, width, band) -> str:
    """The night role of a line colour; `band` is the width of an earlier layer of the same row."""
    if not isinstance(colour, str) or not colour.startswith("#"):
        return "ink"
    r, g, b = (int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
    if colorsys.rgb_to_hls(r, g, b)[1] > NIGHT_LIGHT:
        return "fill"
    centre = band is not None and width < band and max(r, g, b) - min(r, g, b) < NIGHT_CENTRE_CHROMA
    return "fill" if centre else "ink"


def night_paint(style: dict) -> dict:
    """The night colours of a style: `{layer id: {paint property: value}}`."""
    out: dict = {}
    widths: dict[str, float] = {}  # the widest earlier line of each row
    for layer in style["layers"]:
        paint = layer.get("paint", {})
        row = re.sub(r"-\d+$", "", layer["id"])
        changed = {}
        for key, role in NIGHT_ROLES.items():
            if key not in paint:
                continue
            if key == "line-color":
                width = paint.get("line-width", 1)
                width = _at(width, NIGHT_ZOOM) if isinstance(width, list) else width
                role = _line_role(paint[key], width, widths.get(row))
                widths[row] = max(widths.get(row, 0), width)
            value = _night_value(paint[key], role)
            if value != paint[key]:
                changed[key] = value
        if changed:
            out[layer["id"]] = changed
    return out


def render_night(rules: list[Rule], looks: list[Look], name: str) -> str:
    """The night colours as JSON, with the dark sprite sheet."""
    night_file = {
        "metadata": {"generator": "allemanskartan style generate (stylegen.night)"},
        "sprite": SPRITE + NIGHT,
        "paint": night_paint(style(rules, looks, name)),
    }
    return json.dumps(night_file, ensure_ascii=False, indent=1) + "\n"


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
    night_file = style_dir / NIGHT_FILE
    night_file.write_text(render_night(rules, looks, style_dir.name), encoding="utf-8")
    return [
        schema_file,
        style_file,
        night_file,
        *write_sprites(style_dir),
        *write_sprites(style_dir, night=True),
    ]


def bounds_wgs84(bboxes: list[tuple[float, float, float, float]]) -> tuple[float, ...]:
    """Union of SWEREF 99 TM boxes as lon/lat bounds for Planetiler, rounded outwards."""

    from pyproj import Transformer

    to_wgs84 = Transformer.from_crs(3006, 4326, always_xy=True)
    boxes = [to_wgs84.transform_bounds(*b) for b in bboxes]
    return (
        math.floor(min(b[0] for b in boxes) * 1e5) / 1e5,
        math.floor(min(b[1] for b in boxes) * 1e5) / 1e5,
        math.ceil(max(b[2] for b in boxes) * 1e5) / 1e5,
        math.ceil(max(b[3] for b in boxes) * 1e5) / 1e5,
    )


def merge_pbf(regions: list[list[Path]], out: Path, jobs: int | None = None) -> Path:
    """Merge the PBFs of all regions into one file: Planetiler reads a single OSM input.

    The files of one region use disjoint id ranges (docs/tag-schema.md), but every region starts
    at the same ids, so the later regions are renumbered first.
    """
    import osmium

    renumbered = out.with_suffix(".regions")
    reader = osmium.MergeInputReader()
    files = _distinct_ids(regions, renumbered, jobs) if len(regions) > 1 else regions[0]
    for path in files:
        reader.add_file(str(path))
    writer = osmium.SimpleWriter(str(out), overwrite=True)
    try:
        reader.apply(writer, simplify=True)
    finally:
        writer.close()
    shutil.rmtree(renumbered, ignore_errors=True)
    return out


def _distinct_ids(regions: list[list[Path]], work: Path, jobs: int | None) -> list[Path]:
    """The files with every region's ids moved past those of the regions before it.

    An id moves within its own range of ID_STRIDE, so all ids stay below Planetiler's limit and a
    file may still use the nodes of another file of its region. The first region is not changed;
    the others are copied to `work`.
    """
    work.mkdir()
    with ProcessPoolExecutor(max_workers=jobs) as ex:
        last_ids = ex.map(_last_id, [path for paths in regions for path in paths])
        shift: dict[int, int] = {}  # id range → ids taken by the regions before
        files: list[Path] = []
        copies = []
        for i, paths in enumerate(regions):
            for k, path in enumerate(paths):
                if i == 0:
                    files.append(path)
                    continue
                files.append(work / f"{i}-{k}.osm.pbf")
                copies.append(ex.submit(_shift_ids, path, files[-1], dict(shift)))
            for path in paths:
                id_range, offset = divmod(next(last_ids), ID_STRIDE)
                shift[id_range] = shift.get(id_range, 0) + offset + 1
                if shift[id_range] > ID_STRIDE:
                    ex.shutdown(cancel_futures=True)
                    raise ValueError(
                        f"the regions have too many objects together ({path.name}): "
                        "build fewer or smaller regions"
                    )
        for copy in copies:
            copy.result()
    return files


def _last_id(path: Path) -> int:
    """The highest object id in a converted file; all its ids are in one range of ID_STRIDE."""
    import osmium

    return max((o.id for o in osmium.FileProcessor(str(path))), default=0)


def _shift_ids(path: Path, out: Path, shift: dict[int, int]) -> None:
    """Copy a converted file with `shift[id range]` added to every id and reference."""
    import osmium

    def moved(ref: int) -> int:
        return ref + shift.get(ref // ID_STRIDE, 0)

    Node = osmium.osm.mutable.Node
    writer = osmium.SimpleWriter(str(out))
    try:
        for o in osmium.FileProcessor(str(path)):
            if o.is_node():
                writer.add_node(Node(id=moved(o.id), location=o.location, tags=o.tags or None))
            elif o.is_way():
                writer.add_way(o.replace(id=moved(o.id), nodes=[moved(n.ref) for n in o.nodes]))
            else:
                members = [(m.type, moved(m.ref), m.role) for m in o.members]
                writer.add_relation(o.replace(id=moved(o.id), members=members))
    finally:
        writer.close()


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
