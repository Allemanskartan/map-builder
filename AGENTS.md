# AGENTS.md – working on Allemanskartan

The repository is `Allemanskartan/map-builder` (was `nilande/lm-garmin`, then
`nilande/allemanskartan`); the tool, package and command stay `allemanskartan`.
The project was called `lm-garmin` until v0.7 (#131); older records (ADRs, device tests,
benchmarks, CHANGELOG) keep the old file and map names (`lm-topo50.img`, *LM Topo50*).

Guide for coding agents (Codex, Claude Code) and new contributors. Read this first, then
[docs/PLAN.md](docs/PLAN.md).

## What this is

A Python CLI that turns Lantmäteriet's **Topografi 50** (GeoPackage, CC0) into Garmin `.img`
maps for a **Garmin Montana 700**: a base map (`allemanskartan.img`) styled like Karta 1:50 000,
plus a transparent **snowmobile overlay** (`allemanskartan-skoter.img`).

Pipeline: `unpack` (zip → GeoPackage cache) → `convert` (GeoPackage → OSM PBF with `lm:*`
tags) → splitter → mkgmap (style + TYP generated from `styles/*/mapping.csv`) → `verify`
(decode the built `.img` with `java/ImgDump.java`).

## Commands

```bash
uv sync && uv run allemanskartan tools fetch          # deps + pinned mkgmap r4924 / splitter r654 / Planetiler v0.10.2
uv run ruff check . && uv run ruff format --check .
uv run pytest -q                                  # unit tests (~2 s)
uv run pytest -q -m integration                   # builds the 3 fixtures to .img (~15 s, needs Java)
uv run allemanskartan style generate                   # after editing styles/*/mapping.csv – commit the output
uv run allemanskartan build --area taby --area hemavan --dev --out dist/dev   # ~10 s dev map
uv run allemanskartan build --region sweden --out dist/sweden                 # ~17 min, 2 GB
uv run allemanskartan build --region sweden --layout layout/sweden --out dist/sweden  # + 12 region files in offline/
uv run allemanskartan verify dist/dev/allemanskartan-dev.img
uv run allemanskartan install dist/dev/*.img           # to a connected device at /Volumes/GARMIN
uv run allemanskartan build --municipality Täby --products vector --out dist/web   # web tiles only (ADR-0012)
uv run allemanskartan build --municipality Täby --products terrain --dem-dir <grid 50+> --out dist/web   # hillshade tiles
uv run allemanskartan build --municipality Täby --products search --nvdb-dir <nvdb> --out dist/web   # search index (docs/search-index.md)
uv run allemanskartan build --region sweden --products car-graph --nvdb-dir <nvdb> --out dist/web   # car routing graph (docs/car-graph.md)
```

Java: `$ALLEMANSKARTAN_JAVA`, `$JAVA_HOME`, Homebrew `openjdk` or `java` on PATH (21+, for Planetiler).
Data cache: `$ALLEMANSKARTAN_CACHE` or `~/.cache/allemanskartan` (unpacked GeoPackages in `gpkg/`).

## Rules

- **No map data in the repo**, releases or CI artifacts. The only exception is `tests/data/`
  (four clipped fixtures, one with the 2027.05 structure, + two raster cut-outs, made by
  `scripts/make_fixtures.py`).
- **Never commit the Skoterleder.org GPX** (OSM-derived, ODbL); use it only locally.
- Code, docs and issues in **English**; the README has a Swedish summary.
- Map users report through the Swedish issue form `.github/ISSUE_TEMPLATE/forbattringsforslag.yml`
  (label `feedback`). Answer them in Swedish; issues you open yourself stay in English.
- Styles: edit only `mapping.csv` (its `web` column picks the web tile layer and zoom range, `layer:min-max`, ADR-0012) and, for the look of the web map, `styles/topo50/web.csv` (measured in Karta 1:50 000, never copied from the Garmin look), then run `allemanskartan style generate`; the generated files
  carry a header and a test fails if they are stale. Every Lantmäteriet object type needs a
  row (or a `drop` row with a reason) – a test enforces it.
- Garmin ids: base 5750, overlay 5751, dev builds 5752/5753 (`products.py`). Every map file
  must have its own tile-number range, or the device silently skips it.
- Keep `THEME_LAYERS` order in `convert.py` fixed (it defines OSM id ranges); bump
  `SCHEMA_VERSION` in `tags.py` when tag meaning changes (`docs/tag-schema.md`).
- Commit messages end with a `Co-Authored-By:` line for the agent; PRs go to `main`.

