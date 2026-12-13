# Walking and cycling routing blocks v1 (#188)

```sh
uv run allemanskartan build --region sweden --products foot-graph \
  --nvdb-dir ~/.cache/allemanskartan/nvdb/sverige6 --out dist/routes
uv run python -m allemanskartan.foot_check dist/routes/web/foot-graph
```

This opt-in product uses one conversion with a full NVDB network. The existing
`--web` set stays unchanged. Independently converted regions have unrelated IDs.
The [writer](../src/allemanskartan/foot_graph.py) joins by PBF node ID, splits
at endpoints and shared IDs and assigns global Morton-ordered node IDs before
cutting blocks of up to 32,768 nodes. Parallel edges survive, including a trail
along a road. Single-junction self loops are omitted. No grade crossing is
inferred. The website owns publication, offline storage, profiles and routing.

## Manifest and lookup

Read UTF-8 `web/foot-graph/foot-graph.json`. Check version 1. CLI builds
record built (UTC date), sources (region, conversion cache key and NVDB dates),
shape_tolerance_m and counts (nodes, arcs, edges, bans, exempt bicycle
relations, unmatched_or_inaccessible relations, rounded km and binary byte
totals). Use the manifest digest as the release ID. IDs start at zero and
are stable within this set only. Install atomically, retaining only files with
matching SHA-256. A missing block means incomplete coverage.

Each entry in blocks has the first global node, arc and edge IDs, a node bbox
[west,south,east,north] in WGS84 microdegrees, and graph and shape descriptors
(file, bytes, sha256 of raw bytes). Names use the first node as eight lower-case
hex digits with .akfg or .akfs. Find the last entry whose respective start
is at most the ID. The next start or total is the exclusive end. Empty edge
ranges are possible. Bboxes may overlap. Fetch another graph block when the
frontier requires its nodes. Fetch shape blocks only for the chosen path.

All integers are little-endian. Reject unsupported magic or version, truncated
or extra bytes, inconsistent starts, counts, checksums and out-of-range IDs.

### AKFG

32-byte header, ASCII AKFG then seven u32 values (version 1, first node, N
local nodes, first arc, M local arcs, B local bike bans, reserved zero).
Columns follow without padding.

| Column | Type | Count |
|---|---|---:|
| Latitude then longitude, separate arrays in microdegrees | i32 | N each |
| Local CSR offsets from 0 to M, nondecreasing | u32 | N+1 |
| Global head node | u32 | M |
| Length, decimetres along original line, minimum 1 | u32 | M |
| Global edge ID for geometry | u32 | M |
| Forbidden incoming and outgoing **global** arc IDs, interleaved pairs | u32 | 2B |
| Flags | u8 | M |
| Class | u8 | M |

Outgoing arcs for local node i occupy offsets[i] through offsets[i+1] exclusive.
Add first arc to get global IDs. Bike bans live with the outgoing arc at its
via node, sorted by outgoing then incoming. Keep incoming arc state at restricted
nodes, including when it comes from another block. Check both arcs are bike
accessible and the incoming head equals the outgoing tail. Walking ignores bans.

Flags use bit 0 walk, 1 bike, 2 ferry, 3 reverse geometry. Bits 4–6 encode
surface (0 unknown, 1 asphalt, 2 paved, 3 gravel, 4 unpaved, 5 ground/dirt).
Bit 7 reserved. Current conversion lacks a systematic surface field.
Classes 0–9 are NVDB roads (missing class falls back to 9), 10 foot, 11 cycle,
12 connector, 13–21 residual Topografi 1803–1811 in order. Classes 22–28
are 1623 cycle, 1624 path, 1625 lit track, 1628 tractor road, 1842 park,
1846 hiking and 1847 mixed hiking/winter. Class 28 signals the seasonal
designation. Winter-only 1848 is excluded. No times or elevation are encoded.

See the [access matrix](benchmarks/2026-12-13-foot-bike.md#access-proposal).
Use flags for permission. One-way direction affects bicycles only. The writer
honours bicycle exceptions to permanent vehicle turn bans. Missing and
inaccessible relation endpoints share a counter. Access says nothing about
rideability, current trail conditions or ferry timetables.

### AKFS

24-byte header, ASCII AKFS then five u32 values (version 1, first edge, E local
edges, C count bytes, D data bytes). Read E unsigned LEB128 byte lengths in
exactly C bytes. Prefix sums locate shapes in the following D bytes and must
end at D. Each shape contains zero or more pairs of zigzag LEB128 deltas,
latitude then longitude in microdegrees, decoded as (x >>> 1) XOR -(x & 1).
Accumulate from the forward tail. Interior points only, simplified at 5 m.
For reverse travel start decoding at the arc head, then reverse the resulting
point order. Add both endpoints. Each edge has one arc in each orientation.

## Synthetic interchange check

```sh
uv run python tests/unit/test_foot_graph.py dist/sample188
uv run pytest -q tests/unit/test_foot_graph.py
```

Use a new empty directory. [Generator and assertions](../tests/unit/test_foot_graph.py)
write five blocks in `dist/sample188/foot-graph`. Expect 10 nodes, 16 arcs,
8 edges and bike ban (2,5). Node 1 (59,18) to node 3 (59,18.02) walks via
arcs [2,5] and bikes via [1,5] because the direct turn is banned. Arc 2
has flags 55 (walk, bike, ferry, gravel). Arc 1 has one interior point with
deltas [1000,5000]. Node 3 to 4 is walking only. Nodes 4 and 5 are disconnected.
The test compares the same routes with one block and checks a corrupt file.
The [offline checker](../src/allemanskartan/foot_check.py) loads all blocks
and computes distance only. Its four geographic probes target Sweden.

[Sweden v1 measurements and pending device checks](benchmarks/2026-12-13-foot-v1.md)
