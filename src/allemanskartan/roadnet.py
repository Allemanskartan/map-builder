"""NVDB links → routable OSM ways for the road routing network (issue #112, ADR-0009 target).

Input is the network from `nvdb_network.read`; output is plain data the converter writes:
nodes (EPSG:3006), ways with `lm:*` tags and turn restrictions.

- Every link becomes one or more ways in link-sequence direction, split where the tags
  change along it (net type, forbidden direction, speed, class, motorway, name, ferry,
  bridge, municipality). Links share a node exactly where NVDB has a node, so
  grade-separated crossings have no junction.
- Forbidden direction `Med` (along the sequence) → `oneway=-1`, `Mot` → `oneway=yes`.
- Speed: the lowest limit over both directions; walking pace (`gångfart`) is 5 km/h, and so
  is the speed on pedestrian streets, walking-pace zones and roads banned to through
  traffic (#141). That is a routing speed; the posted limit of each direction of travel is
  kept apart in `lm:hastighet_fram` (along the way) and `lm:hastighet_bak` (against it), with
  `lm:hastighet_<side>_villkor=yes` where NVDB has a deviating limit at certain times or for
  certain vehicles (#200).
- Traffic bans on all vehicles or all motor vehicles in both directions close the way
  (`lm:stangd=fordon|motorfordon`, #140); a ban on all vehicles in one direction is a
  one-way street.
- A road barrier that stops cars (NVDB Vaghinder: locked gate or boom, fixed gate or cycle
  chicane, bollards, concrete or stone blocks, track-width barrier; #201) closes a short
  piece of the car network around it to motor vehicles (`lm:stangd=motorfordon`,
  `lm:hinder=<type>`), so the ways on either side stay open and walking and cycling pass.
  A yielding gate (`eftergivlig grind`) and `övrigt` stay open.
- Roundabouts (NVDB Cirkulationsplats) get `junction=roundabout` (#142); ramps (link role
  `Gren` of a numbered road) get `lm:ramp=yes`.
- Road numbers (#143) name a way without a street name, and a motorway or motortrafikled
  even with one (`name`, `ref`).
- A turn ban becomes a restriction from the way of the `from` sequence ending at the via
  node to the way of the `to` sequence starting there. The via node is where travel ends on
  the from range and starts on the to range (NVDB's FROM/TO_DIRECTION, #127); a ban whose
  ways do not meet there is left out rather than put at the other end. Its type (`no_left_turn`,
  `no_right_turn`, `no_straight_on`, `no_u_turn`) comes from the turn angle, because mkgmap
  drops a restriction whose type does not match the angle (#105).

Tags (`docs/tag-schema.md`): `lm:l=nvdb_vag`, `lm:net=bil|cykel|gang`, `oneway`,
`maxspeed`, `lm:hastighet_fram|bak[_villkor]`, `lm:klass` (functional road class 0–9),
`lm:motorvag=motorvag|motortrafikled`,
`name`, `ref`, `junction=roundabout`, `lm:ramp=yes`, `lm:stangd=fordon|motorfordon`,
`lm:hinder=<barrier type>`, `lm:farja=yes`,
`lm:bro=<Konstruktion>`, `lm:kommun`, `lm:lan` (municipality and county, for the device's
address search).
"""

from __future__ import annotations

import math
from array import array
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import shapely

from .nvdb_network import Network
from .street_names import CITY_TAG, REGION_TAG