## Device lessons (Montana 700) – see docs/device-testing.md

- Unicode maps work (Sami á ŋ č Č đ ŧ display correctly).
- Montana 25.70 (#80): with transparent TYP city icons, `0x0e00` and `0x0f00`
  display black labels. The `0x2800` label is dark blue with identical glyph weight
  to `0x0a00` at 80, 250 and 400 m. Pairing it with a full-detail `0x0e00` is
  searchable but changes colour with zoom. See docs/device-testing.md.
  Geographic POIs (`0x65xx`/`0x66xx`) alone do not draw names.
  Reselect the search map independently of Map Manager.
- Roads must use standard road types (`0x01`–`0x13`); extended line types were not visible.
- Contour labels are read as **feet** by the device → label `${ele|conv:m=>ft}`.
- TYP line widths are fixed pixels, independent of zoom.
- Street names can be switched off per activity profile: *Map Setup › Advanced Setup ›
  Zoom Levels › Street Label = Off* hides them while place names and road-number shields stay
  (2026-11-22, #81). Text sizes in that menu do not change our labels.
- *Map Points* (zoom Off) hides POI symbols only; *Land Cover* hides land polygons (zoom Off)
  or their labels and **contour labels** (text None). City points and `0x28xx` label points
  follow neither (label-category kit, 2026-11-23, #81).
- Activity profiles are `Garmin/Profiles/<name>.gpf` (XML). Edits from the computer apply
  only to profiles that are **not active**: the device writes the active profile from memory
  over its file on USB connect and on profile switch; a new `.gpf` appears as a new profile
  (2026-11-23, #81).
- TYP `FontStyle` works on **lines only** (SmallFont is clearly smaller); point labels ignore
  TYP font size and colour. Unstyled city types `0x0e00`–`0x1100` lacked labels and colour on
  lines had no visible effect (label kit, 2026-11-22).
- Terrain shading (#90): only via *Map Sets › Shaded Relief* (profile `ShadedReliefEnabled`
  0/2), day colours only, from any loaded map with a DEM. mkgmap needs one `--dem-dists`
  value per level or the device ignores the DEM; shading stops below the 120 m scale.
- Street search (#72): a street resolves only when its road has `mkgmap:city` set **in the
  style** (input tags are ignored with our style); the device asks for a house number first
  and falls back to the street when the map has none (2026-11-25).
- Night mode uses the TYP night colours (generated by `stylegen.night`, #92); without them
  day and night looked the same. Labels are drawn white at night by the device.
- Routing (#28): the device routes on our map with the walking and cycling profiles; to
  test a route that does not start at the current position use the *Route Planner*
  (setting a position by hand in demo mode is hard to find). Only standard line types
  `0x01–0x3f` can be routable (mkgmap), and lines connect only at shared OSM nodes.
- Access restrictions (`mkgmap:car=no` etc.) are honoured while a legal route exists (E18
  closed: car and foot routes go round it), but a map with *every* road closed to cars still
  gives car routes on them, with no warning (2026-11-28, #109). Car routing on Topografi 50
  geometry is unsupported (ADR-0009); cars route on the NVDB network in the same map
  (ADR-0010).
- Region files cut from one build with `--layout` (same family, own tile numbers) load side by
  side as one map: routes cross from one file to the next, by car and on foot, with no gaps,
  and search lists one *Allemanskartan* (2026-12-05).
- Map Manager titles carry the tool version, e.g. *Allemanskartan 0.9.0*, so two builds
  on the device (internal memory and SD card) can be told apart (#184, 2026-12-12). Put test
  maps on the SD card to spare the internal flash.
- The device routes on one map per area: a separate NVDB road map next to the Topografi 50
  map was ignored where both exist (#105). Roads and paths must be in one routable map.
- Extended types: subtype ≤ `0x1f` (mkgmap rejects more); a fully transparent TYP line is
  rejected (use pattern `label`).

## Release status

**v1.0.0** (2026-12-24) – national Garmin and web products built from 74a52e3 with the
December 2026 deliveries. 178 sheets, 12 regions, all 23 route checks passed. Same map
content as RC a609de9, which passed national and regional Montana tests and local web
acceptance (#224). Tagged and released on GitHub. Map files and website are published separately.

**v0.12.0** (2026-12-19) – national Garmin and web products built from 86b5315.
All 23 route checks passed. Montana 700 results and zoom references in docs/device-testing.md.
The overview issue was addressed in #234. December refresh inputs were excluded.

**v0.11.2** (2026-12-17) – vector builds ship a night paint patch and night sprites (#217,
#219). Delivery totals include all four car graph binaries (#218). Verified all products
in Hemavan and retained the v0.11.0 national Garmin files (#220).

**v0.11.1** (2026-12-17): "Road names" – `car-names.bin` in the web car graph (#212), conversion
peak 23.7 → 8.6 GB with PBFs identical to v0.11.0 apart from the version (#211), `cache prune` (#195). No new map or device
check: the v0.11.0 Sweden map and region files stay current. The car graph from this version
equals the one live on the site (`car-graph/2026-12-17-dc1975ff`).

**v0.11.0** (2026-12-16): "Reproducible map deliveries" – delivery manifest, verify and compare
(#191, #192, docs/delivery.md), ADR-0013 (#193), Sweden rehearsal (#194). Car network: NVDB road
barriers close short pieces to cars (#201), `nvdb_corrections` drops known NVDB errors (#199,
Sandavägen), the web car graph flags roundabouts and ramps (#203, #202) and gets posted limits in
`car-limits.bin` (#200). Tag schema 12; needs a new `nvdb extract` (`sverige8`). Sweden 2.53 GB in
514 tiles, 1,983,986 roads, 5,647 routing islands; 32 min with a cold conversion (23.7 GB
footprint). Montana 700 (2026-12-16, SD card): car routes go round the locked gate on Hagbyvägen
and along Sandavägen (docs/device-testing.md).

**v0.10.0** (2026-12-13) – Foot and bike graph (#188) and versioned map names (#184).
Explicit `--products foot-graph` with `--nvdb-dir`, one joined conversion, spatial
blocks and lazy geometry. See docs/foot-graph.md and docs/benchmarks/2026-12-13-foot-v1.md.
The Montana comparison used the existing Sweden map. Preserve the explicit opt-in.

**v0.9.0** (2026-12-12): "Region files" – 12 region files for download from a fixed layout
(`--layout layout/sweden`, Allemanskartan/allemanskartan.se#12), paths joined to NVDB where they
only touch it (#179, PR #180): routing islands 10,407 → 5,647. Web products: search index with a
one-file pack (allemanskartan.se#14, #76) and the car routing graph (#182, docs/car-graph.md). Web
style work on #155 (Topografi 1M at z0–7, z8–11, wider roads from z15). Sweden 2.52 GB in 514
tiles, 16 min with a cached conversion. Release checklist passed on the Montana 700 (firmware
25.70) with the map on an SD card, including foot routes over two paths that #180 joins.

**v0.8.0** (2026-12-03): "Car guidance" – NVDB traffic bans close roads to cars, walking pace and
pedestrian streets get the lowest speed, roundabouts and ramps use Garmin's types, and roads
without a street name are named by their number (#140–#143, PR #144, ADR-0010; tag schema 8,
needs a new `nvdb extract`). Brown footpaths and grey power lines (#68). Web exports: vector
tiles, terrain tiles and a MapLibre style (ADR-0012, #145–#148, #155). Sweden 2.49 GB, 18 min with a
cached conversion (docs/benchmarks). Car navigation accepted after driving in Stockholm
(2026-12-03). Tagged on the commit the Sweden map was built from plus the release texts; later
web work on `main` is under *Unreleased*.

**v0.7.0** (2026-11-30): "Allemanskartan" – renamed tool, package, maps and files (#131,
PR #133); repository moved to `Allemanskartan/map-builder` (PR #136). Turn bans follow NVDB's
`FROM/TO_DIRECTION`, and only pieces that cover part of a ban's range are matched (#127,
PRs #134, #135): 1,747 of 2,042 written bans reach the map (86 %, was 58 %); the 295 dropped
are turns NVDB's one-way data already forbids. Sweden 2.49 GB in 27 min, 8.9 GB peak (the
lower v0.6 figure was a measurement artefact, see docs/benchmarks). ADR-0011: configure the map per activity profile on the device.
Installed on the Montana under the new names and checked (2026-11-30, #131 closed).

**v0.6.0** (2026-11-29): "Road navigation" – NVDB's road network routes cars, walking and
cycling on roads inside the Topografi 50 map, with Topografi 50 paths joined to it
(ADR-0010; #112 `nvdb_network.py`/`roadnet.py`, #113 joins in `network.py`, #114 style 0x12/
0x13). `verify` decodes one-way roads and turn restrictions (#119). Fixed before release: NVDB
rows with a planned end date kept, no zero-length ways (#123). Sweden 2.49 GB in 31 min,
6.9 GB peak; accepted on the Montana with the Sweden map (#115, #120).

**v0.5.0** (2026-11-28): "Off-road navigation" – routing for walking and cycling (#28:
junction nodes in `network.py`, routable path types, `--route`), duplicate routable lines
written once (#106), no junction at grade-separated crossings (#104), roads closed to cars
(#109 – the device still routes cars when nothing is open). Car routing on Topografi 50 is a
no-go (#99, ADR-0009). Checked on the Montana with Täby and Storuman dev maps only; **no
Sweden build or release checklist** – caught up in v0.6.

**v0.4.0** (2026-11-26): "Terrain" – terrain shading from Markhöjdmodell grid 50+ (#90,
`--dem-dir`), TYP night colours (#92) and street search by street name (#72: NVDB
municipality as city, named roads in NET, `--index --net`). Sweden 2.29 GB in 23 min.
Accepted on the Montana 700. Grid 50+ exists only as *hdb* on Geotorget.

**v0.3.0** (2026-11-23): "Street names" – NVDB street names in the release map (small
line font), lake and mountain labels restored (#79), county/municipality maps cut at the
border, Topografi 50 2027.05 structure supported side by side (ADR-0008, CI fixture), and
the device-side settings mapped (street names, contour labels, POI symbols, land cover per
activity profile; profiles writable from the computer when not active). Accepted on the
Montana 700.

**v0.2.0** (2026-11-21, see [CHANGELOG.md](CHANGELOG.md)): "Everyday map" – labels thinned
by text size class and harder in towns, searchable lakes and terrain names, optional NVDB
street names (`--nvdb-dir`, [street-names.md](docs/street-names.md)), road shields, calmer
street network and hatching, overlay readable outdoors. All accepted on the Montana 700
([device record](docs/device-testing.md)). v0.1.0 (2026-11-20) was the first release.

Device lessons added in v0.2: the device's zoom ↔ level mapping (2 km ≈ resolution 20,
1.2 km ≈ 21, 650–900 m ≈ 22, ≤ 400 m ≈ 23–24); labels are cut after about 24 characters;
geographic POIs (0x65xx/0x66xx) are searchable but unlabelled, label points (0x28xx) are
labelled but not searchable; TYP line bitmaps have two colours; `name` never replaces a
label already set (use `relabel`). *Where to?* lists *Addresses* only when a loaded map has street data (mkgmap `--net`/`--route`).

Next: the style comparison against Karta 1:50 000 is in docs/style-comparison.md (#68); its
brown footpaths and grey power lines were accepted on the Montana (2026-11-30). The convert
step is over the 8 GB memory target (docs/benchmarks). The stage cache is never pruned: each
Sweden build leaves 11–14 GB in `~/.cache/allemanskartan/stages`. The device
configuration is decided in ADR-0011: one base map, settings per activity profile; no
street-name overlay (#77 closed). House numbers: no open source (#101 closed, see
docs/street-names.md). [Topografi 50 2027.05](https://github.com/Allemanskartan/map-builder/milestone/11):
the real-data check when Lantmäteriet delivers (#56), with the
[data-refresh runbook](docs/data-refresh.md) (#128). M5
Later: packaging (#30, when others build the map), device profiles for other models (#78,
cp1252 #17), discreet small-place names (#80), the single-file bundle (#51), CI performance
trends (#26), build tuning (#27). Test iterations on single municipalities (Täby, Storuman)
with `--municipality … --dev`; one Sweden build is the final check before a release.

## Where things are

| Path | What |
|---|---|
| `src/allemanskartan/` | `unpack`, `region`, `tags`, `convert`, `network` (routing junctions), `products`, `stylegen`, `build`, `verify`, `install`, `tools`, `cli` |
| `styles/topo50/mapping.csv`, `styles/skoter/mapping.csv` | the style sources |
| `styles/topo50/web.csv` | the look of the web map (ADR-0012) |
| `java/ImgDump.java` | `.img` decoder on mkgmap's reader classes |
| `tests/unit`, `tests/integration`, `tests/data` | tests and fixtures (+ `expect/*.json`) |
| `docs/data-refresh.md` | runbook: from new deliveries to a release map and web tiles |
| `docs/search-index.md` | the website's search index: sources, format and how the site searches |
| `docs/car-graph.md` | the website's car routing graph: what is in it and the binary format |
| `layout/sweden/` | offline-map layout: region rectangles, tiles (`areas.list`) and names (site ADR-0003) |
| `docs/` | PLAN, ADRs (web exports: ADR-0012), data inventory, tag schema, spikes, device testing, benchmarks |
| `spikes/` | throw-away planning experiments – not production code |
