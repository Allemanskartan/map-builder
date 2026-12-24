# Benchmarks

Reference machine: Apple M5 (10 cores), 16 GB RAM, internal SSD; data on an SMB share (NAS).
Delivery `LM2026:173692` (data 2026-10-16).

Peak memory: reports up to v0.7.0 give `max_rss_mb` (`ru_maxrss`), which macOS lowers under
memory pressure. Later reports give `peak_mb`, the peak physical footprint on macOS (see
`peak_memory` in the report). Do not compare the two directly.

## 2026-12-23 – Sweden v1.0.0

Final build from `74a52e346c4ce462c887ca73b4d39327ec8f6295` (tag `v1.0.0`) with ten workers and
`layout/sweden`. Inputs, unpacked in advance on the internal SSD: Topografi 50, 100, 250 and 1M
LM2026:190207–190210 (2026-12-18), NVDB 2026-12-15 (Värmland from an undated FileGDB) and
grid 50+ LM2026:176630.

| | v0.12.0 | v1.0.0 |
|---|---:|---:|
| Garmin build | 1,898 s | 2,022 s |
| Conversion | 898 s, 7,895 MB peak | 900 s, 8,021 MB peak |
| Compile, base map | 569 s, 4,681 MB peak | 608 s, 4,826 MB peak |
| Base map | 2,526,740,480 bytes | 2,452,226,048 bytes |
| Tiles | 514 | 178 |
| Roads / one-way / turn restrictions | 1,983,986 / 41,870 / 1,694 | 1,967,740 / 41,625 / 1,697 |
| Routing islands | 5,647 | 5,755 |
| Web build, conversion reused | 2,299 s | 2,110 s |
| Search names | 652,558 | 652,751 |

The inputs, tile layout and overview levels all changed, so the differences have no single cause.
Fewer tiles cut fewer roads in two, which lowers the road count.

`verify` passed for both maps. The overlay has 5,514 lines and 748 points. The largest RGN is
13,691,244 bytes, 18.4 % below the limit. Each tile is in exactly one of the 12 regions and
byte-identical to the national map. The vector archive has 658,309 addressed tiles, z0–14 and
11 layers. All nine products verified, all 23 route checks passed and `delivery compare` against
the accepted RC (`a609de9`) flagged no changes.

Merging the vector input used about 27 GB of swap on the 16 GB machine, and free disk fell to
12 GB. The report's peak for that step, 4,438 MB, does not show this. The Garmin build was slower
than the RC (27 min). The cause was not investigated.