LAYER = "nvdb_vag"
NETS = {"bilnät": "bil", "cykelnät": "cykel", "gångnät": "gang"}
EXCEPT = {
    "buss": "bus",
    "cykel": "bicycle",
    "moped": "moped",
    "moped klass II": "moped",
    "fordon i linjetrafik": "psv",
    "taxi": "taxi",
    "transporter": "delivery",
}
TURN_STRAIGHT, TURN_U = 45.0, 150.0  # degrees
EPS = 1e-9
# Shortest piece of a link, in metres. Shorter pieces (an attribute extent ending a hair
# from a link end or another extent) gave zero-length ways that mkgmap drops, which cut the
# network: thousands of breaks, among them the Norra länken exit at Värtan (#120).
MIN_PIECE_M = 2.0
# Walking pace (NVDB "gångfart"), and the speed for cars on pedestrian streets, walking-pace
# zones and roads banned to through traffic (#141): the lowest speed class, so the device
# uses them near the destination only. They stay open: a car may cross a pedestrian street
# and drive to an address on it.
WALKING_PACE = 5
# NVDB barrier types (Vaghinder.Hindertyp) that stop a car (#201). A yielding gate opens
# for traffic, and `övrigt` says nothing about cars.
CAR_BARRIERS = frozenset(
    {
        "låst grind eller bom",
        "ej öppningsbar grind eller cykelfålla",
        "pollare",
        "betonghinder",
        "stenhinder",
        "spårviddshinder",
    }
)


@dataclass(slots=True)
class Way:
    nodes: list[int] | array  # an array("q") when built from NVDB (#211)
    tags: dict[str, str]
    seq: str
    m0: float
    m1: float


class Coords:
    """Node coordinates in EPSG:3006 by node number 1, 2, …

    Two float arrays: all of Sweden has tens of millions of nodes, too many for a dict of
    tuples (#211). `xy[n]` is node n's (x, y); setting the node after the last adds one.
    """

    __slots__ = ("x", "y")

    def __init__(self) -> None:
        self.x = array("d")
        self.y = array("d")

    def __len__(self) -> int:
        return len(self.x)

    def __getitem__(self, n: int) -> tuple[float, float]:
        if not 1 <= n <= len(self.x):
            raise KeyError(n)
        return (self.x[n - 1], self.y[n - 1])

    def __setitem__(self, n: int, xy) -> None:
        if n == len(self.x) + 1:
            self.x.append(float(xy[0]))
            self.y.append(float(xy[1]))
        elif 1 <= n <= len(self.x):
            self.x[n - 1], self.y[n - 1] = float(xy[0]), float(xy[1])
        else:
            raise KeyError(n)

    def take(self, nodes) -> np.ndarray:
        """The coordinates of the given nodes, one row each."""
        i = np.asarray(nodes, dtype=np.int64).reshape(-1) - 1
        x = np.frombuffer(self.x, dtype=np.float64) if len(self.x) else np.empty(0)
        y = np.frombuffer(self.y, dtype=np.float64) if len(self.y) else np.empty(0)
        return np.column_stack([x[i], y[i]])


@dataclass
class RoadNet:
    xy: Coords = field(default_factory=Coords)  # node → EPSG:3006
    ways: list[Way] = field(default_factory=list)
    restrictions: list[tuple[int, int, int, dict[str, str]]] = field(default_factory=list)
    stats: Counter = field(default_factory=Counter)
    correction_report: dict = field(default_factory=dict)

    def line(self, way: Way) -> shapely.LineString:
        return shapely.LineString(self.xy.take(way.nodes))


def _speed(values) -> int | None:
    kmh = [
        WALKING_PACE if v == "gångfart" else int(v)
        for _, v in values
        if str(v).isdigit() or v == "gångfart"
    ]
    return min(kmh) if kmh else None


ALONG, AGAINST = ("Med", "Med och mot"), ("Mot", "Med och mot")


def _posted(values, directions) -> str | None:
    """The posted limit in one direction of travel (#200): the value of the speed rows that
    apply to it (km/h, `gångfart` or `varierande`), `konflikt` where they disagree, or None
    where there is no row."""
    found = {str(v) for d, v in values if d in directions}
    if not found:
        return None
    return found.pop() if len(found) == 1 else "konflikt"


