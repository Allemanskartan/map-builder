# Car routing graph for the website

`build --products car-graph` writes a road graph for routing by car to `<out>/web/car-graph/`. The
website loads it into typed arrays and finds routes in the browser, with or without a network, so no
routing server runs (#182, allemanskartan.se #79 and #80). `--web` includes it when `--nvdb-dir` is
given.

```bash
uv run allemanskartan build --region sweden --products car-graph \
  --nvdb-dir ~/.cache/allemanskartan/nvdb/sverige7 --out dist/web
```

The graph is the NVDB road network that the Garmin map routes on (ADR-0010): the convert stage's
`nvdb_vagnat.osm.pbf`, whose ways use the join nodes in `kommunikation.osm.pbf`. Web and device
therefore drive on the same roads, with the same one-way streets, closures and turn bans. A build of
Sweden reuses the conversion of the map build, and the graph itself takes about 40 s. Without a
cached conversion, the whole build took 17 minutes, with a 10.7 GB peak (2026-12-11).

Build Sweden as one region. Regions are converted on their own and their node ids are unrelated,
so the graph of several regions is several networks with no road between them.

## What is in it

| | Sweden, 2026-12-11 |
|---|---:|
| Car ways read (`lm:net=bil`) | 2,990,199 |
| Left out, closed to motor vehicles (`lm:stangd`) | 8,714 |
| Nodes | 2,685,432 |
| Arcs | 5,754,024 |
| Road | 645,832 km |
| Turn bans (`type=restriction` → arc pairs) | 1,603 |
| Ferry lines | 71 |
| Roundabout ways (`junction=roundabout`), 2026-12-15 | 20,394 |
| Roundabout arcs | 20,571 |
| Roundabouts (connected roundabout arcs) | 4,003, of which 3,943 a one-way ring |
| Shape points after simplification (5 m) | 4,489,896 |
| `car-graph.bin` | 84 MB, 27 MB with Brotli |
| `car-shape.bin` | 23 MB, 15 MB with Brotli |

- **Nodes** are the points where a way ends or meets another way. Points that only shape a road are
  not nodes. The nodes are stored in Morton (Z-order) order, so that nearby nodes sit close
  together in the file.
- **Arcs** run in the direction of travel: two for a two-way road, one for a one-way road
  (`oneway=yes` along the way, `-1` against it). Of two parallel arcs between the same nodes, only
  the faster one is kept. A closed way whose only node is its start is left out.
- **Road barriers** (#201). A locked gate or boom, a fixed gate or cycle chicane, bollards,
  concrete or stone blocks and track-width barriers in NVDB (`Vaghinder`) close a piece of about
  4 m around the barrier (`lm:stangd=motorfordon`, `lm:hinder`), so no arc crosses it and the road
  on either side stays in the graph. Yielding gates and `övrigt` stay open. It needs an extract
  made after #201.
- **Known NVDB errors** (#199). `nvdb_corrections` lists NVDB rows that contradict the local traffic
  regulation in Transportstyrelsen's register (RDT), each with its issue and regulation. They are
  dropped when the network is read, before any tag is set. The first is Sandavägen in Upplands
  Väsby, where NVDB bans all motor vehicles from through traffic but the regulation only heavy
  trucks. Add an entry only with the regulation's text as evidence, and remove it once the
  current NVDB delivery no longer has the row.
- **Time** per arc in deciseconds: length / (`maxspeed` × `CLASS_FACTOR[lm:klass]`). A car keeps
  below the limit, more so on small roads: 0.95 of it on class 0 and 0.6 on class 9. A way with no
  `maxspeed` counts as 50 km/h. Walking pace, pedestrian streets and roads banned to through
  traffic are 5 km/h in the tags (ADR-0010), so a route uses them only at its ends.
- **Ferries.** Ferry ways that share a node form a line. Its speed depends on the line's length,
  and boarding from a node with a land road adds a wait:

  | Line | Speed | Wait |
  |---|---:|---:|
  | under 5 km | 12 km/h | 10 min |
  | 5–20 km | 20 km/h | 15 min |
  | 20–50 km | 35 km/h | 30 min |
  | 50 km and more | 50 km/h | 30 min |

  Lines abroad (Trelleborg, Ystad, Karlskrona, Kapellskär, Umeå, Strömstad) end on a pier outside
  the network. Routes do not use them, because nothing lies beyond.
- **Turn bans.** A restriction *from* way *via* node *to* way becomes every pair (arc into the via
  node on the from way, arc out of it on the to way). `only_*` bans every other arc out instead. Of
  2,042 restrictions:
  - 107 name a way that is not in the graph: it is closed, or it is a cycle or foot way.
  - 331 ban a turn that the one-way streets already forbid.
- **Roundabouts** (#203). Arcs on a way that NVDB marks as *Cirkulationsplats*
  (`junction=roundabout`, #142) carry the *roundabout* flag, so the site can say one thing for a
  roundabout and count its exits. See [Roundabouts](#roundabouts) below.
- **Ramps** (#202). Arcs on a way that NVDB marks with the link role *Gren* of a road number
  (`lm:ramp=yes`, #143) carry the *ramp* flag, so the site can tell an exit or a fork from a bend in
  the road. See [Ramps](#ramps) below.
- **Shape.** The road between two nodes, simplified with Douglas–Peucker at 5 m, so the route line
  follows the bends. The full shape was 36.6 M points, 68–105 MB with Brotli. The site works out
  distance from the shape: the error from simplifying is well under 1 %.

## Format

All numbers are little-endian. Coordinates are WGS84 in millionths of a degree (`int32`, about
0.1 m), latitude first.

### `car-graph.bin`

| Field | Type | Count |
|---|---|---|
| magic `AKCG` (`0x47434B41`) | `uint32` | 1 |
| version, 1 | `uint32` | 1 |
| N nodes, M arcs, B bans, 0 | `uint32` | 4 |
| latitude | `int32` | N |
| longitude | `int32` | N |
| first arc of each node, then M | `uint32` | N + 1 |
| head node of each arc | `uint32` | M |
| time | `uint32`, deciseconds | M |
| bans: from arc, to arc, sorted | `uint32` × 2 | B |
| flags | `uint8` | M |

Arcs are a compressed sparse row: the arcs out of node `n` are `first[n] … first[n+1] − 1`. The
flags are bit 0 *ferry*, bit 1 *motorway or motortrafikled*, bit 2 *twin* (see below) and bit 3
*roundabout* (#203) and bit 4 *ramp* (#202). Bits 5–7 are free. The flags come last, so the
`uint32` fields stay aligned.

A reader ignores bits it does not know, so the roundabout and ramp flags needed no new version: an
older site reads a new graph as before, and a newer site reads an older graph (no bit 3 or 4) as one
without roundabouts or ramps and falls back to its turn arrows. This holds for a graph saved for
offline use too: a site that finds a saved graph without bit 4 routes on it and gives no ramp
instructions until a newer graph is saved. Data that does not fit in the flags, such as posted
speeds per direction (#200), needs a new array and so a new version.

### `car-shape.bin`

| Field | Type | Count |
|---|---|---|
| magic `AKCS` (`0x53434B41`) | `uint32` | 1 |
| version, 1 | `uint32` | 1 |
| M arcs, C bytes of counts, D bytes of data, 0 | `uint32` | 4 |
| bytes of each arc's shape | LEB128 | M values in C bytes |
| shapes | bytes | D |

An arc's shape is its inner points in the direction of travel, without the nodes at its ends. Each
point is two values, latitude then longitude, written as the difference from the previous point:
the first point from the arc's tail node. Each value is zigzag encoded (`(v << 1) ^ (v >> 63)`) and
written as LEB128. An arc with the *twin* flag has no bytes of its own. Its shape is that of the
arc from its head to its tail (there is only one), read backwards.

### `car-graph.json`

```json
{
 "version": 1,
 "built": "2026-12-11",
 "sources": {"nvdb": ["2026-11-17"]},
 "files": {"car-graph.bin": 84024252, "car-shape.bin": 23139334},
 "counts": {"nodes": 2685432, "arcs": 5754024, "edges": 2974133, "bans": 1603, "km": 645832},
 "speed": {"class_factor": [0.95, "…"], "default_kmh": 50, "ferry": [{"from_km": 0, "kmh": 12, "wait_min": 10}, "…"]},
 "shape_tolerance_m": 5.0
}
```

## Roundabouts

The graph keeps only which arcs run on a roundabout. With the topology, the one-way streets and the
turn bans that is enough to tell entry, circulation and departure, so nothing else is stored. The
site works it out for a route; this is the rule it follows.

1. In the route's arcs, a **circulation** is a run of arcs with the roundabout flag. The arc before
   it is the **entry**, the arc after it the **exit**.
2. The **exits passed** are counted at each node between the first and the last arc of the
   circulation: every arc out of the node without the flag that is not banned after the
   circulating arc into it. A road one may only drive in on has no arc out, so entry-only
   carriageways are not counted. A two-way arm counts once, and its arc in is not an exit.
   An arm can also leave at the entry node itself, where NVDB joins it to the ring at the same
   point as the road in. Rings turn anticlockwise, so an arm to the right of the ring's first arc
   (30 m out) is passed first and counts; one to the left, such as the other carriageway of the
   road in, comes last and does not (allemanskartan.se #149).
3. The exit's **number** is the exits passed plus one. Its **direction** is the angle between the
   entry and the exit.

A route that starts or ends on the circle has no entry or no exit arc: give no roundabout
instruction for it, and no arrows at its arms either.

Leave out the number, and give the roundabout and the direction only, when:

- a circulating arc has an arc the other way (the ring is tagged two-way, 174 edges in Sweden), or a
  node of the circulation has more than one way out (99 nodes in Sweden: a split exit or a slip
  road), or the chosen exit's node has another way out, or an arm at the entry node leaves less
  than 2° from the ring;
- the circulation goes all the way round, past its own entry node.

Two roundabouts with a short road between them are two circulations, with two instructions. Roads
the graph leaves out (closed to motor vehicles, bus-only) are not counted, though a driver sees
them; in such a roundabout the number can be one lower than what is seen.

A worked example, the test roundabout in `tests/unit/test_car_graph.py`: ring nodes N, W, X, S, E,
driven N → W → X → S → E → N. The west arm has an entry-only carriageway into W and an exit-only one
out of X. The turn into the north arm from the ring is banned.

| Route | Circulation | Exits passed | Instruction |
|---|---|---|---|
| south arm → S → E → east arm | S→E | none | 1st exit |
| south arm → S → E → N → W → X → west | S→E, E→N, N→W, W→X | E (east arm); N is banned; W has no way out | 2nd exit |
| east arm → E → N → W → X → S → south | E→N, N→W, W→X, X→S | X (west out); N is banned from E→N | 2nd exit |
| west in → W → X → S → E → east | W→X, X→S, S→E | X (west out), S (south arm) | 3rd exit |

On Sweden, 2026-12-15: of 4,003 roundabouts, 3,943 are a one-way ring. 3,735 of them have three or
four exits. The flag adds about 8 kB to `car-graph.bin` with Brotli (27.26 → 27.27 MB) and nothing
to the size in memory. Nodes, arcs, times, bans and shapes are the same, byte for byte, as without
it.

## Ramps

NVDB gives each part of a numbered road a link role. *Gren* is a ramp: an exit, an entrance or a
link between two roads at an interchange. The convert stage tags those ways `lm:ramp=yes` and drops
the road number from them (#143), and the graph flags their arcs with bit 4. A roundabout that is
also a ramp is a roundabout: `junction=roundabout` wins, and the arc has bit 3 only.

The flag says only that an arc runs on a ramp. Whether it leaves a road or joins one, and to where,
follows from the route:

| Route at a node | Instruction | Example |
|---|---|---|
| motorway → ramp, at a shallow fork (under 45°) | **exit** on the side of the ramp | M1 → M2 → F: *Avfart höger* |
| any other shallow fork with a ramp on either side | **keep** to the side taken | F → J: *Håll vänster* |
| ramp → motorway, no other way on | **merge** | J → M3: *Kör ut på motorvägen* |
| a fork between fast roads, no ramp (see below) | **keep** to the side taken | *Håll höger* where a numbered road bears off |
| any turn of 45–135° with another way out | an ordinary turn, ramp or not | J → local road: *Höger* |

A fork is shallow when the angle between the road in and the road out, 12 m each way, is under 45°.
The side of an exit or a keep is that of the route's arc against the one other way out, 30 m from
the node. It is not the sign of the angle, because a ramp can leave to the right of a road that
bends right. A shallow fork from an ordinary road onto a ramp is a keep and not an exit: it is
mostly the way onto an entrance from a local road.

Not every fork has a ramp. Where a motorway ends and the numbered road bears off at a shallow
fork, both branches are ordinary roads. Such a fork is a keep too (allemanskartan.se #150) when
there is exactly one other way out and

- the road in and both branches are at least 55 km/h in the graph (length over time);
- the branch not taken is no ramp, since passing an exit is no choice;
- the two branches leave within 45° of each other, 30 m out, so a side road is not a fork;
- the route's branch is not more than 5° straighter than the other, as where the road goes on
  and another bears off.

In a random sample of 296 routes (7,725 km) this added 1.9 instructions per 100 km.

Give no ramp instruction when the side cannot be told:

- there is more than one other way out: two ramps leaving at one node, or a ramp leaving where a
  side road joins;
- the two branches leave less than 2° apart 30 m out, as where two carriageways split slowly.

Not in the data:

- **Exit numbers and destinations.** NVDB has no exit number (*trafikplatsnummer*) or signposted
  destinations in the layers that are read. The site says *Avfart höger* and not *Avfart 168 mot
  Arninge*.
- **Unnumbered ramps.** The link role belongs to a road number. A ramp on a road without one, such
  as a municipal interchange, has no *Gren* and looks like any road. A shallow fork onto it gets no
  instruction.
- **Lanes.** NVDB's lane data is not read, so the site cannot say which lane to be in.

The test interchange in `tests/unit/test_car_graph.py`: a motorway M1 → M2 → M3 → M4 eastbound. An
exit ramp leaves M2 and forks at F: one branch to a local road, the other to J, from where an
entrance joins at M3. A slower road beside the exit goes back from F to M2, and a local road runs
parallel to the motorway without touching it. Only the arcs of the ramp ways are flagged: the
faster ramp arc wins the parallel pair M2 → F, the slower road's arc back is not flagged, and both
arcs of the two-way branch are, also the twin that borrows the other's shape.

On Sweden, 2026-12-15:

| | Count |
|---|---:|
| Ramp rows in the extract (`net_extent` kind `ramp`) | 22,865 |
| Ramp arcs (bit 4) | 31,183 |
| … of which also motorway or motortrafikled (bit 1) | 9,143 |
| … of which also roundabout | 0 |

The extract the docs used until now (`sverige6`, 2026-12-01 18:10) was made twelve minutes before
#143 taught the extractor to read *Gren*, so it had no ramp rows: neither the Garmin ramp type nor
this flag appeared in a build from it. Extract again before building
([data-refresh.md](data-refresh.md#3-extract-nvdb)).

The flag changes nothing else: nodes, arcs, times, bans and shapes are the same, byte for byte, as in
the graph with roundabouts, and bits 0–3 are unchanged. It adds about 13 kB to `car-graph.bin` with
Brotli (27.27 → 27.29 MB) and nothing to the size on disk or in memory.

The public C4 route of [device-testing.md](device-testing.md), Täby C → Arninge (6.3 km), gives on
the website: *Håll höger* onto the E18 entrance from the local road, *Kör ut på motorvägen*, then
*Avfart höger* at Arninge and *Håll vänster* where the exit ramp forks. C5 the other way gives *Kör
ut på motorvägen*, *Avfart höger* and *Håll höger*.

## Routing on it

The website searches on time with bidirectional Dijkstra, and needs no preprocessing. The reverse
graph is built when the file is loaded. On the spike's figures (allemanskartan.se #79), Malmö–Kiruna
took 0.2 s on a Mac and 500–700 km took about 1.5 s on an iPhone. Turn bans need a search that
remembers the arc it came in on, at least at the via nodes. In a bidirectional search, check the
ban also where the two searches meet: the arc into the meeting node from one side and the arc out of
it from the other can be a banned pair. Contraction Hierarchies would bring
queries down to milliseconds, at the cost of a larger file, if rerouting while driving needs it.
