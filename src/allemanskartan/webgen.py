"""Web targets from `mapping.csv` (ADR-0012): the Planetiler schema for `vector.pmtiles`.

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

from .stylegen import HEADER, Rule, load

MAX_ZOOM = 14
SCHEMA_FILE = "planetiler.yml"
ATTRIBUTION = (
    '<a href="https://www.lantmateriet.se/">Lantmäteriet</a> Topografi 50 (CC0), '
    '<a href="https://www.trafikverket.se/">Trafikverket</a> NVDB (CC0)'
)
GEOMETRY = {"point": "point", "line": "line", "polygon": "polygon"}


def zooms(rule: Rule) -> tuple[str, int]:
    """Tile layer and minimum zoom of a rule with a `web` value."""
    layer, _, z = rule.web.partition(":")
    min_zoom = int(z) if z else min(int(rule.resolution.partition("-")[0]) - 8, MAX_ZOOM)
    if not re.fullmatch(r"[a-z_]+", layer) or not 0 <= min_zoom <= MAX_ZOOM:
        raise ValueError(f"{rule.layer}/{rule.t}: bad web value {rule.web!r}")
    return layer, min_zoom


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
    ]


def _attributes(rule: Rule) -> list[dict]:
    attrs = [{"key": "type", "value": rule.type}]
    if rule.kind == "point":
        attrs += [
            {"key": "name", "tag_value": "name"},
            {"key": "size", "tag_value": "lm:textstorleksklass", "type": "integer"},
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
        layer, min_zoom = zooms(rule)
        feature = {
            "geometry": GEOMETRY[rule.kind],
            "min_zoom": min_zoom,
            "include_when": match(rule),
            "attributes": _attributes(rule),
        }
        earlier = [match(e) for e in _earlier(rules, i)]
        if earlier:
            feature["exclude_when"] = earlier[0] if len(earlier) == 1 else {"__any__": earlier}
        layers.setdefault(layer, []).append(feature)
    return {
        "schema_name": f"Allemanskartan {name}",
        "schema_description": "Generated from mapping.csv by `allemanskartan style generate`.",
        "attribution": ATTRIBUTION,
        "layers": [{"id": layer, "features": features} for layer, features in layers.items()],
    }


def render_schema(rules: list[Rule], name: str) -> str:
    """The schema as YAML text (JSON is YAML 1.2), with the generated-file header."""
    return HEADER + json.dumps(schema(rules, name), ensure_ascii=False, indent=1) + "\n"


def generate(style_dir: Path) -> list[Path]:
    """Write the committed web files of a style; none when no row has a `web` value."""
    rules = load(style_dir / "mapping.csv")
    if not any(r.web for r in rules):
        return []
    out = style_dir / SCHEMA_FILE
    out.write_text(render_schema(rules, style_dir.name), encoding="utf-8")
    return [out]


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
