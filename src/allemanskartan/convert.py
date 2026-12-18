"""S1: convert Topografi 50 GeoPackages to OSM PBF (one file per theme) for a region.

- Features are selected with the GeoPackage R-tree (bbox filter). For a named region (county,
  municipality) features that cross its boundary are cut at it; a bbox region and Sweden
  are not clipped.
- Read in Arrow batches, reprojected EPSG:3006 → 4326 vectorised.
- OSM ids are positive and ascending per object type, with one id range per theme so all
  theme files can be fed to splitter together.
- splitter needs nodes, then ways, then relations: ways and relations are buffered in
  temporary PBF files and appended at the end.
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from tempfile import TemporaryFile

import numpy as np
import osmium
import pyogrio
import shapely
from pyproj import Transformer

from . import __version__, memory, network, nvdb_network, roadnet, street_names
from .forest_overview import FOREST_TYPE, merged_forests
from .region import Region
from .tags import ALIASES, SCHEMA_VERSION, feature_tags, read_columns, tag_key
from .water_overview import LAKE_TYPE, merged_lakes

NVDB_THEME = "nvdb_vagnat"
# Theme → layers, as delivered by Lantmäteriet (product version 2026.05).
# Fixed order → fixed id ranges. Never reorder; append new themes at the end.
THEME_LAYERS: dict[str, tuple[str, ...]] = {
    "administrativindelning": ("administrativ_grans", "riksrose"),
    "anlaggningsomrade": (
        "anlaggningsomrade",
        "anlaggningsomradespunkt",
        "flygplatsomrade",
        "flygplatspunkt",
        "start_landningsbana",
    ),
    "byggnadsverk": (
        "byggnad",
        "byggnadsanlaggningslinje",
        "byggnadsanlaggningspunkt",
        "byggnadspunkt",
    ),
    "hojd": ("hojdlinje", "hojdpunkt", "hojdkurvstext"),
    "hydrografi": (
        "hydroanlaggningslinje",
        "hydroanlaggningspunkt",
        "hydrografiskt_intressant_plats",
        "hydrolinje",
        "hydropunkt",
    ),
    "kommunikation": (
        "vaglinje",
        "vagpunkt",
        "farjeled",
        "ovrig_vag",
        "transportled_fjall",
        "ledintressepunkt_fjall",
        "ralstrafik",
        "ralstrafikstation",
        "cykelvaglinje",  # 2027.05: cycle paths (1623) moved here from ovrig_vag (#56)
    ),
    "kulturhistorisklamning": ("kultur_lamning_linje", "kultur_lamning_punkt"),
    "ledningar": ("ledningslinje", "transformatoromrade", "transformatoromradespunkt"),
    "mark": ("mark", "markkantlinje", "sankmark", "markframkomlighet"),
    "militartomrade": ("militart_omrade",),
    "naturvard": ("skyddadnatur", "naturvardspunkt", "naturvardslinje", "restriktionsomrade"),
    "norrapolcirkeln": ("polcirkeln",),
    "text": ("textpunkt", "textlinje"),
    # Not Topografi 50: the NVDB road routing network (#112), written by convert_roadnet.
    NVDB_THEME: (),
}
# Layers of Topografi 50 2027.05 (from 2027-05-04) that the current delivery lacks (#56).
LAYERS_2027 = frozenset({"cykelvaglinje"})
THEMES = list(THEME_LAYERS)
LAYER_THEME = {layer: theme for theme, layers in THEME_LAYERS.items() for layer in layers}
# Ids of theme i are in [(i + 1) * ID_STRIDE, (i + 2) * ID_STRIDE). 10⁹ holds the largest
# theme (hojd: 3·10⁸ nodes for Sweden) and keeps every id below 2·10¹⁰, the range of OSM ids
# that Planetiler's node index is built for (ADR-0012).
ID_STRIDE = 10**9
BATCH_SIZE = 20_000
# Built-up land cover (mark): sluten, hög, låg bebyggelse, industri- och handelsbebyggelse.
BUILTUP_TYPES = (2636, 2637, 2638, 2639)
BUILTUP_TAG = "lm:i_bebyggelse"
# Tags the converter adds itself; the others come from source columns (tags.py).
ROUTE_TAG = "lm:route"  # `no` on lines the NVDB road network replaces (#113)
GENERATED_TAGS = frozenset({"lm:ov", BUILTUP_TAG, "lm:gatunamn_nvdb", ROUTE_TAG})


def id_base(theme: str) -> int:
    return (THEMES.index(theme) + 1) * ID_STRIDE


@dataclass
class ThemeStats:
    theme: str
    pbf: str
    features: int = 0
    nodes: int = 0
    ways: int = 0
    relations: int = 0
    seconds: float = 0.0
    peak_mb: float = 0.0  # peak memory of the worker process, see memory.METRIC
    layers: dict[str, int] = field(default_factory=dict)
    merged_lakes: int = 0
    merged_forests: int = 0
    street_names: dict = field(default_factory=dict)
    junctions: dict = field(default_factory=dict)
    road_network: dict = field(default_factory=dict)
    # Stats of the NVDB road network file written by the kommunikation job (#113).
    companion: dict = field(default_factory=dict)


class OsmSink:
    """Writes nodes immediately; buffers ways/relations so the output is correctly ordered."""

    def __init__(
        self,
        path: Path,
        base: int,
        bbox_wgs84: tuple[float, float, float, float],
        shared: np.ndarray | None = None,
    ):
        self.path = path
        hdr = osmium.io.Header()
        hdr.set("generator", f"allemanskartan {__version__}")
        hdr.set("lm:tag-schema", str(SCHEMA_VERSION))
        hdr.add_box(
            osmium.osm.Box(
                osmium.osm.Location(*bbox_wgs84[:2]), osmium.osm.Location(*bbox_wgs84[2:])
            )
        )
        self._tmp_ways = path.with_suffix(".ways.tmp.pbf")
        self._tmp_rels = path.with_suffix(".rels.tmp.pbf")
        self.w = osmium.SimpleWriter(str(path), header=hdr, overwrite=True)
        self.ww = osmium.SimpleWriter(str(self._tmp_ways), overwrite=True)
        self.wr = osmium.SimpleWriter(str(self._tmp_rels), overwrite=True)
        self.next_node = self.next_way = self.next_rel = base
        self.nodes = self.ways = self.relations = 0
        self.last_node = 0
        self.routable_seen: set[int] = set()  # hashes of the routable lines written
        self.duplicates = 0
        # Shared junction nodes of the routable network (#28): ids base … base + n - 1, in the
        # order of network.Junctions.nodes, written first so node ids stay ascending.
        self.shared_base = base
        for x, y in shared if shared is not None else ():
            self.w.add_node(osmium.osm.mutable.Node(id=self.next_node, location=(x, y)))
            self.next_node += 1
            self.nodes += 1

    def point(self, x: float, y: float, tags: dict[str, str]) -> None:
        self.w.add_node(osmium.osm.mutable.Node(id=self.next_node, location=(x, y), tags=tags))
        self.next_node += 1
        self.nodes += 1

    def _nodes(self, coords: np.ndarray, closed: bool) -> list[int]:
        n = len(coords) - 1 if closed else len(coords)
        first = self.next_node
        add = self.w.add_node
        Node = osmium.osm.mutable.Node
        for i in range(n):
            add(Node(id=first + i, location=(coords[i, 0], coords[i, 1])))
        self.next_node += n
        self.nodes += n
        ids = list(range(first, first + n))
        if closed:
            ids.append(first)
        return ids

    def _linked_nodes(self, coords: np.ndarray, shared: np.ndarray, first: int | None) -> list[int]:
        """Node ids for a routable line: shared junction nodes where `shared` ≥ 0, `first` as
        the first node (to join the pieces of a split line), new nodes elsewhere."""
        ids: list[int] = []
        Node = osmium.osm.mutable.Node
        own: dict[tuple[float, float], int] = {}  # a coordinate repeated within the line
        for i, ((x, y), s) in enumerate(zip(coords, shared, strict=True)):
            if i == 0 and first is not None:
                ids.append(first)
            elif s >= 0:
                ids.append(self.shared_base + int(s))
            elif (x, y) in own:
                ids.append(own[(x, y)])
            else:
                nid = own[(x, y)] = self.next_node
                self.w.add_node(Node(id=nid, location=(x, y)))
                self.next_node += 1
                self.nodes += 1
                ids.append(nid)
        return ids

    def way(
        self,
        coords: np.ndarray,
        tags: dict[str, str] | None,
        closed: bool = False,
        shared: np.ndarray | None = None,
        first: int | None = None,
    ) -> int:
        """Write a way. For routable lines `shared` gives the junction node index per vertex
        (-1: own node) and `first` an existing node id to start from."""
        wid = self.next_way
        if shared is None:
            nodes = self._nodes(coords, closed)
        else:
            nodes = self._linked_nodes(coords, shared, first)
        self.last_node = nodes[-1]
        self.ww.add_way(osmium.osm.mutable.Way(id=wid, nodes=nodes, tags=tags or {}))
        self.next_way += 1
        self.ways += 1
        return wid

    def node_ids(self, coords: np.ndarray) -> range:
        """Write untagged nodes; their ids in order (a range: they follow each other)."""
        first = self.next_node
        add = self.w.add_node
        Node = osmium.osm.mutable.Node
        for i, (x, y) in enumerate(coords.tolist(), first):
            add(Node(id=i, location=(x, y)))
        self.next_node += len(coords)
        self.nodes += len(coords)
        return range(first, self.next_node)

    def way_of(self, nodes: list[int], tags: dict[str, str]) -> int:
        """Write a way over nodes already written."""
        wid = self.next_way
        self.ww.add_way(osmium.osm.mutable.Way(id=wid, nodes=nodes, tags=tags))
        self.next_way += 1
        self.ways += 1
        return wid

    def relation(self, members: list[tuple[str, int, str]], tags: dict[str, str]) -> None:
        self.wr.add_relation(
            osmium.osm.mutable.Relation(id=self.next_rel, members=members, tags=tags)
        )
        self.next_rel += 1
        self.relations += 1

    def polygon(self, rings: list[np.ndarray], tags: dict[str, str]) -> None:
        if len(rings) == 1:
            self.way(rings[0], tags, closed=True)
            return
        members = [("w", self.way(rings[0], None, closed=True), "outer")]
        members += [("w", self.way(r, None, closed=True), "inner") for r in rings[1:]]
        self.wr.add_relation(
            osmium.osm.mutable.Relation(
                id=self.next_rel, members=members, tags={**tags, "type": "multipolygon"}
            )
        )
        self.next_rel += 1
        self.relations += 1

    def close(self) -> None:
        self.ww.close()
        self.wr.close()
        for tmp in (self._tmp_ways, self._tmp_rels):
            for obj in osmium.FileProcessor(str(tmp)):
                self.w.add(obj)
            tmp.unlink()
        self.w.close()


def _to_wgs84(geoms: np.ndarray, tr: Transformer) -> np.ndarray:
    def f(c: np.ndarray) -> np.ndarray:
        x, y = tr.transform(c[:, 0], c[:, 1])
        return np.column_stack([x, y])

    return shapely.transform(geoms, f)


def clip_to_region(geoms: np.ndarray, area) -> np.ndarray:
    """Cut features that cross a named region's boundary; drop those outside.

    Only parts of the feature's own dimension are kept (a polygon cut along the boundary
    must not leave stray lines or points). Features inside are returned unchanged.
    """
    keep = shapely.intersects(area, geoms)
    geoms = geoms.copy()
    geoms[~keep] = None
    cross = keep & ~shapely.within(geoms, area)
    if cross.any():
        dims = shapely.get_dimensions(geoms[cross])
        cut = shapely.intersection(geoms[cross], area)
        geoms[cross] = [
            shapely.geometrycollections(
                [q for q in shapely.get_parts(c) if shapely.get_dimensions(q) == d]
            )
            for c, d in zip(cut, dims, strict=True)
        ]
    return geoms


def _write_batch(
    sink: OsmSink,
    layer: str,
    columns: list[str],
    batch,
    geom_col: str,
    tr: Transformer,
    lake_ids: frozenset[str],
    forest_fids: set[int],
    fid_col: str,
    region: Region,
    names: street_names.NameIndex | None = None,
    name_stats: street_names.MatchStats | None = None,
    builtup: shapely.STRtree | None = None,
    junctions: network.Junctions | None = None,
) -> int:
    geoms = shapely.from_wkb(batch.column(geom_col).to_numpy(zero_copy_only=False))
    if region.geometry is not None:
        geoms = clip_to_region(geoms, region.geometry)
        keep = ~shapely.is_missing(geoms) & ~shapely.is_empty(geoms)
        geoms = geoms[keep]
        batch = batch.filter(keep)
    net = junctions if junctions is not None and layer in network.LAYERS else None
    shared: list[list[np.ndarray]] = []
    if net is not None:
        types = batch.column("objekttypnr").to_pylist()
        fids = batch.column(fid_col).to_pylist()
        geoms = np.array(
            [
                net.apply(layer, f, g) if g is not None and net.routes(layer, f, t) else g
                for g, f, t in zip(geoms, fids, types, strict=True)
            ],
            dtype=object,
        )
        off = [net.excluded(layer, f) for f in fids]  # drawn, not routed (#113)
        keep = first_copies(layer, geoms, types, sink.routable_seen)
        if not all(keep):
            mask = np.array(keep)
            sink.duplicates += int((~mask).sum())
            geoms = geoms[mask]
            batch = batch.filter(mask)
            off = [o for o, k in zip(off, keep, strict=True) if k]
        if names is not None and layer == "vaglinje":
            return _write_named_roads(
                sink, layer, columns, batch, geoms, tr, names, name_stats, net, off
            )
        shared = [
            [net.shared(network.key(shapely.get_coordinates(p))) for p in shapely.get_parts(g)]
            if g is not None and not o
            else None
            for g, o in zip(geoms, off, strict=True)
        ]
    elif names is not None and layer == "vaglinje":
        return _write_named_roads(sink, layer, columns, batch, geoms, tr, names, name_stats)
    inside = np.zeros(len(geoms), dtype=bool)
    if builtup is not None and len(geoms):
        inside[builtup.query(geoms, predicate="within")[0]] = True
    geoms = _to_wgs84(geoms, tr)
    values = [batch.column(c).to_pylist() for c in columns]
    rows = list(zip(*values, strict=True)) if values else [()] * len(geoms)
    n = 0
    fids = batch.column(fid_col).to_pylist() if forest_fids else [None] * len(geoms)
    for gi, (g, row, fid, built) in enumerate(zip(geoms, rows, fids, inside, strict=True)):
        if g is None or g.is_empty:
            continue
        tags = feature_tags(layer, columns, row)
        if built:
            tags[BUILTUP_TAG] = "yes"
        if shared and shared[gi] is None:
            tags[ROUTE_TAG] = "no"
        if fid in forest_fids or (
            lake_ids and tags.get("lm:t") == LAKE_TYPE and tags.get("lm:vattenytaid") in lake_ids
        ):
            tags["lm:ov"] = "detail"
        n += 1
        for pi, part in enumerate(shapely.get_parts(g)):
            t = shapely.get_type_id(part)
            if t == 0:  # Point
                sink.point(part.x, part.y, tags)
            elif t == 1:  # LineString
                sink.way(
                    shapely.get_coordinates(part),
                    tags,
                    shared=shared[gi][pi] if shared and shared[gi] is not None else None,
                )
            elif t == 3:  # Polygon
                rings = [shapely.get_coordinates(r) for r in shapely.get_rings(part)]
                sink.polygon(rings, tags)
    return n


def first_copies(layer: str, geoms, types, seen: set[int]) -> list[bool]:
    """False for a routable line that was already written with the same type and geometry.

    Topografi 50 has exact duplicates of routable lines (13 436 roads, 5 798 km, and 385
    paths nationwide, e.g. E12 at Tärnaby). With shared nodes they become parallel arcs and
    duplicate tile-boundary nodes, which broke routing across tiles on the device (#99).
    `seen` holds the hashes of the lines written so far.
    """
    keep = []
    for g, t in zip(geoms, types, strict=True):
        if g is None or not network.routable(layer, t):
            keep.append(True)
            continue
        h = hash((layer, t, shapely.normalize(g).wkb))
        keep.append(h not in seen)
        seen.add(h)
    return keep


def _write_named_roads(
    sink: OsmSink,
    layer: str,
    columns: list[str],
    batch,
    geoms: np.ndarray,
    tr: Transformer,
    names: street_names.NameIndex,
    stats: street_names.MatchStats,
    net: network.Junctions | None = None,
    off: list[bool] | None = None,
) -> int:
    """Roads with NVDB street names: match in EPSG:3006, split where the name changes.

    `off`: per line, True if it is drawn but not routed (#113) – no shared nodes, `lm:route=no`.
    """
    values = [batch.column(c).to_pylist() for c in columns]
    n = 0
    rows = zip(*values, strict=True)
    for g, row, o in zip(geoms, rows, off or [False] * len(geoms), strict=True):
        if g is None or g.is_empty:
            continue
        tags = feature_tags(layer, columns, row)
        if o:
            tags[ROUTE_TAG] = "no"
        line_net = None if o else net
        n += 1
        for part in shapely.get_parts(g):
            m = names.match(part)
            named = sum(p.length for p, nm in m.pieces if nm)
            stats.add(tags.get("lm:t", ""), part.length, named, m)
            prev_end = None
            for piece, name in m.pieces:
                t = {**tags, street_names.TAG: name} if name else tags
                place = names.place(piece, name) if name else None
                if place:
                    t = {**t, street_names.CITY_TAG: place[0], street_names.REGION_TAG: place[1]}
                c = shapely.get_coordinates(piece)
                wgs = shapely.get_coordinates(_to_wgs84(piece, tr))
                if line_net is None:
                    sink.way(wgs, t)
                    continue
                # Pieces of one line join where the name changes: reuse the last node.
                first = (
                    sink.last_node if prev_end is not None and np.allclose(c[0], prev_end) else None
                )
                sink.way(wgs, t, shared=line_net.shared(network.key(c)), first=first)
                prev_end = c[-1]
    return n


def builtup_index(mark: list[Path], region: Region) -> shapely.STRtree | None:
    """Built-up land-cover polygons of the region, to tag map texts inside towns."""
    polygons = []
    where = f"objekttypnr IN ({', '.join(map(str, BUILTUP_TYPES))})"
    for gpkg in mark:
        _, _, wkb, _ = pyogrio.raw.read(
            gpkg, layer="mark", bbox=region.bbox, where=where, columns=[]
        )
        if wkb is not None and len(wkb):
            polygons.extend(shapely.get_parts(shapely.from_wkb(wkb)))
    return shapely.STRtree(polygons) if polygons else None


def convert_theme(
    theme: str,
    sources: list[tuple[Path, str]],
    region: Region,
    out_dir: Path,
    nvdb: list[Path] | None = None,
    mark: list[Path] | None = None,
    road_network: list[Path] | None = None,
) -> ThemeStats:
    """Convert the given (gpkg, layer) pairs of one theme into <out_dir>/<theme>.osm.pbf.

    With `road_network` (NVDB extracts with the routing network) the theme with the routable
    layers also writes the NVDB road network (`convert_roadnet`), joined to its paths (#113);
    its stats are in `companion`.
    """
    t0 = time.monotonic()
    out = out_dir / f"{theme}.osm.pbf"
    tr = Transformer.from_crs(3006, 4326, always_xy=True)
    lon, lat = tr.transform([region.bbox[0], region.bbox[2]], [region.bbox[1], region.bbox[3]])
    stats = ThemeStats(theme, out.name)
    if region.geometry is not None:
        shapely.prepare(region.geometry)
    names = name_stats = None
    if nvdb and any(layer == "vaglinje" for _, layer in sources):
        names = street_names.NameIndex.read(nvdb, region.bbox)
        name_stats = street_names.MatchStats()
    junctions = rn = None
    if any(layer in network.LAYERS for _, layer in sources):
        if road_network:
            rn = roadnet.build(nvdb_network.read(road_network, region.bbox))
        junctions = network.Junctions.find(sources, region.bbox, nvdb=rn)
        stats.junctions = junctions.stats()
    builtup = None
    if mark and any(layer == "textpunkt" for _, layer in sources):
        builtup = builtup_index(mark, region)
    with TemporaryFile(dir=out_dir) as forest_overviews:
        shared_nodes = None
        if junctions is not None and len(junctions.nodes):
            xy = network.unkey(junctions.nodes)
            shared_nodes = np.column_stack(tr.transform(xy[:, 0], xy[:, 1]))
        sink = OsmSink(out, id_base(theme), (lon[0], lat[0], lon[1], lat[1]), shared_nodes)
        try:
            lakes = merged_lakes(
                [gpkg for gpkg, layer in sources if layer == "mark"], region.bbox, region.geometry
            )
            lake_ids = frozenset(lakes)
            for gpkg, layer in sources:
                info = pyogrio.read_info(gpkg, layer=layer)
                columns = read_columns(list(info["fields"]))
                forest_fids: set[int] = set()
                if layer == "mark":
                    for fids, forest in merged_forests(gpkg, region.bbox, region.geometry):
                        forest_fids.update(fids)
                        # Keep merged shapes on disk until the detailed features are written.
                        wkb = forest.wkb
                        forest_overviews.write(len(wkb).to_bytes(4, "little"))
                        forest_overviews.write(wkb)
                        stats.merged_forests += 1
                count = 0
                with pyogrio.raw.open_arrow(
                    gpkg,
                    layer=layer,
                    columns=columns,
                    bbox=region.bbox,
                    batch_size=BATCH_SIZE,
                    use_pyarrow=True,
                    return_fids=bool(forest_fids) or layer in network.LAYERS,
                ) as (meta, reader):
                    geom_col = meta["geometry_name"] or "wkb_geometry"
                    for batch in reader:
                        count += _write_batch(
                            sink,
                            layer,
                            columns,
                            batch,
                            geom_col,
                            tr,
                            lake_ids if layer == "mark" else frozenset(),
                            forest_fids,
                            meta["fid_column"],
                            region,
                            names,
                            name_stats,
                            builtup if layer == "textpunkt" else None,
                            junctions,
                        )
                stats.layers[layer] = stats.layers.get(layer, 0) + count
                stats.features += count
            if region.geometry is not None:
                cut = clip_to_region(np.array(list(lakes.values()), dtype=object), region.geometry)
                lakes = {
                    k: g
                    for k, g in zip(lakes, cut, strict=True)
                    if g is not None and not g.is_empty
                }
            for water_id, lake in sorted(lakes.items()):
                tags = {
                    "lm:l": "mark",
                    "lm:t": LAKE_TYPE,
                    "lm:vattenytaid": water_id,
                    "lm:ov": "yes",
                }
                for part in shapely.get_parts(_to_wgs84(lake, tr)):
                    sink.polygon(
                        [shapely.get_coordinates(r) for r in shapely.get_rings(part)], tags
                    )
            stats.merged_lakes = len(lakes)
            forest_tags = {"lm:l": "mark", "lm:t": FOREST_TYPE, "lm:ov": "yes"}
            forest_overviews.seek(0)
            for _ in range(stats.merged_forests):
                size = int.from_bytes(forest_overviews.read(4), "little")
                forest = shapely.from_wkb(forest_overviews.read(size))
                if region.geometry is not None:
                    forest = clip_to_region(np.array([forest], dtype=object), region.geometry)[0]
                if forest is None or forest.is_empty:
                    continue
                for part in shapely.get_parts(_to_wgs84(forest, tr)):
                    sink.polygon(
                        [shapely.get_coordinates(r) for r in shapely.get_rings(part)], forest_tags
                    )
        finally:
            sink.close()
    if stats.junctions:
        stats.junctions["duplicates"] = sink.duplicates
    if rn is not None:
        companion = convert_roadnet(
            region, out_dir, rn=rn, junctions=junctions, shared_base=id_base(theme)
        )
        stats.companion = asdict(companion)
    if name_stats is not None:
        stats.street_names = {"nvdb_lines": len(names), **name_stats.as_dict()}
    stats.nodes, stats.ways, stats.relations = sink.nodes, sink.ways, sink.relations
    stats.seconds = round(time.monotonic() - t0, 2)
    stats.peak_mb = memory.peak_mb()
    return stats


CONNECTOR_LAYER = "nvdb_anslutning"  # lm:l of a connector from a path end to NVDB (#113)


def convert_roadnet(
    region: Region,
    out_dir: Path,
    nvdb: list[Path] | None = None,
    rn: roadnet.RoadNet | None = None,
    junctions: network.Junctions | None = None,
    shared_base: int = 0,
) -> ThemeStats:
    """The NVDB road routing network of the region into <out_dir>/nvdb_vagnat.osm.pbf (#112).

    For a named region the ways that touch it are kept whole; a turn restriction is kept when
    both its ways are. With the `junctions` of the kommunikation theme (#113) the ways get the
    join nodes – written there, at `shared_base` + their index in `junctions.nodes` – and the
    connectors from loose path ends are written as `lm:l=nvdb_anslutning` ways. splitter
    reads all theme files as one: a way may use a node of a file given before it.
    """
    t0 = time.monotonic()
    out = out_dir / f"{NVDB_THEME}.osm.pbf"
    stats = ThemeStats(NVDB_THEME, out.name)
    tr = Transformer.from_crs(3006, 4326, always_xy=True)
    lon, lat = tr.transform([region.bbox[0], region.bbox[2]], [region.bbox[1], region.bbox[3]])
    if rn is None:
        rn = roadnet.build(nvdb_network.read(nvdb or [], region.bbox))
    keep = np.ones(len(rn.ways), dtype=bool)
    if region.geometry is not None and rn.ways:
        shapely.prepare(region.geometry)
        for i in range(0, len(rn.ways), 100_000):  # not all lines at once (#211)
            lines = np.array([rn.line(w) for w in rn.ways[i : i + 100_000]], dtype=object)
            keep[i : i + len(lines)] = shapely.intersects(region.geometry, lines)
    joins = junctions is not None and len(junctions.nvdb_keys) > 0

    def join_node(xy) -> int:
        """The kommunikation file's node at a join coordinate, -1 if there is none."""
        idx = junctions.shared(network.key(np.asarray(xy)))[0] if junctions is not None else -1
        return shared_base + int(idx) if idx >= 0 else -1

    # Node numbers are 1 … len(rn.xy): arrays indexed by them, not sets and dicts (#211).
    mask = np.zeros(len(rn.xy) + 1, dtype=bool)
    for w, k in zip(rn.ways, keep, strict=True):
        if k:
            mask[w.nodes] = True
    used = np.flatnonzero(mask)
    del mask
    own = used
    osm_node = np.full(len(rn.xy) + 1, -1, dtype=np.int64)  # NVDB node → OSM node id
    join_ids: set[int] = set()  # kommunikation nodes at join coordinates
    joined = 0  # NVDB nodes that are one of them
    step = 1_000_000  # nodes at a time: Sweden has 36 million
    if joins:
        for c in range(0, len(used), step):
            part = used[c : c + step]
            hit = part[np.isin(network.key(rn.xy.take(part)), junctions.nvdb_keys)]
            for n in hit.tolist():
                if (j := join_node(rn.xy[n])) >= 0:
                    osm_node[n] = j
                    join_ids.add(j)
                    joined += 1
        own = used[osm_node[used] < 0]
    del used
    sink = OsmSink(out, id_base(NVDB_THEME), (lon[0], lat[0], lon[1], lat[1]))
    inserted = connectors = 0
    try:
        first = sink.next_node
        for c in range(0, len(own), step):
            xy = rn.xy.take(own[c : c + step])
            sink.node_ids(np.column_stack(tr.transform(xy[:, 0], xy[:, 1])))
        osm_node[own] = np.arange(first, sink.next_node, dtype=np.int64)
        del own
        osm_way: dict[int, int] = {}
        for i, (w, k) in enumerate(zip(rn.ways, keep, strict=True)):
            if not k:
                continue
            nodes = osm_node[w.nodes].tolist()
            pts = junctions.nvdb_points.get(i) if joins else None
            if pts:
                nodes, added = _insert_nodes(rn, w, nodes, pts, join_node, join_ids)
                inserted += added
            osm_way[i] = sink.way_of(nodes, w.tags)
        written = 0
        for fw, via, tw, tags in rn.restrictions:
            if fw in osm_way and tw in osm_way:
                members = [("w", osm_way[fw], "from"), ("n", int(osm_node[via]), "via")]
                sink.relation([*members, ("w", osm_way[tw], "to")], tags)
                written += 1
        for a, b in junctions.connectors if junctions is not None else ():
            na, nb = join_node([a]), join_node([b])
            if na >= 0 and nb >= 0 and na != nb:
                sink.way_of([na, nb], {"lm:l": CONNECTOR_LAYER})
                connectors += 1
    finally:
        sink.close()
    km: dict[str, float] = {f"km_{n}": 0.0 for n in (*roadnet.NETS.values(), "oneway")}
    for i in osm_way:
        w = rn.ways[i]
        length = rn.line(w).length / 1000
        km[f"km_{w.tags['lm:net']}"] += length
        if "oneway" in w.tags:
            km["km_oneway"] += length
    stats.road_network = {
        "ways": len(osm_way),
        "nvdb_corrections": rn.correction_report,
        **{k: round(v, 1) for k, v in km.items()},
        "turnbans": rn.stats["turnbans"],  # in the region's bbox
        "turnbans_written": written,
        "turnbans_unmatched": rn.stats["turnbans_unmatched"],
        "turnbans_wrong_end": rn.stats["turnbans_wrong_end"],  # ways do not meet there (#127)
        **({"join_nodes": joined + inserted, "connectors": connectors} if joins else {}),
    }
    stats.features = len(osm_way)
    stats.layers[roadnet.LAYER] = len(osm_way)
    stats.nodes, stats.ways, stats.relations = sink.nodes, sink.ways, sink.relations
    stats.seconds = round(time.monotonic() - t0, 2)
    stats.peak_mb = memory.peak_mb()
    return stats


def _insert_nodes(
    rn, way, nodes: list[int], pts, join_node, joins: set[int] = frozenset()
) -> tuple[list[int], int]:
    """Put the join nodes at `pts` into a way's node list (in order along it). A join node
    takes over an inner vertex of the way within ON_LINE of it, unless that vertex is a join
    node already (`joins`): then both stay, so neither join is lost (#179)."""
    line = rn.line(way)
    pos = [float(v) for v in shapely.line_locate_point(line, shapely.points(line.coords))]
    out = list(zip(pos, nodes, strict=True))
    inner = set(nodes[1:-1]) - joins
    added = 0
    for p in pts:
        j = join_node([p])
        if j < 0:
            continue
        s = float(line.project(shapely.Point(p)))
        near = [abs(s - q) for q, _ in out]
        k = int(np.argmin(near))
        if near[k] < network.ON_LINE and out[k][1] == j:
            continue
        if near[k] < network.ON_LINE and out[k][1] in inner:
            inner.discard(out[k][1])
            out[k] = (out[k][0], j)  # an inner vertex of the way becomes the join node
            continue
        # Elsewhere, and next to an end (whose NVDB node other ways share): a node of its own.
        out.append((s, j))
        added += 1
    out.sort(key=lambda x: x[0])
    ids = [n for _, n in out]
    return [n for i, n in enumerate(ids) if i == 0 or n != ids[i - 1]], added


def plan_sources(gpkg_dir: Path) -> dict[str, list[tuple[Path, str]]]:
    """Group the layers of all GeoPackages in a folder by theme.

    Works for Lantmäteriet's one-file-per-theme delivery as well as for fixtures that hold
    all themes in one file. Unknown layers are an error (no silent drops).
    """
    files = sorted(p for p in gpkg_dir.glob("*.gpkg") if not p.name.startswith("._"))
    if not files:
        raise FileNotFoundError(f"no *.gpkg in {gpkg_dir}")
    plan: dict[str, list[tuple[Path, str]]] = {}
    unknown = []
    for f in files:
        for layer, _ in pyogrio.list_layers(f):
            theme = LAYER_THEME.get(layer)
            if theme is None:
                unknown.append(f"{f.name}:{layer}")
            else:
                plan.setdefault(theme, []).append((f, layer))
    if unknown:
        raise ValueError(f"unknown layers (add them to THEME_LAYERS): {unknown}")
    return {t: plan[t] for t in THEMES if t in plan}


def missing_columns(gpkg_dir: Path, needed: dict[str, set[str]]) -> dict[str, list[str]]:
    """Tags a style reads that no source column of the layer provides (#56).

    Lantmäteriet's first 2027 test data dropped `vardvagnummer` from `vaglinje` by mistake:
    every road number would have vanished without an error. Layers absent from the delivery
    are not reported.
    """
    found: dict[str, set[str]] = {}
    for files in plan_sources(gpkg_dir).values():
        for f, layer in files:
            cols = pyogrio.read_info(f, layer=layer)["fields"]
            have = found.setdefault(layer, set())
            have.update(tag_key(c) for c in cols)
            have.update(ALIASES[c] for c in cols if c in ALIASES)
    out = {}
    for layer, tags in needed.items():
        if layer in found:
            missing = sorted(t for t in tags - GENERATED_TAGS if t not in found[layer])
            if missing:
                out[layer] = missing
    return out


def convert(
    gpkg_dir: Path,
    region: Region,
    out_dir: Path,
    jobs: int | None = None,
    *,
    log=print,
    nvdb: list[Path] | None = None,
) -> list[ThemeStats]:
    """Convert all themes in parallel. Returns stats in theme order; writes convert-report.json."""
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = plan_sources(gpkg_dir)
    t0 = time.monotonic()
    mark = [gpkg for gpkg, layer in plan.get("mark", []) if layer == "mark"]

    def weight(theme: str) -> int:  # biggest first, so hojd/mark start immediately
        return -sum(p.stat().st_size for p, _ in plan[theme]) * len(plan[theme])

    network_files = [p for p in nvdb or [] if nvdb_network.has_network(p)]
    # The theme with the routable layers joins its paths to the NVDB network in one job (#113).
    joined = next((t for t in plan if any(lr in network.LAYERS for _, lr in plan[t])), None)
    with ProcessPoolExecutor(max_workers=jobs or os.cpu_count()) as ex:
        futures = {
            t: ex.submit(
                convert_theme,
                t,
                plan[t],
                region,
                out_dir,
                nvdb,
                mark,
                network_files if t == joined else None,
            )
            for t in sorted(plan, key=weight)
        }
        if network_files and joined is None:
            futures[NVDB_THEME] = ex.submit(convert_roadnet, region, out_dir, network_files)
        results: dict[str, ThemeStats] = {}
        for t in futures:
            done = [futures[t].result()]
            if done[0].companion:
                done.append(ThemeStats(**done[0].companion))
                done[0].companion = {}
            for s in done:
                results[s.theme] = s
                log(f"{s.theme}: {s.features} features, {s.nodes} nodes in {s.seconds}s")
                if s.street_names:
                    sn = s.street_names
                    log(f"  street names: {sn['named_share']:.1%} of {sn['km']} km road named")
                if s.road_network:
                    rn = s.road_network
                    log(
                        f"  road network: {rn['km_bil']} km car, {rn['km_cykel']} km cycle, "
                        f"{rn['km_gang']} km foot, {rn['turnbans_written']} turn bans"
                    )
                if s.junctions.get("nvdb"):
                    j = s.junctions["nvdb"]
                    log(
                        f"  joined to NVDB: {j['crossings']} crossings, {j['connectors']} "
                        f"connectors, {j.get('roads_fallback_km', 0)} km fallback roads"
                    )
    stats = [results[t] for t in THEMES if t in results]
    report = {
        "allemanskartan": __version__,
        "tag_schema": SCHEMA_VERSION,
        "peak_memory": memory.METRIC,
        "region": {"id": region.id, "bbox_3006": region.bbox},
        "nvdb": [p.name for p in nvdb or []],
        "seconds": round(time.monotonic() - t0, 2),
        "themes": [asdict(s) for s in stats],
    }
    (out_dir / "convert-report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return stats
