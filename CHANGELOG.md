# Changelog

## Unreleased

## v1.0.0 – 2026-12-24

**Upgrade all installed Garmin regions together.** The 12 regions keep their
bounds and filenames, but all sheet numbers change. Mixing versions can cause
gaps or overlaps. Follow the [upgrade procedure](docs/data-refresh.md#regional-upgrade).

- **National overview** (#234). The fixed layout uses 178 sheets instead of 514.
  Topografi 250 and 1M supply an additional overview at resolution 14. The
  Montana 700 displayed Sweden at 120 and 200 km. The layout command accepts
  `--base` to size sheets using a built map.
- **NVDB** (#249). Read the geometry column name from GeoPackage metadata
  to support both November and December deliveries.
- **Repeatable production** (#128, #224). The refresh guide covers county
  selection, isolated builds, regional checks and comparisons of web products.

National Garmin and web products built from `74a52e3`. All nine products verified
and all 23 route checks passed ([benchmark](docs/benchmarks/README.md#2026-12-23--sweden-v100)).
The candidate `a609de9` passed [Montana tests](docs/device-testing.md) including
Örebro–Arboga across regions 03 and 06, and local browser acceptance. The final
build has the same map content. Its files were not tested on the device or website.
Reference deliveries were Topografi 50 LM2026:190207 (2026-12-18) and
NVDB (2026-12-15 except undated Värmland FileGDB, which lacks some road
numbers). The repository and release contain code and styles only.

## v0.12.0 – 2026-12-19

Cartography and routing quality. National Garmin and web products built from
`86b5315` with Topografi 50 LM2026:173692 (2026-10-16) and NVDB (2026-11-17).
The December downloads are separate. This release distributes code and styles only.

All nine products verified, including 12 offline regions. Montana 700 startup
was about 25 seconds. The existing delay when panning at 25 km and beyond is
tracked in #234. Settlement labels remain unchanged after the device comparison (#80).

- **Route checks** (#222). All 23 national cases passed for driving, walking
  and cycling.

- **Garmin forest colours** (#68). Deciduous forest uses the lighter
  Karta 1:50 000 green. Exposed rock leaves half the underlying surface
  visible. The generated style table compares TYP entries with measured
  reference colours and widths. The raster check separates rock over
  mixed forest from deciduous forest.

- **NVDB correction reports** (#223). Build reports and delivery inventories
  track matches by stable rule ID and region. Delivery comparison flags changed
  counts and missing matches independently of percentage thresholds. Changes
  to the correction list invalidate the conversion cache.

## v0.11.2 – 2026-12-17

"Delivery quality". This release contains code and styles only. The v0.11.0 Sweden Garmin
map and region files remain current. The changes since v0.11.1 affect web assets and
delivery reporting. No new national build or device test was performed.

Verified fresh deliveries for Täby and Hemavan with Topografi 50 LM2026:173692
(2026-10-16) and NVDB (2026-11-17). Hemavan covered all nine products, including the
snowmobile overlay and two offline areas. The archived v0.10 Sweden inventory also
passed verification (#220).

- **Delivery inventory** (#218, #219). Car graph sizes now include posted limits and
  road names, so delivery creation accepts complete graphs. Vector builds ship the
  night paint patch and both night sprite densities alongside the day style. Delivery
  checks cover all ten style files and still accept earlier day-only reports.

- **Dark web map**. `allemanskartan style generate` also writes `styles/topo50/maplibre-night.json`
  and a dark sprite sheet, `sprite-night*`. The JSON lists, per layer of `maplibre.json`, the paint
  colours of the dark map. They are taken from the day colours with the same rules as the Garmin
  night colours (`stylegen.night`, #92): areas and text halos dark, lines and text light. A grey
  centre line on a road's band and white lines turn dark. The website lays them over the day
  style for its dark mode (allemanskartan.se). The Garmin files and `maplibre.json` are unchanged.

## v0.11.1 – 2026-12-17

"Road names". The web car graph gets the name of each road, and the conversion needs a third of
the memory. No new map: before the version number changed, a Sweden conversion with this code
gave the same 14 PBF files as v0.11.0, byte for byte (a build now differs only in the version
it records, such as the PBF `generator` and the map titles). The v0.11.0 Sweden map and region
files therefore remain current. The car graph built with this code from the same extract
(`sverige8`) is identical to the one the website has used since 2026-12-17
(`car-graph/2026-12-17-dc1975ff`), all five files byte for byte; it records no version.

- **Stage-cache pruning** (#195). `allemanskartan cache prune --older-than DAYS` and/or
  `--max-size GB` lists the cached stage outputs that no build has used for that long, or the
  least recently used beyond that size, and removes them with `--delete`. A reused output now
  records its last use. Outputs used in the last 24 hours always stay, the command refuses while a
  build holds the cache, and folders of unfinished builds go too. `cache info` and `cache clean`
  now also cover the `foot-graph` and `car-graph` stages, which they missed.
- **Road names for the website** (#212). The car graph has a new file, `car-names.bin`, with the
  name of each arc's road: the street name, or the road number where the road has none and on
  motorways. The site can then name the road a turn leads onto (allemanskartan.se #93). The file
  is tied to `car-graph.bin` by a CRC-32 in `car-graph.json`. The graph itself and routes are
  unchanged. On Sweden it is 18.9 MB, 2.3 MB with Brotli.
  [docs/car-graph.md](docs/car-graph.md#names) describes the contract.
- **Conversion memory** (#211). The `kommunikation` job, which reads the NVDB road network and
  joins the paths to it, peaks at 8.6 GB for all of Sweden instead of 23.7 GB, and the step takes
  985 s instead of 1,074 s. The output is unchanged: all 14 PBF files are byte for byte the same.
  The network reader shares repeated values and reads rows one at a time, the road network keeps
  its node coordinates and way nodes in arrays and shares equal tags, the street-name index keys
  its duplicate check on a digest, and the NVDB nodes are written a million at a time.

## v0.11.0 – 2026-12-16

"Reproducible map deliveries". A Garmin and web delivery can now be inventoried, verified and
compared with an accepted one, and the car network follows NVDB more closely: road barriers
close roads to cars, a known NVDB error is corrected, and the web car graph gets roundabout and
ramp flags and posted speed limits. Built for all of Sweden from Topografi 50 LM2026:173692
(2026-10-16) and NVDB 2026-11-17 (extract `sverige8`) and verified: 2.53 GB in 514 tiles,
1,983,986 roads, 41,870 one-way, 1,694 turn restrictions, 5,647 routing islands as in v0.9.0. The
12 region files are 2.43 GB together. The delivery manifest verified every file. Against the v0.9.0
delivery no metric changed by more than 5 %; the road network has 3.5 % more ways, mostly the
short pieces around barriers. The conversion footprint was 23.7 GB, still above the 8 GB target.
**A new `nvdb extract` is needed**
(docs/data-refresh.md, step 3): an extract made before this release has no barriers, ramps or
conditional speed limits.

- **Delivery manifest** (#191, #192). `allemanskartan delivery create` writes `delivery.json` for
  one or more build reports: builder version, commit, source deliveries, regions, products, and
  every file with its size and SHA-256. `delivery verify` reads the files again and checks them.
  `delivery compare` reports metrics that changed by more than 5 % against an accepted delivery.
  See [docs/delivery.md](docs/delivery.md).
- **Static product architecture** (#193). [ADR-0013](docs/adr/0013-static-map-products.md)
  records which products are static files, who owns them and which routing inputs they share.
- **Delivery rehearsal** (#194). [docs/data-refresh.md](docs/data-refresh.md) builds the web
  targets together and sets the Garmin version before the build. The full Sweden rehearsal of
  v0.10.0 is recorded in [docs/benchmarks](docs/benchmarks/README.md), including the 22 GB
  conversion footprint, which is still above the 8 GB target.
- **Posted speed limits for the website** (#200). The car graph has a new file, `car-limits.bin`,
  with the signed limit for each arc's direction of travel. It is separate from the routing time,
  so walking-pace penalties and default speeds do not show up as signs. Info bits mark conditional
  limits, walking pace, variable limits and rows that disagree. The file is tied to
  `car-graph.bin` by a CRC-32 in `car-graph.json`. `car-graph.bin` and `car-shape.bin` keep
  version 1, and routes and times are unchanged. The roadnet tags the limit per direction
  (`lm:hastighet_fram|bak`, `…_villkor`, tag schema 12). [docs/car-graph.md](docs/car-graph.md#posted-limits)
  describes the contract. Conditional limits need a new `nvdb extract`.
- **Corrections for known NVDB errors** (#199). `nvdb_corrections` lists NVDB rows that contradict
  the local traffic regulation, and the road network drops them when it reads an extract. The
  first entry is the through-traffic ban on Sandavägen (road 872) in Upplands Väsby: NVDB says all
  motor vehicles, the regulation (RDT 0114 2013:00023) heavy trucks only. Passenger cars no
  longer get walking pace there, in the Garmin map or the web car graph, and car routes stop
  detouring round it. A correction matches the row exactly, so it stops acting once Trafikverket
  fixes the source. Tag schema 11; no new extract is needed.
- **Road barriers close the car network** (#201). NVDB's road barriers (`Vaghinder`) are now
  read: a locked gate or boom, a fixed gate or cycle chicane, bollards, concrete or stone
  blocks and track-width barriers close a piece of about 4 m around the barrier to motor
  vehicles, in the Garmin map and in the web car graph. Walking and cycling still pass, and
  the road on either side stays open. Car routes no longer cross the locked gate on Hagbyvägen
  in Täby. Tag schema 10 (`lm:hinder`); **a new `nvdb extract` is needed**, an older extract has
  no barriers.
- **Roundabouts in the car graph** (#203). Arcs on a roundabout (NVDB *Cirkulationsplats*) carry
  flag bit 3 in `car-graph.bin`, so the website can give one instruction with the exit's number.
  The format version stays 1: older readers ignore the bit. Routes, times, bans and shapes are
  unchanged. [docs/car-graph.md](docs/car-graph.md#roundabouts) describes how exits are counted and
  when the number is left out.
- **Ramps in the car graph** (#202). Arcs on a ramp (NVDB link role *Gren*) carry flag bit 4, so the
  website can tell exits, forks and merges from bends. The format version stays 1.
  [docs/car-graph.md](docs/car-graph.md#ramps) describes the rule and its gaps.
- **A new NVDB extract is needed for ramps.** An extract made before #143 (the cached `sverige6`
  of 2026-12-01 18:10) has no ramp rows, so neither the Garmin ramp type nor the web flag appears.
  Extract again (docs/data-refresh.md, step 3) before the next build.

## v0.10.0 – 2026-12-13

"Foot and bike graph". Code and styles only. Sweden graph verified with
Topografi 50 LM2026:173692 (2026-10-16) and NVDB (2026-11-17).
[Six Montana comparisons](docs/benchmarks/2026-12-13-foot-v1.md) passed.
The device comparison used the existing Sweden map. Map titles were checked
separately on development maps. This release does not replace the published maps.

- **Walking and cycling graph** (#188). The explicit product `foot-graph` writes
  [spatial routing blocks and separate geometry](docs/foot-graph.md) for offline
  browser routing. Existing web and Garmin product selections are unchanged.

- **The map version on the device** (#184): the base map, its region files and the snowmobile
  overlay are named with the tool version, e.g. *Allemanskartan 0.9.0* and *Allemanskartan Skoter
  0.9.0*, in mkgmap's family name, series name and description, and `--product-version` is set
  from it (major × 100 + minor). Two builds on the device, e.g. one in internal memory and one on
  an SD card, can now be told apart in *Map Manager*. Family ids and tile numbers are unchanged,
  so region files of one build still load as one map. Region descriptions keep the version and
  region number whole and cut the region name to fit mkgmap's 50 characters.

## v0.9.0 – 2026-12-12

"Region files": the Sweden map comes as 12 region files for download, and paths join the NVDB road
network where they only touch it, so routes on foot and by bike no longer stop a few centimetres
from a road. Built for all of Sweden and verified: 2.52 GB in 514 tiles, 1,859,494 roads, 41,611
one-way, 1,694 turn restrictions; the 12 region files are 2.42 GB together. mkgmap finds 5,647
routing islands instead of 10,407. The build also writes a search index and a car routing graph for
the website. Code, styles and build instructions only; maps are built locally from the free
deliveries (Topografi 50 data 2026-10-16, NVDB 2026-11-17).

- **Car routing graph for the website** (#182, Allemanskartan/allemanskartan.se#79):
  `build --products car-graph --nvdb-dir …` writes the NVDB car network as a compact binary graph to
  `<out>/web/car-graph/`, for routing by car in the browser with no routing server. It has travel
  time per arc from the speed limit and road class, ferry speeds by line length, turn bans as pairs
  of arcs, and road shape simplified to 5 m in a file of its own. Sweden: 2.7 M nodes, 5.75 M arcs,
  1,603 turn bans; 84 + 23 MB, 27 + 15 MB with Brotli, built in about 40 s from a cached conversion.
  `--web` includes it with `--nvdb-dir`. Format in [docs/car-graph.md](docs/car-graph.md). The
  Garmin map is unchanged.
- **The search index in one file** (Allemanskartan/allemanskartan.se#76): the search build also
  writes `pack.txt`, every file of the index on a line of its own, so the web app can keep the whole
  index for use without a network in one download instead of about 6,900. `search.pack()` writes it
  for an index that is already built. Format in [docs/search-index.md](docs/search-index.md#the-pack).
  The Garmin map is unchanged.
- **Paths join the NVDB road network where they only touch it** (#179): a path whose vertex lies a
  few millimetres beside an NVDB way, or that shares a short stretch with it, now gets a shared node
  there; a crossing next to a vertex of the path joins at that vertex instead of a hair beside it;
  a junction of paths up to 3 m short of an NVDB way gets a connector, as a single loose end already
  did within 25 m; and two joins close together on one NVDB way no longer replace each other.
  Stockholm county: 56,724 join nodes instead of 47,116, and the routable network falls apart into
  722 pieces instead of 939. No new conversion is needed for the tags; the next build joins more.
- **Search index for the website** (Allemanskartan/allemanskartan.se#14): `build --products search`
  writes place names from the Topografi 50 text layer and NVDB street names as small JSON files keyed
  by the start of the name, in `<out>/web/search/`. A name printed several times becomes one hit, and
  each hit has a kind, a municipality, a point and, when large, an extent. Sweden: 652,558 names in
  6,916 files, 13 MB with gzip, built in 26 s. `--web` includes it. Format in
  [docs/search-index.md](docs/search-index.md). The Garmin map is unchanged.
- **Region files for download** (Allemanskartan/allemanskartan.se#12): `build --layout layout/sweden`
  splits the base map into fixed tiles inside 12 rectangular regions of about 200 MB and writes one
  file per region to `<out>/offline`, with the snowmobile overlay and a `manifest.json`. The files
  never share a tile number, so they load side by side. `allemanskartan layout` computes the layout
  from splitter's density map. Without `--layout` the build is unchanged. `cache clean` also removes
  the new `offline` stage.
- **Wider roads when zoomed in on the web** (#155): from zoom 15 the road bands grow towards their
  width in Karta 1:10 000 (streets 10 m, motorways 14 m), and no road is narrower than one that is
  narrower in 1:50 000. Trails beside a road move out with it. Colours, symbols and the legend are
  unchanged. Only the style changes; the tiles stay as they are.
- **Unmapped area no longer covers Sweden at zoom 0–7 on the web** (#155): *Ej karterat område* of
  Topografi 1M lost its hole, because its long straight edges had no points between the corners.
- **More to go by at zoom 8–11 on the web** (#168): all towns, villages, lakes and mountains, minor
  roads from zoom 8 and 10, hiking trails from zoom 9, contours every 100 m from zoom 9 and every 25 m
  from zoom 10, and spot heights. Trails and boundaries are thinner there. Names, contours, heights and
  trails come from Topografi 250: put its `text`, `hojd` and `kommunikation` files in
  `--topo250-dir` next to `mark`. The Garmin map is unchanged.
- **The biggest towns from zoom 4 on the web** (#155): below zoom 10 the town names come from
  Topografi 250, whose text sizes rank the towns for that scale. Needs `--topo250-dir`.
- **Topografi 1M at zoom 0–7 on the web** (#155): `--topo1m-dir` gives the low zooms simplified land
  cover, roads from zoom 5, railways, borders, rivers and the names of big lakes, seas and islands.
  It replaces Topografi 250 there, which now only gives the town names. The Garmin map is unchanged.
- **No double names** (#155): 30 names printed as two texts without part numbers appeared twice, for
  example Täby prästgårds naturreservat, on the web and on the device. Tag schema 9; the next build
  converts again.
- **The last estimated symbols are measured** (#155) in ten more sheets of Karta 1:50 000: borders,
  military areas (blue, not purple), restriction areas, mountain trails, glaciers, boulders, orchards and
  about ten point symbols. *Odlingsgräns*, *Minnessten* and *Övrig kulturhistorisk lämning* have no symbol
  in the raster map and are no longer drawn on the web. The pale band of nature reserves moved to the
  outside of the edge, orchards show from zoom 10, and dashes and marsh lines are no longer too long and
  sparse between whole zooms. Winter trails have the orange snowmobile routes beside them and shorter
  dashes over lakes, trails that follow a road are drawn beside it, and animal sanctuaries and culture
  reserves have a thin dashed edge instead of the green one. Rebuild `vector.pmtiles`. The Garmin map
  is unchanged.
- **Several regions in one web build**: `build --products vector` with more than one `--area`,
  `--bbox` or `--municipality` lost objects and drew lines between the regions, because every
  region's conversion starts at the same OSM ids. The vector stage now renumbers the later
  regions before it merges them. Builds of one region and the Garmin maps are unchanged.
- **The area outside Sweden for the website**: `scripts/web_outside.py` writes it as a small GeoJSON
  from Topografi 1M and 100, so the web map can be white there and hide the end of the hillshade.

## v0.8.0 – 2026-12-03

"Car guidance": car routes keep off roads closed to traffic, count roundabout exits and name
roads by their number, and the build can also write tiles for a web map. Built for all of
Sweden from a fresh NVDB extract (2.49 GB; 18 min with a cached conversion, which takes about
15 min more) and verified: 434 tiles, 1,846,744 roads, 41,455 one-way, 1,695 turn restrictions.
Car navigation was tested by driving in Stockholm with a Garmin Montana 700. Code, styles and
build instructions only; maps are built locally from the free deliveries.

- **Car guidance** (#140–#143, ADR-0010), from a drive with the Montana 700: roads with a
  permanent NVDB traffic ban on all vehicles or motor vehicles are closed to cars (the
  device routed over a bus street in Upplands Väsby); pedestrian streets, walking-pace zones,
  roads banned to through traffic and *gångfart* get the lowest speed, so cars use them only
  near the destination; NVDB roundabouts are Garmin roundabouts ("take the 2nd exit"); and
  roads without a street name, and motorways, are named by their road number (E18 instead
  of "Väg"); ramps are Garmin ramps, without the number, so staying on E18 needs no prompt. Read from the GeoPackage county files and Dalarna's FileGDB.
  Tag schema 8. Re-run `allemanskartan nvdb extract`; an older extract builds as before.
- Footpaths are brown and power lines grey, as on Karta 1:50 000 (#68): near-black paths
  dominated the forest. Checked on the Montana 700. The comparison is in
  [docs/style-comparison.md](docs/style-comparison.md).
- **Web vector tiles** (#147 steps 1–2, ADR-0012): `build --products vector` (or `--web` beside
  the Garmin maps) runs Planetiler v0.10.2 on the converted PBFs and writes
  `<out>/web/vector.pmtiles` for the website. The Planetiler schema
  (`styles/topo50/planetiler.yml`) is generated from a new `web` column in `mapping.csv`;
  the first layers are `water`, `landcover`, `roads` and `places`. Täby takes 6 s (0.4 MB),
  Stockholm County 43 MB. Planetiler is fetched by `tools fetch`; Java 21+ is now required.
- **MapLibre style** (#146): `style generate` also writes `styles/topo50/maplibre.json`, and
  `build` writes it as `<out>/web/style.json` next to `vector.pmtiles`. It comes from the
  same rows as the TYP, so the web shows the device's colours, line widths (half the TYP
  width at zoom 14, wider past it), casings and draw order. Labels use Inter. The website
  serves the glyphs.
- **All web layers** (#147 step 3): the `web` column takes a zoom range (`layer:min-max`).
  Topografi 250 fills z0–6 and Topografi 100 z7–9, and the vector stage reads them with
  `--topo100-dir`/`--topo250-dir`. The new tile layers are `paths`, `boundaries` and
  `buildings`. `roads` also gets ferries and railways, and `landcover` gets wetland,
  terrain, facility areas and airports. Protected areas are dashed outlines.
  Stockholm County: 60 MB in 50 s. Sweden: 2.16 GB in 16 min with a cached
  conversion; the biggest tile is 205 kB gzipped.
- **No gaps in web lines** (#147): Planetiler dropped line segments under 1 px, so main roads,
  railways and borders had holes below z12 (27 % of the motorway length in Stockholm County
  at z8). Every line is now kept and joined per tile. The county file shrinks from 56.6 to
  55.7 MB. Rebuild `vector.pmtiles` to get it.
- **Swedish and Sami names side by side on the web** (#146): names are placed by Lantmäteriet's
  `textlage` instead of centred on the point. Hemavan/Bïerke and Stor-Laisan/Stoere Laajsere
  collided, and only one of the two was drawn. Rebuild `vector.pmtiles` to get it; the new
  style still works with older tiles.
- **The web map imitates Karta 1:50 000 directly** (#146, ADR-0012) instead of the Garmin style.
  The look is in a new file, `styles/topo50/web.csv`, measured in Lantmäteriet's raster map: marsh
  lines, dotted footpaths, lit tracks and trails, roads with centre lines, railways with ties,
  green reserve edges, shore lines, and names coloured by category. Patterns are a generated
  sprite sheet. Minor roads, buildings and small names come in from z11–12 and main roads
  (Landsväg) from z8. Rebuild `vector.pmtiles`: the tiles carry new attributes (`t`, `class`).
  The Garmin style is unchanged; docs/style-comparison.md lists where it differs from the raster.
- **Contours on the web** (#155): the Topografi 50 contours, index contours from z11 and all from
  z12, with Lantmäteriet's own label points, drawn as in Karta 1:50 000. The tiles grow: Storuman
  37 → 71 MB, Stockholm County 63 → 101 MB.
- **Houses, symbols and road numbers on the web** (#155): the small houses, about 50 map symbols
  redrawn from Karta 1:50 000 (huts, churches, masts, ancient monuments, bathing places, …), heights
  of trig points and spot heights, blue and green road number shields, and blue contours on glaciers.
  The tiles have a new layer, `symbols`. Rebuild `vector.pmtiles`.
- **Power lines, lifts and names along lines on the web** (#155): power lines with pylon dots, ski
  lifts, reindeer fences, piers, dams, rapids and historical walls, in a new tile layer, `structures`.
  Names along watercourses and trails follow the line (Bränningeån, Sörmlandsleden), and tilted names
  (Simaskalbäcken) have Lantmäteriet's direction. Rebuild `vector.pmtiles`.
- **Web terrain tiles** (#148, ADR-0012): `build --products terrain --dem-dir <grid 50+>` (or
  `--web` with `--dem-dir`) writes `<out>/web/terrain.pmtiles`, Markhöjdmodell grid 50+ as
  Mapbox-encoded lossless WebP tiles, z0–z11, for MapLibre's hillshade. The PMTiles archive
  is written by the build itself, so there is no new dependency. Sweden: 344 MB in 10 min
  (2.8 GB peak memory); Täby 0.2 MB in 3 s.
- Theme OSM ids are 10⁹ apart instead of 10¹⁰, so every id stays in the range Planetiler's
  node index handles. The next build converts again.
- `render` skips one-point lines, which NVDB maps can hold; it stopped on them.
- **Peak memory as physical footprint:** on macOS the build and convert reports now give
  each step's peak memory as the process's lifetime peak physical footprint (`peak_mb`,
  what `/usr/bin/time -l` calls "peak memory footprint"), instead of `ru_maxrss`
  (`max_rss_mb`). RSS leaves out pages the kernel compresses under memory pressure, so the
  same convert job could report 2.5 or 3.2 GB; v0.6.0's 6.0 GB for all of Sweden was such an
  underestimate, and v0.7.0's 8.9 GB was not caused by its code. The reports' `peak_memory`
  names the metric (`phys_footprint`, or `ru_maxrss` on other systems).

## v0.7.0 – 2026-11-30

"Allemanskartan": the project, tool and maps are renamed, the repository has moved to the
Allemanskartan organisation, and 86 % of NVDB's turn bans now reach the map (58 % in
v0.6.0). Built for all of Sweden from a fresh NVDB extract with turn-ban directions
(2.49 GB, 27 min, 8.9 GB peak memory) and verified: 434 tiles, 1,835,636 roads, 37,345
one-way, 1,747 turn restrictions. Code, styles and build instructions only; maps are built
locally from the free deliveries.

- **Renamed to Allemanskartan** (#131): the project, package and command are now
  `allemanskartan` (was `lm-garmin`). The maps are called *Allemanskartan*,
  *Allemanskartan Skoter* and *Allemanskartan OSM-skoter* on the device, in the files
  `allemanskartan.img`, `allemanskartan-skoter.img` and `allemanskartan-osm-skoter.img`
  (dev builds: `-dev` before `.img`). Family ids and tile numbers are unchanged, so remove
  the old `lm-*.img` files from the device. The copyright message is a source notice:
  "Kartdata: Lantmäteriet (CC0)", with Trafikverket (NVDB) when NVDB is used.
  Environment variables are `ALLEMANSKARTAN_*` and the default cache is
  `~/.cache/allemanskartan`. To keep an old cache, move `~/.cache/lm-garmin` there.
- **New home:** the repository moved to the Allemanskartan organisation as
  [Allemanskartan/map-builder](https://github.com/Allemanskartan/map-builder). Old links and
  git remotes redirect; `git remote set-url origin https://github.com/Allemanskartan/map-builder.git`.
- **Turn restrictions** (#127): 86 % of NVDB's turn bans now reach the map, up from 58 %
  in v0.6. A way that only touched a ban's range at one end could be taken as its from or
  to way. On divided roads that was often the piece beyond the junction, and mkgmap
  dropped the ban. The ways and the junction now follow NVDB's direction of travel, and
  U-turn bans on one link are kept. Re-run `allemanskartan nvdb extract` to get the
  directions; an older extract builds as before, with the stricter piece match. The
  remaining drops are turns that NVDB's one-way data already forbids. The build report
  lists them and why (`restrictions_ignored`).
- The package version (`allemanskartan --version`, the build report, the `generator` of the
  converted files) said 0.5.0 in v0.6.0; a unit test now keeps it equal to `pyproject.toml`.

## v0.6.0 – 2026-11-29

"Road navigation": Trafikverket's NVDB road network is the routing network on roads inside
the Topografi 50 map – for cars, and for walking and cycling in towns – with Topografi 50
paths and trails joined to it (ADR-0010). Built for all of Sweden (2.49 GB, 31 min, 6.9 GB
peak memory) and checked on a Garmin Montana 700 with the Sweden map: car routes across
municipality borders and on E4 and E12, hiking and cycling routes, address search, street
names, the snowmobile overlay and the release checklist (#120). This also catches up the
Sweden build and release check that v0.5.0 skipped. Code, styles and build instructions only;
maps are built locally from the free deliveries.

### Added

- NVDB road network in the pipeline (#112): `nvdb extract` also keeps Trafikverket's road
  routing network (links, attribute extents, permanent turn bans) from GeoPackage county
  files and Dalarna's FileGDB, and `build --nvdb-dir` writes it as the theme `nvdb_vagnat`:
  ways with NVDB topology (no junctions at bridges and tunnels), one-way streets, speed
  limits, functional class, motorway status, names, municipality and turn restrictions.
  Tag schema 7. `build-report.json` records km per net type, one-way km and turn bans. Not
  routed or drawn yet: the style follows in #114.
- Topografi 50 paths joined to the NVDB road network (#113): crossings get a shared node
  (not at NVDB bridges and tunnels), loose path ends within 25 m get a connector. Topografi 50
  roads that NVDB covers, and cycle and park paths along NVDB's cycle and foot networks, are
  drawn but no longer routable (`lm:route=no`); roads NVDB lacks stay routable for walking
  and cycling. Without the NVDB network the map is routed as before.
- Road routing on NVDB, cars included (#114, ADR-0010): the NVDB ways are routable, nearly
  invisible lines (types 0x13 car network, 0x12 cycle and footway network, resolution 24)
  with road class from motorway status and functional class, speed class from the speed
  limit (`maxspeed`), one-way streets, turn restrictions, and names with municipality for
  the address search. Car network open to everyone (motorways not for walking and
  cycling), cycle network for walking and cycling, footways for walking. Style options
  `class=`, `speed=` and `maxspeed` for `route` rules.
- `verify` checks the routing data of the built map (#115): `ImgDump` decodes the one-way
  flag of each road (NET1) and counts the turn restrictions in NOD. `verify` prints roads,
  one-way roads and turn restrictions, and expectation files accept `min_oneway` and
  `min_restrictions`.
- The Topografi 50 2027.05 fixture uses Lantmäteriet's corrected test data (2026-11-27, #56):
  `vaglinje` keeps its road numbers and street names, as the 2027.05 description says, so the
  2027 build reports no missing columns.

### Fixed

- The device named unnamed NVDB ways after their TYP string, "NVDB väg (routing)", in the
  navigation bar ("Driving on …"). The TYP strings for types 0x13 and 0x12 are now "Väg" and
  "Gång- och cykelväg" (#115).
- NVDB rows with a planned end date (`VALID_TO`, often road works) were left out of the road
  network, which cut E4 at Häggvik and sent Stockholm–Uppsala round via Enköping (#120). A row
  now counts when it ends after the delivery's Betraktelsedatum; without that date every row
  of the delivery is kept.
- NVDB links were split at attribute changes a hair apart, which gave thousands of
  zero-length ways that mkgmap drops, breaking the network (the Norra länken exit at Värtan,
  #120). Pieces shorter than 2 m are no longer cut off.

## v0.5.0 – 2026-11-28

"Off-road navigation": the map is routable for walking and cycling – trails, paths and the
roads that lead to them – checked on a Garmin Montana 700 with Täby and Storuman–Hemavan dev
maps. **Not released after a full Sweden build or the Montana release checklist**: both
are caught up in v0.6. Car routing on Topografi 50 is a no-go (ADR-0009); road navigation
from NVDB is planned for v0.6. Code, styles and build instructions only; maps are built
locally from the free deliveries.

### Added

- Routing for hiking and cycling (#28): roads, paths, trails and cycle paths form one
  routable network (mkgmap `--route`). The converter adds junction nodes where paths cross
  roads or other paths at ground level without a shared vertex (not at bridges and
  tunnels) and joins line ends that stop within 1 m of another line. Paths and trails get
  routable Garmin types with their old look, closed to motor vehicles; winter trails are not
  routable. `build-report.json` records the junctions and mkgmap's routing islands.
  Routing is for walking and cycling only: roads are closed to cars and motorways to
  everyone, because Topografi 50 has no one-way streets or turn restrictions (#109,
  ADR-0009 – car routing is a no-go on this map).

### Fixed

- Exact duplicate routable lines in Topografi 50 (same type and geometry: 13 436 roads,
  5 798 km, and 385 paths nationwide) are written once. With shared nodes they became
  parallel arcs and duplicate tile-boundary nodes, so the device could not route along E12
  across a tile boundary near Tärnaby (found in the car-routing spike, #99).
  `build-report.json` counts them under `junctions.duplicates`.
- No junction where one road passes under another (#104). Topografi 50 splits both roads at
  a grade-separated crossing so all pieces end in one coordinate, and the shared node let
  routes turn from a road onto the bridge above it (found in the car-routing spike, #99,
  e.g. from Flygsvängen straight onto E18 at Arninge). Lines marked Underfart, Tunnel or
  Överfart now get a node of their own there, 5 cm away, and connect only to each other.
  `build-report.json` counts them under `junctions.separated`.
- `verify` decoded only one piece of a merged street with its name: the other road pieces
  now get their label from their NET record.

## v0.4.0 – 2026-11-26

"Terrain": the release map has terrain shading from Lantmäteriet's Markhöjdmodell grid 50+,
night colours and street search by street name, and is accepted on a Garmin Montana 700.
Sweden builds in about 23 minutes to 2.29 GB. Code, styles and build instructions only;
maps are built locally from the free deliveries.

### Added

- Terrain shading (#90): `build --dem-dir` reads Lantmäteriet's *Markhöjdmodell
  Nedladdning, grid 50+*, makes cached 1° elevation tiles for the region and adds them to
  the base map with mkgmap `--dem`, one DEM distance per map level (the Montana ignores a
  DEM without them). Shown with *Map Sets › Shaded Relief* in day colours down to the
  120 m scale.
- Night colours (#92): every TYP entry gets a night colour derived from its day colour
  (areas darkened and muted with water kept blue, pattern marks a little lighter than their
  area, lines and symbols brightened), so the Montana's night mode shows a dark map instead
  of the day palette. Points get a separate night icon.
- Street search (#72): roads with an NVDB street name are written as roads with their
  municipality as city and county as region (from NVDB KommunLanReg), and the base map is
  built with `--index --net`, so *Where to? › Addresses* finds and shows streets on the
  Montana. The device asks for a house number, which the map does not have yet; it then
  falls back to the street. Roads without a street name stay plain lines, since mkgmap does
  not merge road segments. NVDB extracts made with v0.3 lack the municipality and county:
  `build` warns about them; re-run `lm-garmin nvdb extract`.

## v0.3.0 – 2026-11-23

"Street names": the release map has NVDB street names in a small font, lake and mountain
names are back, county and municipality maps end at the border, and the converter is
ready for Lantmäteriet's Topografi 50 structure change on 2027-05-04 (checked against the
2027.05 test data in CI). Street names, contour labels, POI symbols and land cover can be
switched per activity profile on the device. Code, styles and build instructions only;
maps are built locally from the free deliveries.

### Added

- `lm-garmin nvdb extract`: keeps only the two NVDB name layers of Lastkajen county zips
  in one small GeoPackage for `--nvdb-dir` (two counties: 67 MB instead of 3.4 GB
  unpacked). Reads GeoPackage and FileGDB zips; Dalarnas län needs the FileGDB, since its
  GeoPackage zip on Lastkajen is empty. README: which Lastkajen files to download for all
  of Sweden.
- `nvdb extract` records each delivery's *Betraktelsedatum* (from Lastkajen's
  `Leveransinformation_*.txt`), and `build-report.json` lists the dates under `nvdb` (#71).
- CI builds a Täby fixture with the 2027.05 structure (`hojd` and `kommunikation` from
  Lantmäteriet's test data) next to the current one; ADR-0008 keeps both structures
  supported side by side (#56).
- Topografi 50 2027.05 (from 2027-05-04, #56): the new layer `cykelvaglinje` is converted
  and drawn like today's cycle paths; `build` warns and records `missing_columns` in the
  build report when the style reads an attribute the delivery lacks (Lantmäteriet's 2027
  test data has no road numbers in `vaglinje`).

### Changed

- Street names use the device's small line font (`font=small` in `mapping.csv`), so they
  compete less with place names and name changes along a street fit (#71, label kit in
  docs/device-testing.md).
- Copyright messages no longer start with "©": the device adds its own (map info showed
  "©© Lantmäteriet").
- The release build includes NVDB street names: README and PLAN give the `--nvdb-dir` step
  for all of Sweden (#71).

### Fixed

- County and municipality maps (`--county`, `--municipality`) end at the border: features
  that cross it are cut there instead of sticking out as whole lakes, forests and reserves.
  Bounding-box and Sweden builds are unchanged.
- Lake and mountain names are labelled on the map again. Since v0.2.0 the searchable
  `0x6500`/`0x6600` rows lacked their `continue` (the value sat in the `order` column), so
  the names were only invisible search points. `style generate` now rejects a non-numeric
  `order`.

## v0.2.0 – 2026-11-21

"Everyday map": a calmer, searchable map tuned on the Montana 700 in town and in the
mountains, optional street names, and a snowmobile overlay that is readable outdoors. Code,
styles and build instructions only; maps are built locally from the free deliveries.

### Added

- **Street names** from Trafikverket NVDB (CC0) with `build --nvdb-dir` (#60,
  [ADR-0007](docs/adr/0007-street-names-from-nvdb.md)). Topografi 50 roads are matched to
  NVDB name lines (15 m, ±30°, local direction) and split where the name changes: 96 % of
  town-street length named in Täby. Names are drawn from about 80 m, like Karta 1:10 000;
  road numbers stay on every level. The copyright reads "© Lantmäteriet, Trafikverket
  (NVDB)" when used. `scripts/street_name_check.py` checks the matching locally.
- **Search for lakes and terrain names** (#16): Hydrografi and Terrängnamn texts are also
  invisible geographic POIs (`0x6500`, `0x6600`), found under *Where To? → Geographic
  Points*. Towns and villages stay under *Cities*, now listed as "<name>, SE".
- **Road-number shields** (#62): upright boxes (`${ref|highway-symbol:hbox}`).
- `scripts/make_overlay_testgrid.py`: a synthetic snowmobile-trail grid at any point, for
  outdoor checks (#57).

### Changed

- **Fewer labels** (#16), accepted on the device after four rounds:
  - a name split over two lines in Karta 1:50 000 is drawn once (about 23 000 duplicate
    labels nationwide);
  - names enter by Lantmäteriet's text size class: class ≥ 4 from 2 km, 3 from
    650–900 m, 2 from 400 m; church, reserve and information texts from 400 m;
  - place names inside built-up areas come one zoom step later (new tag
    `lm:i_bebyggelse`); in Täby about a sixth of the v0.1 labels at 1.2 km;
  - village and farm names without the device's default dot;
  - protected-area names abbreviated (*naturreservat* → *nr*, *naturvårdsområde* →
    *naturvårdsomr.*), because the Montana cuts labels after about 24 characters.
- **Look** (#14): local streets 2 px and later (1.2 km / 650–900 m), so towns no longer read
  as a grey mass; half-density hatching for reserves and national parks; thin 100 m
  contours at 2 km. Lines are merged regardless of direction (`--allow-reverse-merge`):
  7–10 % fewer lines per level.
- **Snowmobile overlay outdoors** (#57): *Nej* and *Ingen information* are 5 px two-tone
  dashes (light dash, dark gap – Garmin line bitmaps have two colours); the 1836 marker
  has a white ring. Accepted in daylight.
- Tag schema 5 (`lm:gatunamn_nvdb`, `lm:i_bebyggelse`). Style options `relabel`, point
  pattern `label`, line patterns `hatch-sparse` and `dash-long`; `colour2` fills the gaps
  of bitmap lines and rings point icons.

### Measured

| | Result |
|---|---|
| All of Sweden with Topografi 250, cold conversion | 22 min 47 s, peak 4.6 GB RSS |
| Base map / overlay | 1.87 GB (v0.1: 1.89 GB), 410 tiles / 0.9 MB |

See [docs/benchmarks](docs/benchmarks/README.md#2026-11-21--v020-sweden-release-build).

### Device (Montana 700, firmware 25.70)

Every change was tried with a `--dev` map before merging; the record is in
[device-testing.md](docs/device-testing.md). The Montana has no address or street search, so
street names are for display only.

### Known limitations

- NVDB street names need a Lastkajen download per county or for Sweden; the release build
  measured here has none.
- 256 protected-area names are still longer than the device's label limit.
- No routing. Legend-sourced colours, mm-based widths and night colours: #68. The
  Topografi 50 structure change on 2027-05-04 (#56) is parked until test data exist.

## v0.1.0 – 2026-11-20

First release: a nationwide Garmin map from Lantmäteriet's Topografi 50, with a separate
snowmobile overlay, built, verified and accepted on a Garmin Montana 700. The release
contains code, styles and build instructions only. Maps are built locally from the free
Geotorget deliveries; no map data is distributed.

### Maps

- **LM Topo50** (`lm-topo50.img`, family 5750): all 13 themes and 44 layers of Topografi 50.
  Every object type has a style rule or a documented drop. Unicode labels, Sámi characters
  included. Searchable place names. Overview levels use Lantmäteriet's own generalised
  polygons from **Topografi 250** (resolution 18) and optionally **Topografi 100**
  (resolution 20), with joined forest and dissolved lakes when only Topografi 50 is used.
- **LM Skoterleder** (`lm-skoter.img`, family 5751): transparent, toggleable overlay of
  winter trails 1847/1848 styled by *skoterkörning tillåten* (Påbjuden, Ja, Nej, Ingen
  information) and the 1836 mandatory-route markers.
- **OSM Skoterkomplement** (optional, family 5754): snowmobile trails from a local
  OpenStreetMap extract, kept as a separate map (ODbL, for local use).

### Tool (`lm-garmin`)

- `unpack`: zips → local GeoPackage cache with a manifest.
- `convert`: GeoPackage → OSM PBF with style-independent `lm:*` tags
  ([tag schema](docs/tag-schema.md)).
- `build`: convert → splitter → mkgmap per product. Regions: all of Sweden, bounding boxes,
  counties and municipalities by name or SCB code, named development areas, several areas
  in one map. `--dev` builds with their own Garmin IDs. Stage cache: a style edit reuses
  converted data and tiles.
- `style generate`: mkgmap rules, TYP and the [translation table](docs/translation-table.md)
  from `styles/*/mapping.csv`.
- `verify`: decodes the built `.img` (mkgmap's reader) and checks tiles, types and labels;
  CI also enforces per-level feature budgets and snowmobile completeness.
- `coverage`: share of GPX tracks within 25/50 m of the built snowmobile overlay.
- `render`: renders the compiled map and compares it with the Karta 1:50 000 raster.
- `cache`: inspect or clean cached build stages.
- `install`: verified, atomic copy to a connected Garmin, removing macOS `._` files.

### Measured (Apple M5, 16 GB)

| | Result |
|---|---|
| All of Sweden, cold cache | 21 min 36 s, peak 4.6 GB RSS |
| All of Sweden with Topografi 250, cached conversion | 11 min 9 s |
| Base map / overlay | 1.89 GB, 410 tiles / 0.9 MB |
| One county (Gotland) | 19 s |
| Development map (Täby + Hemavan) | about 10 s |

See [docs/benchmarks](docs/benchmarks/README.md).

### Device (Montana 700, firmware 25.70)

Accepted: install, map listing, redraw in seconds, street hierarchy and names in Täby,
contours and Sámi names around Tärnaby, town search (Vallentuna), overlay toggle and all
four trail statuses plus the 1836 marker at Syter. Not yet done: a daylight check of the
overlay at normal brightness. See the [device record](docs/device-testing.md).

### Known limitations

- No street names: Topografi 50 has none (`gatunamn` is empty).
- No routing.
- Label density and priority at the 2 km zoom, and the look of hatching and dashes, still
  need work (#14, #16).