def _tags(net: Network, seq: str, m: float) -> dict[str, str] | None:
    nets = {v for _, v in net.at(seq, m, "net")}
    if not nets:
        return None
    t = {"lm:l": LAYER, "lm:net": next(NETS[n] for n in NETS if n in nets)}
    dirs = {d for d, _ in net.at(seq, m, "forbidden")}
    if dirs == {"Med"}:
        t["oneway"] = "-1"
    elif dirs == {"Mot"}:
        t["oneway"] = "yes"
    speed = _speed(net.at(seq, m, "speed"))
    if any(net.at(seq, m, k) for k in ("pedestrian", "walkzone", "throughban")):
        speed = min(speed or WALKING_PACE, WALKING_PACE)
    if speed:
        t["maxspeed"] = str(speed)
    # The posted limit per direction, apart from the routing speed above (#200).
    posted = net.at(seq, m, "speed")
    cond = net.at(seq, m, "speedcond")
    for side, directions in (("fram", ALONG), ("bak", AGAINST)):
        value = _posted(posted, directions)
        if value:
            t[f"lm:hastighet_{side}"] = value
        if any(d in directions for d, _ in cond):
            t[f"lm:hastighet_{side}_villkor"] = "yes"
    closed = _closed(net.at(seq, m, "trafficban"))
    if closed:
        t["lm:stangd"] = closed
    elif dirs == set():
        one = _one_way_ban(net.at(seq, m, "trafficban"))
        if one:
            t["oneway"] = one
    if net.at(seq, m, "roundabout"):
        t["junction"] = "roundabout"
    elif net.at(seq, m, "ramp"):
        t["lm:ramp"] = "yes"
    classes = [int(v) for _, v in net.at(seq, m, "class") if v.isdigit()]
    if classes:
        t["lm:klass"] = str(min(classes))
    if net.at(seq, m, "motorway"):
        t["lm:motorvag"] = "motorvag"
    elif net.at(seq, m, "motortrafikled"):
        t["lm:motorvag"] = "motortrafikled"
    names = sorted(v for _, v in net.at(seq, m, "name") if v)
    numbers = sorted({v for _, v in net.at(seq, m, "roadnumber") if v}, key=_number_order)
    # The road number names a road without a street name, and a motorway or
    # motortrafikled even with one, so a road keeps one name through its interchanges (#143).
    if numbers and (not names or "lm:motorvag" in t):
        t["name"] = numbers[0]
        t["ref"] = numbers[0]
    elif names:
        t["name"] = names[0]
    if net.at(seq, m, "ferry"):
        t["lm:farja"] = "yes"
    bridge = sorted(v for _, v in net.at(seq, m, "bridge"))
    if bridge:
        t["lm:bro"] = bridge[0]
    for kind, tag in (("kommun", CITY_TAG), ("lan", REGION_TAG)):
        place = sorted(v for _, v in net.at(seq, m, kind) if v)
        if place:
            t[tag] = place[0]
    return t


def _closed(bans) -> str | None:
    """`lm:stangd` from traffic bans in both directions (#140): fordon or motorfordon."""
    both = {v for d, v in bans if d in ("Med och mot", "")}
    if "fordon" in both:
        return "fordon"
    if "motordrivna fordon" in both:
        return "motorfordon"
    return None


def _one_way_ban(bans) -> str | None:
    """A ban on all vehicles in one direction is a one-way street (#140).

    A one-direction ban on motor vehicles only is left out: `oneway` would close the
    direction to cyclists as well.
    """
    dirs = {d for d, v in bans if v == "fordon"}
    if dirs == {"Med"}:
        return "-1"
    if dirs == {"Mot"}:
        return "yes"
    return None


def _number_order(number: str) -> tuple:
    """European roads first, then lower numbers (national before county roads)."""
    return (
        not number.startswith("E"),
        int(number.lstrip("E")) if number.lstrip("E").isdigit() else 9999,
        number,
    )


def _merge_close(cuts: list[float], m0: float, m1: float, length: float) -> list[float]:
    """Cut positions with no piece shorter than MIN_PIECE_M; the link ends are kept."""
    gap = MIN_PIECE_M / length * (m1 - m0) if length > 0 else 0.0
    out = [m0]
    for m in cuts:
        if m0 + EPS < m < m1 - EPS and m - out[-1] >= gap and m1 - m >= gap:
            out.append(m)
    return [*out, m1]


