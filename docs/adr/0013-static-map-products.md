# 0013 – Static Garmin and web products

Accepted 2026-12-13. Records the implementation through v0.10.0 (#193).
Supersedes the GraphHopper and routing PBF proposal in [0012](0012-web-export-targets.md).
The vector, terrain and style decisions there still apply.

## Context

The first product was a Montana 700 map matching Karta 1:50 000. The same
data now drives downloads and a web planner. We need offline routing without
sending a position, search, route or track to a routing service. A website
release and a change to the Garmin style must be possible independently.

## Decision

Map-builder generates and checks static files locally. The website repository
owns distribution, client storage, browser routing, cost profiles, navigation
and UI. Only code, styles and small approved fixtures belong in this repository.
A builder release does not publish maps.

| Product | Inputs and processing | Output contract |
|---|---|---|
| Garmin base and optional regions | Topografi 50, NVDB, overview data, optional elevation grid, splitter and mkgmap | [IMG verification](0006-verify-by-decoding-img.md), [region layout](../../layout/sweden), offline/manifest.json |
| Garmin snowmobile overlay | Topografi 50 with its own family and style | [Transparent IMG](0004-snowmobile-overlay-separate-family.md). Local OSM supplement stays separate |
| Vector and style | Converted themes, Topografi 100/250/1M, Planetiler, mapping.csv and web.csv | [PMTiles and MapLibre](0012-web-export-targets.md) |
| Terrain | Elevation grid and coverage bounds | Terrain RGB PMTiles, independent of vector conversion |
| Search | Topografi 50 names, SCB boundaries and optional NVDB streets | [Prefix files and offline pack](../search-index.md) |
| Car | Converted NVDB ways, shared nodes and turn relations | [AKCG/AKCS](../car-graph.md) |
| Walking and cycling | Both converted networks and bicycle restrictions | [AKFG/AKFS](../foot-graph.md), explicit foot-graph selection |

The reusable boundary is the [tagged conversion](0003-style-independent-intermediate-and-cache.md).
The communication theme and NVDB share junction IDs within one conversion
([0010](0010-nvdb-road-routing-network.md)). Build Sweden as one network.
Garmin regions are cut from a common tile layout. Walking/cycling blocks
are cut after joining, with global IDs for that build. Never join separate
conversions by ID or mix blocks across builds. The car writer keeps the
fastest parallel arc. The walking/cycling writer retains parallel alternatives,
access flags and lengths so the client can choose costs. Both deliver separate
geometry. A route on the web need not exactly match a Garmin profile.

## Consequences

- Keep shared access and join decisions covered by conversion tests. A change
  in tag meaning requires a schema bump. Product formats have independent
  versions and consumers must reject unsupported versions.
- Input fingerprints, region, tool versions and implementation keys decide
  stage reuse. The builder version participates in the conversion key.
  A presentation change alone can reuse converted data. A data refresh can
  invalidate every consumer even when its binary format stays unchanged.
- Verify decoded device files, client-readable formats, reference routes and
  delivery consistency separately. A checksum cannot prove connectivity.
  Phone memory and offline navigation are website checks.
- [Refresh procedure](../data-refresh.md) and [benchmarks](../benchmarks/README.md)
  record operational costs. Keep previous deliveries available until acceptance.