The Montana and browser tests were done on the RC, not on these files. See the
[device record](../device-testing.md#2026-12-23--montana-700-v100-rc1-acceptance) and the
[full build report](https://github.com/Allemanskartan/map-builder/issues/224#issuecomment-8008727003).

[Garmin report](2026-12-23-build-sweden-v1.0.0-garmin.json) · [Web report](2026-12-23-build-sweden-v1.0.0-site.json)

## 2026-12-18 – Sweden v0.12.0

Built from main at 86b531585d991a15bcf40ddeb6c107ce1335bcde, ten workers,
layout/sweden. Same inputs as Garmin v0.11.0 (LM2026:173692, 2026-10-16,
NVDB 2026-11-17 sverige8, LM2026:174947 and grid LM2026:176630).
Web also used LM2026:174946 and LM2026:181367. No December refresh inputs.

Garmin took 1,898 s. Conversion took 898 s with a 7,895 MB peak, down
from 1,074 s and 23,724 MB in v0.11.0. Decoded 514 tiles, 1,983,986 roads,
41,870 one-way and 1,694 restrictions. 5,647 routing islands. The overlay has
5,512 lines and 748 points. Twelve offline areas. The Garmin comparison only
flagged the newly reported Sandavägen correction, matched once.

Web reused the conversion and took 2,299 s. Vector coverage matches v0.10
at 658,309 addressed tiles, z0–14 and 11 layers. Search includes 652,558 names.
All nine products verified and all 23 routing cases passed. The v0.10
comparison flags car graph changes (barriers, ramp, roundabout, speed and name
metadata), day/night styles and correction reporting. See the [Montana check](../device-testing.md#2026-12-19--sweden-v0120-release-check).

[Garmin report](2026-12-18-build-sweden-v0.12.0-garmin.json) · [Web report](2026-12-18-build-sweden-v0.12.0-site.json)

## 2026-12-17 – Conversion memory (#211)

The `kommunikation` job (Topografi 50 paths joined to the NVDB road network, with `nvdb_vagnat`
as its companion file) held the peak of the conversion: 23.7 GB in v0.11.0 on a 16 GB machine.
Same inputs as v0.11.0 (`sverige8`), measured on the reference machine.

Footprint after each stage of the job, run on its own for all of Sweden:

| Stage | Before | After |
|---|---:|---:|
| Street-name index | 1.7 GB | 1.4 GB |
| NVDB network read | 12.2 GB | 6.1 GB |
| Road network built | 19.6 GB | 7.5 GB |
| Path junctions found (peak) | 19.6 GB | 8.1 GB |
| NVDB ways written (peak) | 24.3 GB | 8.7 GB |

What took the memory, and the change:

- The network reader kept 15 million extents as tuples of fresh strings and floats in sets,
  then sorted copies, and fetched all 3.4 million link rows at once. It now reads rows one at a
  time, keeps each repeated value once and sorts in place.
- The road network kept 36 million node coordinates in a dict of tuples and the way nodes as
  lists of Python ints. They are now arrays, and equal tag dicts are shared.
- Writing the NVDB ways built sets, dicts and coordinate arrays for all 36 million nodes at once.
  It now uses arrays indexed by node number and handles a million nodes at a time.
- The street-name index keeps a 16-byte digest per line for its duplicate check, not the WKB.

A full `convert --region sweden --jobs 10`: 985 s (v0.11.0: 1,074 s), `kommunikation` peak
8,608 MB (23,724 MB). All 14 PBF files are byte for byte the same as the v0.11.0 conversion.
The next largest job is `mark` at 950 MB. The 8 GB target in PLAN §8 is not quite met.

## 2026-12-16 – Sweden v0.11.0

Built from `e02089f` (release branch: `main` at `73f3b17` plus the version number) with
`--layout layout/sweden` and ten workers. Inputs: Topografi 50 LM2026:173692 (2026-10-16), NVDB
2026-11-17 in a new extract `sverige8` (barriers, ramps and conditional speed limits; 10 min,
1.6 GB), Topografi 250 LM2026:174947 and grid 50+ LM2026:176630.
[Build report](2026-12-16-build-sweden-v0.11.0.json). Source paths shortened.

| | v0.10.0 rehearsal | v0.11.0 |
|---|---:|---:|
| Total | 2,199 s | 1,914 s |
| Conversion | 1,113 s, 22,185 MB | 1,074 s, 23,724 MB |
| Base map | 2,520,055,808 bytes, 514 tiles | 2,526,740,480 bytes, 514 tiles |
| Roads / one-way / turn restrictions | 1,859,494 / 41,611 / 1,694 | 1,983,986 / 41,870 / 1,694 |
| NVDB ways in the conversion | 3,604,049 | 3,730,584 |
| Routing islands | 5,647 | 5,647 |
| Region files | 2,424,126,235 bytes | 2,430,909,212 bytes |

The extra roads are mostly the short pieces either side of road barriers (#201) and ways that end
where only the posted limit changes (#200). `delivery verify` passed. `delivery compare` against
the v0.9.0 delivery found no change above 5 %. The Sweden car graph from the same extract
(`dist/web-200`, 2026-12-16) is described in [car-graph.md](../car-graph.md#posted-limits).

## 2026-12-13 – Sweden v0.10.0 rehearsal (#194)

Built from an archive of `1555421`. The tag `292bc9c` differs only in the
integration assertion for versioned names longer than 20 characters. Inputs
were the existing Topografi 50 LM2026:173692 (2026-10-16), NVDB sverige6
(2026-11-17), Topografi 100/250/1M LM2026:174946/174947/181367 and grid 50+
LM2026:176630. Ten workers. A separate two-worker Täby and Storuman smoke
test overlapped the Garmin build, so timings are indicative. No unmapped
Topografi 50 object types or missing column warnings.

[Garmin report](2026-12-13-build-sweden-v0.10-garmin.json) ·
[Web report](2026-12-13-build-sweden-v0.10-site.json). Source paths shortened.

| Stage | Result |
|---|---|
| Garmin with layout/sweden | 2,199 s, including cold conversion 1,113 s and DEM 85 s |
| Conversion footprint reported by the build | 22,185 MB, above the 8 GB target |
| Base and overlay | 2,520,055,808 and 902,144 bytes, both decoded successfully |
| Base routing | 1,859,494 roads, 41,611 one-way, 1,694 turn restrictions, 5,647 routing islands |
| Regions | 12 plus shared overlay. All IMG descriptions contain 0.10.0 |
| Web, conversion reused | 2,104 s for vector, style, terrain, search, car-graph and foot-graph |
| PMTiles headers | 658,309 vector tiles z0–14 and 9,849 WebP terrain tiles z0–11 |
| Search | 652,558 names, 6,916 JSON files plus pack |
| Car graph | 2,685,432 nodes, 5,754,024 arcs, 1,603 turn pairs |
| Walking and cycling | 4,744,168 nodes, 13,270,308 arcs. All eight [distance checks](2026-12-13-foot-v1.md) matched |

The delivery prototype at `a7f9da0` verified SHA-256 for 7,234 files across
nine products. Comparing the Garmin subset to the v0.9.0 delivery at zero
tolerance changed only the recorded offline total (+1 byte in manifest.json).
This compares metrics, not file identity. The two municipality dev images
also passed decode verification. The disconnected municipal networks are
unsuitable for testing regional routing.

This rehearsed builds and verification from existing extracts. New deliveries,
device acceptance of these new files and website deployment remain separate.
No map data was published.

## 2026-12-12 – Sweden v0.9.0 (#179, allemanskartan.se#12)

Built `c68055a` with the 12 regions of `layout/sweden`, the NVDB extract `sverige6` (county files
of 2026-11-17), Topografi 250 and the DEM, and `--jobs 10`. The conversion was reused from the car
graph build of 2026-12-11, which ran the code of #180; the DEM was reused too. The
[build report](2026-12-12-build-sweden-v0.9.json) names the package version 0.8.0, because the
version was raised after the build.

| Measurement | Result |
|---|---:|
| Build time, conversion and DEM cached | 982 s (16 min 22 s) |
| Extract / split / compile (base map) / region files | 161 s / 248 s / 444 s / 17 s |
| Peak footprint, split and compile | 3,035 MB / 4,780 MB |
| NVDB joins | 383,954 crossings, 204,916 touches, 186,431 connectors (v0.8: 456,838 crossings, 179,740 connectors) |
| Routing islands (mkgmap) | 5,647, 6,289 km (10,407 and 8,878 km in the region build of 2026-12-05) |
| Turn bans | 2,108 in NVDB, 2,042 written (66 unmatched), 1,694 in the map |
| Base map bytes | 2,520,055,808, 514 tiles |
| Region files | 12, 2.42 GB together, 182–234 MB each |
| `verify`, base map | passed (7 levels, 141 types); 1,859,494 roads, 41,611 one-way, 1,694 turn restrictions |

The crossings of v0.8 and the crossings and touches here are not counted the same way: a path end
on an NVDB way was a crossing and is now a touch.

## 2026-12-04 – Sweden web tiles with more at zoom 8–11 (#168)

Built from `1c56ca5` like the build below, with the conversion reused and local copies of Topografi 1M
and of the `mark`, `text`, `hojd` and `kommunikation` files of Topografi 250. The website uses this
archive.

| Measurement | Result |
|---|---:|
| `vector.pmtiles` | 4,187,121,413 B (−13.6 MB), 658,309 tiles, z0–14 |
| Build time, conversion cached | 1,322 s (22 min) |
| Overview extracts: Topografi 100/250, 250 for the web, 1M | 210 s / 10 s / 4 s |
| Vector stage / Planetiler within that stage | 1,095 s / 350 s |
| Largest tile, gzipped | 228 kB (z10) |
| Tiles of z10 / z11 | 127 → 140 MB / 276 → 246 MB |

## 2026-12-04 – Sweden web vector archive (Allemanskartan/allemanskartan.se#5)

Built from `c3e4d41` with `--region sweden --products vector`, 10 workers, Java 27 and
Planetiler v0.10.2. Inputs were Topografi 50 (`LM2026:173692`), Topografi 100
(`LM2026:174946`), Topografi 250 (`LM2026:174947`), Topografi 1M (`LM2026:181367`) and
the `sverige6` NVDB extract. The conversion ran cold. SQLite failed to open the
Topografi 250 name GeoPackage on the read-only NAS. The successful run read a local copy
of that file and reused the completed conversion.

| Measurement | Result |
|---|---:|
| `vector.pmtiles` | 4,200,717,501 B, 658,311 tiles, z0–14 |
| Wall time across both attempts | 2,583 s (43 min 3 s) |
| Cold conversion / successful run with conversion cached | 1,009 s / 1,321 s |
| Overview extracts (Topografi 100/250 and Topografi 1M) | 188.28 s / 3.23 s |
| Vector stage / Planetiler within that stage | 1,126.96 s / 381.05 s |
| Peak macOS process footprint, build driver (includes PBF merge) | 70,792.9 MB |
| Peak macOS process footprint, conversion worker / Planetiler | 22,610.2 MB / 4,588.9 MB |
| Largest tile, gzipped | 217,690 B (z10, x550, y318) |
| Largest tile from z4 to z9, gzipped | 141,589 B (z8) |

The footprint figures include compressed or swapped memory. The archive directory and all
11 vector layers were checked. MapLibre rendered z4–14 at four locations: Österlen,
Tärnaby, Vaxholm and the Halland–Västra Götaland county boundary.

## 2026-12-03 – Sweden v0.8.0 (issues #140–#143)

Built `9eeb837` like the 2026-11-30 build, with the NVDB extract that has traffic bans,
roundabouts and road numbers (`sverige6`, the same county files of 2026-11-17) and `--jobs 10`.
The conversion was reused from 2026-12-02 (925 s cold, see below), and the DEM ran cold. A web
build ran at the same time for part of the build, so the times are not comparable stage by stage.
The [build report](2026-12-03-build-sweden-v0.8.json) has the stage timings; it names the package
version 0.7.0, because the version was raised after the build.

| Measurement | Result |
|---|---:|
| Build time, conversion cached, DEM cold | 1,095 s (18 min 15 s) |
| DEM / split / compile (base map) | 110 s / 284 s / 607 s |
| Peak footprint, split and compile | 3,123 MB / 4,719 MB |
| Turn bans | 2,108 in NVDB, 2,042 written (66 unmatched), 1,695 in the map (83 %) |
| Dropped by mkgmap | 247 to way and 49 from way against a one-way, 51 not accessible (4 in v0.7) |
| Base map bytes | 2,492,071,936, 434 tiles |
| `verify`, base map | passed (7 levels, 141 types); 1,846,744 roads, 41,455 one-way, 1,695 turn restrictions |

Most of the 52 turn bans fewer than in v0.7 are on roads now closed to cars, where mkgmap drops
the ban.

## 2026-12-02 – Sweden web tiles (issues #147, #148, ADR-0012)

Built from `feat/web-all-layers` with `--products vector` and `--products terrain` on the
reference machine:

- `vector` used Topografi 100 and 250 for the low zooms, the `sverige6` NVDB extract and
  `--jobs 10`. The conversion was cached from the first run of the day. That cold run took
  925 s and had a 22.4 GB peak footprint after the ID-stride change.
- `terrain` used the grid 50+ delivery `LM2026:176630`.

The [vector build report](2026-12-02-build-sweden-web-vector.json) has the stage timings.

| Measurement | Result |
|---|---:|
| `vector.pmtiles` | 2,159,211,512 B, 658,200 tiles, z0–14 |
| Vector stage | 952 s: PBF merge about 12 min, Planetiler 229 s |
| Overview extract (Topografi 100/250), cold | 205 s |
| Highest process RSS, vector build | 8,195 MB (Planetiler with `-Xmx4g` plus the PBF merge) |
| Biggest tile, gzipped | 205 kB (z10, land cover); z4–z9 below 140 kB |
| `terrain.pmtiles` (z0–11, Mapbox WebP) | 344,303,331 B, 9,849 tiles, 588 s on one core, 2.8 GB RSS |

The PBF merge (`osmium` in Python) takes most of the vector stage. Planetiler alone needs
under 4 minutes.

## 2026-11-30 – Sweden v0.7.0 (issue #127)

Built `48451bb` (the turn-ban fixes of #134 and #135) like the 2026-11-29 build, with a fresh
nationwide NVDB extract that has the turn-ban directions (`sverige5`, the same county files
of 2026-11-17) and `--jobs 10`. The conversion ran cold, the DEM was cached. The
[build report](2026-11-30-build-sweden-v0.7.json) has the stage timings; it still names the
package version 0.5.0 (fixed in the release).

| Measurement | Result |
|---|---:|
| Build time, cold conversion, DEM cached | 1,640 s (27 min 20 s; 2026-11-29: 1,882 s) |
| Convert / split / compile (base map) | 918 s / 249 s / 433 s |
| `kommunikation` theme with the NVDB joins | 911 s; `nvdb_vagnat` 137 s |
| Highest process RSS | 8,908 MB (convert; 5,985 MB on 2026-11-29, see below); mkgmap 5,162 MB |
| Turn bans | 2,108 in NVDB, 2,042 written (66 unmatched), 1,747 in the map (86 %) |
| Dropped by mkgmap | 243 to way and 48 from way against a one-way, 4 not accessible |
| Base map bytes | 2,491,285,504, 434 tiles |
| Routing islands (`--report-routing-islands`) | 10,424 pieces, 8,865 km; largest 91 km |
| `verify`, base map | passed (7 levels, 141 types); 1,835,636 roads, 37,345 one-way, 1,747 turn restrictions |

The convert step's RSS is 2.9 GB above the v0.6 build, but the code did not change it. The peak
is the `kommunikation` job (it builds the NVDB road network); run on its own for Stockholm
county it peaks at 3,461 MB on v0.6.0 and 3,479 MB on v0.7.0. With parallel jobs the same code
and data gave 2,474 and 3,211 MB: macOS `ru_maxrss` counts only resident pages, so memory
pressure from other processes lowers the reported peak. The v0.6 figure was low for that
reason, and the convert step was already near 9 GB, over the 8 GB target. Later reports give
the peak physical footprint (`peak_mb`, `time -l` "peak memory footprint"), which does not
have this problem.

## 2026-11-29 – Sweden with NVDB road routing (issue #120)

Built `f6ed2bc` (the NVDB fixes of #123) like the 2026-11-26 build, with the nationwide NVDB
extract that includes the road network (county files of 2026-11-17, re-extracted with #123)
and `--jobs 10`. The conversion ran cold, the DEM was cached. The
[build report](2026-11-29-build-sweden-v0.6.json) has the stage timings.

| Measurement | Result |
|---|---:|
| Build time, cold conversion, DEM cached | 1,882 s (31 min 22 s; 2026-11-26: 1,331 s) |
| Convert / split / compile (base map) | 1,028 s / 283 s / 527 s |
| `kommunikation` theme with the NVDB joins | 1,017 s (was 512 s); `nvdb_vagnat` 157 s |
| Highest process RSS | 5,985 MB (convert, +4.1 GB); mkgmap 5,058 MB; `time -l` 6,901 MB |
| NVDB road network | 3,602,267 ways: 650,633 km car, 28,747 km cycle, 8,799 km foot, 17,405 km one-way |
| Joins | 456,838 crossings (2,249 grade-separated), 179,740 connectors, 248 km fallback roads |
| Turn bans | 2,108 in NVDB, 2,043 written (65 unmatched), 1,178 in the map (58 %) |
| Base map bytes | 2,491,285,504, 434 tiles (+3.2 % over 2026-11-26) |
| Routing islands (`--report-routing-islands`) | 10,424 pieces, 8,865 km; largest 91 km (was 433 km) |
| `verify`, base map | passed (7 levels, 141 types); 1,834,917 roads, 36,804 one-way, 1,178 turn restrictions |
| Copy to the Montana 700 (`install`, verified) | 1,108 s (18 min 28 s) |

The build fits on the 16 GB machine without swapping; reading the network in tiles
(ADR-0010) is not needed. mkgmap keeps 58 % of the written turn bans (73 % in the Täby and
Danderyd dev map); the rest are dropped without a message at the default log level. #127
found that most were lost to a matching error. v0.7 keeps 86 %, and the rest are turns that
NVDB's one-way data already forbids (ADR-0010). From #127 the build report lists them by
reason (`restrictions_ignored`).

A first build the same day, before #123, had 11,314 routing islands and two wrong car
routes on the device: rows with a planned NVDB end date were left out (a gap in E4 at
Häggvik) and zero-length ways broke the network (the Norra länken exit at Värtan).

## 2026-11-26 – Sweden with routing for hiking and cycling (issue #28)

Built from branch `feat/28-routing` like the v0.4.0 release build (Topografi 250, NVDB with
KommunLanReg, grid 50+ DEM cached), plus the routable network: junction nodes in
`convert` and mkgmap `--route`. The conversion ran cold. The
[build report](2026-11-26-build-sweden-routing.json) has the stage timings.

| Measurement | Result |
|---|---:|
| Build time, cold conversion, DEM cached | 1,331 s (22 min 11 s; v0.4.0: 1,385 s) |
| Convert / split / compile (base map) | 621 s / 240 s / 433 s |
| `kommunikation` theme with junctions | 512 s (was about 290 s; runs in parallel with `mark`) |
| Junctions | 128,501 inserted, 11,666 ends snapped, 2,778,190 shared nodes |
| Highest process RSS | 4,925 MB (mkgmap); convert 1,897 MB (+158 MB) |
| Base map bytes | 2,414,936,064, 409 tiles (+5.5 % over v0.4.0) |
| Routing islands (`--report-routing-islands`) | 8,315 pieces, 8,903 km; largest 433 km |
| `verify`, base map | 6 min 38 s, passed (7 levels, 140 types) |

Routing islands are road and path networks inside one tile that connect to nothing else:
in the Storuman sample mostly isolated footpaths and networks that continue abroad (not checked
nationwide).

## 2026-11-25 – v0.4.0 Sweden release build

Built `620ac82` (main after #96, version string still 0.3.0) with a cold Topografi 50
conversion (tag schema 6), Topografi 250 `LM2026:174947`, Markhöjdmodell grid 50+
`LM2026:176630` (DEM tiles reused from the cache) and the nationwide NVDB name extract
re-run with KommunLanReg (Betraktelsedatum 2026-11-17). The
[build report](2026-11-25-build-sweden-v0.4.json) has the stage timings.

| Measurement | Result |
|---|---:|
| Build time, cold conversion, DEM cached | 1,385 s (23 min 5 s) |
| Convert / split / compile (base map) | 653 s / 259 s / 469 s |
| Highest process RSS | 4,984 MB (mkgmap); convert 1,739 MB |
| Base map bytes | 2,289,172,480, 410 tiles (+1.9 % over the 2026-11-24 DEM build) |
| Roads with a city in NET (Täby tile) | 24,249 of 24,256, 656 cities |
| Overlay bytes | 904,192 |
| `verify`, base map | passed (7 levels, 141 types) |
| Copy to the Montana 700 (`install`, verified) | about 17 min |

Street search (`--index --net`, city and region on named roads) and night colours add 42 MB.

## 2026-11-24 – Sweden with terrain shading (issue #90)

Built from branch `feat/90-dem` like the v0.3.0 release build, plus `--dem-dir` with
Markhöjdmodell grid 50+ `LM2026:176630` (76 squares). The conversion ran cold. The
[build report](2026-11-24-build-sweden-dem.json) has the stage timings.

| Measurement | Result |
|---|---:|
| Build time, cold conversion | 1,596 s (26 min 36 s) |
| DEM stage (76 squares → 132 `.hgt` tiles, 3.2 GB cache) | 111 s |
| Convert / split / compile (base map) | 680 s / 261 s / 489 s (+79 s over v0.3.0) |
| Highest process RSS | 5,086 MB (mkgmap, +437 MB) |
| Base map bytes | 2,246,836,224, 410 tiles (+19 % over v0.3.0; FAT32 guard is 3.5 GB) |
| `verify` | passed |

## 2026-11-23 – v0.3.0 Sweden release build

Built `d09ea72` (main after #87, version string still 0.2.0) with a cold Topografi 50
conversion, Topografi 250 `LM2026:174947` at resolution 18 and the nationwide NVDB name
extract (Betraktelsedatum 2026-11-17). The [build report](2026-11-23-build-sweden-v0.3.json)
has the stage timings.

| Measurement | Result |
|---|---:|
| Build time, cold conversion | 1,339 s (22 min 19 s) |
| Convert / split / compile (base map) | 636 s / 255 s / 410 s |
| Highest process RSS | 4,649 MB (mkgmap); convert 1,625 MB |
| Base map bytes | 1,887,207,424, 410 tiles (+0.5 % over the 2026-11-21 NVDB build) |
| Road length named | 40.2 % of 627,610 km; 1809/1810/1811: 95.0 / 97.8 / 88.2 % |
| Overlay bytes | 904,192 |
| `verify`, both maps | passed |
| Copy to the Montana 700 (`install`, verified) | 13 min 59 s |

## 2026-11-21 – Sweden with nationwide NVDB street names (issue #60)

Built `d8a416a` (PR #70) like the v0.2.0 release build, plus `--nvdb-dir` with the
nationwide name extract from `lm-garmin nvdb extract` (all 21 county files, Betraktelsedatum
2026-11-17; 897 306 name lines in the Sweden bbox). The
[build report](2026-11-21-build-sweden-v0.2-nvdb.json) has the stage timings.

| Measurement | Result |
|---|---:|
| Build time, cold conversion | 1,390 s (23 min 10 s) |
| Convert / split / compile (base map) | 627 s / 287 s / 431 s |
| `kommunikation` theme with matching | 292 s (runs in parallel with `mark`, 627 s) |
| Highest process RSS | 4,667 MB (mkgmap); convert 1,636 MB |
| Base map bytes | 1,877,770,240 (+0.3 % over v0.2.0) |
| Road length named | 40.2 % of 627,610 km; 1809/1810/1811: 95.0 / 97.8 / 88.2 % |
| `verify`, both maps | 6 min 24 s, passed |

Street names add 5 MB and about 20 s: the matching in the `kommunikation` worker finishes
well before the `mark` theme. Most unnamed length is rural and forest roads (1801–1807),
which NVDB does not name either.

## 2026-11-21 – v0.2.0 Sweden release build

Built `1a8f5d6` (main after #67, version 0.2.0) with a cold Topografi 50 conversion (tag
schema 5) and Topografi 250 `LM2026:174947` at resolution 18; no NVDB. The
[build report](2026-11-21-build-sweden-v0.2.json) has the stage timings.

| Measurement | Result |
|---|---:|
| Build time, cold conversion | 1,367 s (22 min 47 s) |
| Convert / split / compile (base map) | 583 s / 254 s / 485 s |
| Highest process RSS (mkgmap) | 4,623 MB |
| Base map bytes | 1,872,887,808 (v0.1: 1,892,188,160) |
| Base map tiles | 410 |
| Overlay bytes | 904,192 |
| `verify`, both maps | 7 min 22 s, passed |

The base map is 1 % smaller than v0.1 although it adds about 260 000 searchable
geographic POIs: thinner label sets and `--allow-reverse-merge` outweigh them.

## 2026-11-20 – Sweden candidate with Topografi 250 (issue #15)

Built `70de4e1` from the same Topografi 50 delivery with Topografi 250
`LM2026:174947` at resolution 18. The [build report](2026-11-20-build-sweden-v0.1-topo250.json)
records both inputs, stage timings and output hashes. Topografi 50 conversion
and the snowmobile overlay were reused from the baseline cache.

| Measurement | Result |
|---|---:|
| Build time with cache | 669.47 s (11 min 9 s) |
| Highest reported process RSS | 4,638.2 MB |
| Base map bytes | 1,892,188,160 |
| Base map tiles | 410 |
| Land and water fill in the Täby sample at resolution 18 | 95.4% (49.1% in the nationwide baseline) |
| Nationwide polygons at resolution 18 | 157,153 (319,767 in the baseline) |

Both files passed structural verification. The overlay SHA-256 matches
the baseline. The new base map reuses family
5750 with tile IDs 57500001–57500410. The separate development map and other
maps installed on the Montana use distinct IDs.

## 2026-11-20 – v0.1 Sweden release candidate (issue #11)

Built commit `1140add` with ten jobs and a cold stage cache, using the unpacked
Topografi 50 delivery. The [build report](2026-11-20-build-sweden-v0.1-rc.json)
includes the source identifier, output SHA-256 checksums and decoded results.

| Stage | Wall time | Reported peak RSS | Output |
|---|---:|---:|---|
| Convert | 579.53 s | 731.1 MB | 18,585,717 features |
| Split base map | 262.02 s | 2,863.5 MB | 403 tiles |
| Compile base map | 444.17 s | 4,574.9 MB | `lm-topo50.img`, 1,894,350,848 bytes |
| Extract, split and compile overlay | 4.11 s | 314.2 MB | `lm-skoter.img`, 912,384 bytes |
| **Total build** | **1,296.31 s (21 min 36 s)** | **4,574.9 MB** | **Two maps** |

The build met the 45-minute and 8 GB targets and both outputs are below the
3.5 GB build limit for FAT32. The largest stage RSS is a process peak reported
by the pipeline. Both images passed structural verification. The base map
decoded at seven levels. The overlay has all four snowmobile statuses, with
5,920 line segments and 748 type-1836 markers at level 0. See the
[Garmin ID check](../garmin-ids.md#v01-candidate-check) for the tested device files.

A second map for Gotland (`--county 09 --products topo50`, ten jobs) took
18.62 seconds, within the five-minute county target. It used the Topografi 50
county boundary with the SCB index for name and code lookup.

## Stage cache around Storuman (issue #25)

Built the base map for Storuman using Topografi 50, 100 and 250, with four
jobs and the default splitter configuration. The first build used a fresh
stage cache, including the initial GeoPackage fingerprints.

| Build | Wall time | Stages executed |
|---|---:|---|
| Cold | 108.79 s | Convert, overview extract, split and compile |
| Identical rebuild | 0.01 s | Reused all cached stages |
| Changed the water colour | 10.55 s | Compile only |


## Decoded object budgets

The default base map has seven detail levels. The counts below are from the
50 × 50 km Tärnaby extract after the lake, forest and wetland overview changes, using
one Garmin tile. Counts come from the compiled map and include pieces split
by the Garmin compiler and the tile background polygon.

| Level | Resolution | Points | Lines | Polygons |
|---|---:|---:|---:|---:|
| 0 | 24 | 6,148 | 23,005 | 21,207 |
| 1 | 23 | 6,148 | 22,199 | 20,940 |
| 2 | 22 | 1,210 | 11,611 | 19,902 |
| 3 | 21 | 1,042 | 7,621 | 17,586 |
| 4 | 20 | 201 | 1,726 | 11,943 |
| 5 | 18 | 4 | 26 | 2,148 |
| 6 | 16 | 2 | 0 | 1 |

At level 4, firm wetlands, open ground and mountain birch forest are the
largest polygon classes by count (3,814, 3,744 and 2,313 respectively).

Each upper limit is the measured count plus 15% (rounded up), with room for at
least two extra objects in nonempty categories. Empty categories have a limit
of zero. The same rule sets the budgets for the three fixture builds checked
in CI. Update an individual limit when an intentional style change warrants
it and report the before and after counts.

```bash
uv run allemanskartan build --bbox 490000,7265000,540000,7315000 --products topo50 \
  --max-nodes 4000000 --dev --out dist/tarnaby-overview
uv run allemanskartan verify dist/tarnaby-overview/allemanskartan-dev.img --level-counts \
  --expect docs/benchmarks/tarnaby-overview.json
uv run pytest -q -m local_data -k tarnaby_overview_budget
```

Set `ALLEMANSKARTAN_OVERVIEW_IMG` to check a build at another path. Use the same
extent, delivery and tile layout when comparing the counts. The local test
skips if the map has yet to be built.

## Firm wetland overview around Tärnaby (issue #15)

At resolution 20, firm wetlands (`2651`) must cover at least 4,000 Garmin
square units, roughly 0.94 ha at Tärnaby's latitude. Smaller firm wetlands
remain eligible at resolution 21 and finer. The cutoff is based on the
polygon's size on the map and varies in hectares with latitude.
[mkgmap style manual](https://www.mkgmap.org.uk/doc/pdf/style-manual.pdf)

| Resolution-20 check | Before | After |
|---|---:|---:|
| Firm wetland polygons (`0x51`) | 4,385 | 3,814 |
| Firm wetland area inside the extract | 195.68 km² | 192.54 km² |
| Wet wetland polygons (`0x10f04`) | 37 | 37 |
| Total decoded polygons | 12,521 | 11,943 |

After clipping both outputs to the benchmark extent, 98.39% of the previous
firm wetland area still overlaps the new output. Object counts at the other
detail levels match. The integration test checks that a small firm wetland
appears at resolution 21 and finer and that a larger firm wetland and a wet
wetland still appear at resolution 20.

## Forest overview around Tärnaby (issue #15)

Reused the 50 × 50 km lake benchmark extent with the same single Garmin tile
in both builds (`--max-nodes 4000000`). The converter joined 62 coniferous and
mixed-forest source polygons into 16 groups across the Topografi 50 grid.

| Resolution-20 check | Source fragments | Joined forest |
|---|---:|---:|
| Decoded forest polygons (`0x50`) | 359 | 325 |
| Forest area overlap with source (IoU) | 95.74% | 95.84% |
| Decoded forest overlapping source water | 1.58 km² | 1.48 km² |
| Decoded forest overlapping source open ground | 2.44 km² | 2.35 km² |

The integration test checks that the join is limited to resolution 20 and
that a lake and a clearing remain open in the compiled map. At 2 km on the
Montana 700, the shared view around Forsbäck and Gakkervattnet looked similar
before and after. After aligning the panned screenshots, the remaining visible
differences were small changes at forest edges. Water and open patches remained
visible, with no obvious new straight breaks in the shared view.

The joins are bounded by a 50 km processing grid. In a nationwide dry run of the dissolve
step, 9,735 groups were produced from 46,275 fragments in about two minutes.
Their WKB occupied about 517 MB. The converter stages those polygons on disk
while it writes the source data, keeping their output order and avoiding
holding the entire overview in memory. Whole-country Garmin build performance
still needs a separate measurement.

## Lake overview around Tärnaby (issue #15)

Compared two builds of the same 50 × 50 km extent in SWEREF 99 TM
(`490000,7265000,540000,7315000`). The converter joined 89 lake identifiers
from the Topografi 50 source. The table counts decoded lake polygons (Garmin type
`0x3c`), which can be split again at Garmin tile boundaries.

| mkgmap resolution | Source fragments | Merged lake overview |
|---|---:|---:|
| 24 | 2,990 | 2,990 |
| 21 | 1,906 | 1,906 |
| 20 | 976 | 948 |
| 18 | 248 | 248 |

At resolution 20, the overlap with the source lake areas (intersection over
union) went from 91.99% to 92.06% after clipping the decoded geometry and the
source to the benchmark extent. The decoded lake geometry at resolutions
24, 23, 22, 21 and 18 matched exactly. An exploratory build that also showed
the union at resolution 18 increased the lake-area difference against the
source in the Tärnaby comparison window from 10.26 to 10.81 km². The default
style therefore uses the union at resolution 20.

On the Montana 700, the before and after screenshots at 2 km showed similar
lake outlines around Laxnäs and Stor-Laisan. The frames were panned slightly
between captures. After alignment, the differences in lake fill were small
and no obvious new gaps or lost islands appeared in the shared view. The
synthetic seam test covers seam removal directly; this device comparison
checks the appearance of the actual lake data.

The nationwide *lake-merge step alone* processed 10,822 lake identifiers in
5.7 s with a 532 MB process peak. The nationwide Garmin build remains a
separate benchmark.

## 2026-11-18 – S0 unpack + S1 convert, all of Sweden (branch `m1/unpack-region-convert`)

| Step | Wall | CPU | Peak RSS | Output |
|---|---:|---:|---:|---|
| `lm-garmin unpack` (13 zips from NAS) | 75 s | 17 s | 115 MB | 14 GB GeoPackage, 70–75 MB/s |
| `lm-garmin convert --region sweden` (13 themes in parallel) | **490 s** | 1 175 s | 540 MB | 2.3 GB PBF, 18.6 M features, 579 M nodes |

Per theme (from [`2026-11-18-convert-sweden.json`](2026-11-18-convert-sweden.json)):
`hojd` 489 s (302 M nodes) and `mark` 440 s (224 M nodes) run alone for most of the time;
everything else is done within 100 s. Wall time is therefore set by the two largest themes,
not by the machine.

Next steps (issue #27): split `hojd` and `mark` into spatial chunks (by R-tree, e.g. 50 km
cells) so all cores are used – expected ≈ 2–3 min; profile the per-node Python loop
(~1.6 µs/node) if needed.

For comparison, the naive XML spike needed 68 s for one 50×50 km tile; the converter does
the same Stockholm tile in 6.7 s (24 MB PBF instead of 509 MB XML).

## 2026-11-18 – full build of Sweden, `lm-garmin build --region sweden` (branch `m1/build-style-verify`)

First style (generated from `styles/*/mapping.csv`), mkgmap `-Xmx4g`, 10 jobs.
Report: [`2026-11-18-build-sweden.json`](2026-11-18-build-sweden.json).

| Step | Wall | Peak RSS | Result |
|---|---:|---:|---|
| convert (S1) | 458 s | 527 MB | 18.6 M features |
| split, base map | 229 s | 2.7 GB | 380 tiles |
| compile, base map (mkgmap + index + gmapsupp) | 384 s | 4.5 GB | `lm-topo50.img` **2.02 GB** |
| extract + split + compile, overlay | 3 s | 0.3 GB | `lm-skoter.img` 0.9 MB, 5 334 lines, 748 points |
| **Total** | **1 076 s (17.9 min)** | 4.5 GB | |

`lm-garmin verify` decodes the 2 GB base map in 419 s (530 MB RSS): 380 tiles, 7 levels,
141 Garmin types, 14.2 M objects on level 0, 231 643 distinct labels. All 748 points of
type 1836 are in the overlay.

Against the plan's targets (PLAN §8): full Sweden ≤ 45 min ✔ (17.9 min), peak memory ≤ 8 GB ✔,
`.img` < 4 GB ✔ – but 2.0 GB is larger than the 0.5–1.5 GB estimate; the overview levels
(issue #15) should bring it down. Largest remaining costs: the two biggest themes in
convert (#27) and splitter on 579 M nodes.