def _piece(coords: np.ndarray, f0: float, f1: float) -> np.ndarray:
    """Coordinates of a line between normalised positions f0 < f1."""
    d = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(coords, axis=0).T))])
    a, b = f0 * d[-1], f1 * d[-1]

    def at(s):
        i = min(int(np.searchsorted(d, s, side="right")) - 1, len(d) - 2)
        t = (s - d[i]) / (d[i + 1] - d[i]) if d[i + 1] > d[i] else 0.0
        return coords[i] + t * (coords[i + 1] - coords[i])

    inner = coords[(d > a + EPS) & (d < b - EPS)]
    return np.vstack([at(a), inner, at(b)])


def build(net: Network) -> RoadNet:
    out = RoadNet(correction_report=net.correction_report)
    node_of: dict[str, int] = {}
    by_seq: dict[str, list[int]] = {}  # seq → way indices
    # Equal tags are one dict, shared by the ways that have them (#211): no one changes a
    # way's tags once it is built.
    known: dict[tuple, dict[str, str]] = {}

    def shared(tags: dict[str, str] | None) -> dict[str, str] | None:
        return None if tags is None else known.setdefault(tuple(tags.items()), tags)

    def new_node(xy) -> int:
        n = len(out.xy) + 1
        out.xy[n] = xy
        return n

    def nvdb_node(oid: str, xy) -> int:
        if oid not in node_of:
            node_of[oid] = new_node(xy)
        return node_of[oid]

    for link in net.links:
        coords = shapely.get_coordinates(link.line)
        if len(coords) < 2 or link.m1 - link.m0 < EPS:
            continue
        cuts = {link.m0, link.m1}
        span = link.m1 - link.m0
        barriers = []  # (measure, type) of barriers on this link that stop cars (#201)
        for m0, m1, kind, _, value in net.extents.get(link.seq, ()):
            if kind == "barrier":
                if value in CAR_BARRIERS and link.m0 - EPS <= m0 <= link.m1 + EPS:
                    barriers.append((m0, value))
                continue
            cuts.update(m for m in (m0, m1) if link.m0 + EPS < m < link.m1 - EPS)
        # A barrier closes a piece of MIN_PIECE_M on each side of it, so the piece is not
        # merged away and the ways beyond it keep their own tags.
        half = MIN_PIECE_M / link.line.length * span if link.line.length > 0 else 0.0
        for m, _ in barriers:
            cuts.update(x for x in (m - half, m + half) if link.m0 + EPS < x < link.m1 - EPS)
        cuts = _merge_close(sorted(cuts), link.m0, link.m1, link.line.length)
        pieces: list[list] = []  # [p0, p1, tags]; neighbours with the same tags are joined
        for p0, p1 in zip(cuts, cuts[1:], strict=False):
            if p1 - p0 < EPS:
                continue
            tags = _tags(net, link.seq, (p0 + p1) / 2)
            if tags is not None and tags["lm:net"] == "bil":
                here = sorted({v for m, v in barriers if p0 - EPS <= m <= p1 + EPS})
                if here:
                    tags = {**tags, "lm:stangd": tags.get("lm:stangd", "motorfordon")}
                    tags["lm:hinder"] = here[0]
            tags = shared(tags)
            if pieces and pieces[-1][2] == tags and pieces[-1][1] >= p0 - EPS:
                pieces[-1][1] = p1
            else:
                pieces.append([p0, p1, tags])
        first = nvdb_node(link.n0, coords[0])
        last = nvdb_node(link.n1, coords[-1])
        prev = first
        for p0, p1, tags in pieces:
            end_of_link = p1 >= link.m1 - EPS
            if tags is None:
                out.stats["no_net_pieces"] += 1
                prev = None
                continue
            pc = _piece(coords, (p0 - link.m0) / span, (p1 - link.m0) / span)
            start = prev if prev is not None else new_node(pc[0])
            end = last if end_of_link else new_node(pc[-1])
            ids = array("q", [start, *(new_node(c) for c in pc[1:-1]), end])
            out.ways.append(Way(ids, tags, link.seq, p0, p1))
            by_seq.setdefault(link.seq, []).append(len(out.ways) - 1)
            length = float(np.hypot(*np.diff(pc, axis=0).T).sum()) / 1000
            out.stats[f"km_{tags['lm:net']}"] += length
            if "oneway" in tags:
                out.stats["km_oneway"] += length
            if "lm:hinder" in tags:
                out.stats["barrier_pieces"] += 1
            prev = end

    def overlaps(w: Way, m0: float, m1: float) -> bool:
        """The way covers part of [m0, m1], not just an end point of it (#127)."""
        if m1 - m0 < EPS:  # a ban range of (almost) zero length: any way that touches it
            return w.m0 < m1 + EPS and w.m1 > m0 - EPS
        return w.m0 < m1 - EPS and w.m1 > m0 + EPS

    for fseq, f0, f1, tseq, t0, t1, ex, *dirs in net.turnbans:
        out.stats["turnbans"] += 1
        fdir, tdir = (*dirs, None, None)[:2]
        fw = [i for i in by_seq.get(fseq, ()) if overlaps(out.ways[i], f0, f1)]
        tw = [i for i in by_seq.get(tseq, ()) if overlaps(out.ways[i], t0, t1)]
        found = guess = None
        for i in fw:
            a = out.ways[i]
            # Travel ends on the from range and starts on the to range (NVDB's
            # FROM/TO_DIRECTION, #127): direction 1 runs along the sequence, 2 against it.
            if fdir == 1:
                into = {a.nodes[-1]} if abs(a.m1 - f1) < EPS else set()
            elif fdir == 2:
                into = {a.nodes[0]} if abs(a.m0 - f0) < EPS else set()
            else:
                into = {a.nodes[0], a.nodes[-1]}
            for j in tw:
                if i == j and (fdir is None or tdir is None):
                    continue  # a U-turn on one way needs the directions to find its end
                b = out.ways[j]
                if tdir == 1:
                    out_of = {b.nodes[0]} if abs(b.m0 - t0) < EPS else set()
                elif tdir == 2:
                    out_of = {b.nodes[-1]} if abs(b.m1 - t1) < EPS else set()
                else:
                    out_of = {b.nodes[0], b.nodes[-1]}
                if shared := into & out_of:
                    found = (i, shared.pop(), j)
                elif {a.nodes[0], a.nodes[-1]} & {b.nodes[0], b.nodes[-1]}:
                    guess = (i, j)
        if found is None and guess is not None:
            out.stats["turnbans_wrong_end"] += 1  # the ways meet, but not where NVDB says
            continue
        if found is None:
            out.stats["turnbans_unmatched"] += 1
            continue
        i, via, j = found
        tags = {"type": "restriction", "restriction": turn_kind(out, i, via, j)}
        exc = sorted({EXCEPT[e] for e in ex.split(";") if e in EXCEPT})
        if exc:
            tags["except"] = ";".join(exc)
        out.restrictions.append((i, via, j, tags))
        out.stats["turnbans_written"] += 1
    out.stats["ways"] = len(out.ways)
    out.stats["nvdb_corrections"] = len(net.corrected)  # known NVDB errors dropped (#199)
    return out


def turn_kind(net: RoadNet, fw: int, via: int, tw: int) -> str:
    """OSM restriction type for the turn from way fw over node via onto way tw."""
    f, t = net.ways[fw].nodes, net.ways[tw].nodes
    a = net.xy[f[-2]] if f[-1] == via else net.xy[f[1]]
    b = net.xy[t[1]] if t[0] == via else net.xy[t[-2]]
    v = net.xy[via]
    h_in = math.atan2(v[1] - a[1], v[0] - a[0])
    h_out = math.atan2(b[1] - v[1], b[0] - v[0])
    turn = math.degrees((h_out - h_in + math.pi) % (2 * math.pi) - math.pi)  # + = left
    if abs(turn) <= TURN_STRAIGHT:
        return "no_straight_on"
    if abs(turn) >= TURN_U:
        return "no_u_turn"
    return "no_left_turn" if turn > 0 else "no_right_turn"
