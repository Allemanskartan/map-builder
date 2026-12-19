# Runbook: refresh the data and rebuild the maps

From new deliveries of Topografi 50 and NVDB to a release map for the device and new tiles for
the website (#128). Written 2026-12-04 from the deliveries and builds of November and December
2026. The December rehearsal (#194) reuses the existing source deliveries. The first
refresh with fresh inputs, device acceptance and publication is still pending (#128).

Plan for about 90 minutes of computer time, plus the downloads, the check on the device and the
upload. The builds need a Mac with 16 GB RAM and about 80 GB of free disk.

| Step | Time (Apple M5, 16 GB) |
|---|---|
| [1. Download](#1-download-the-deliveries) | depends on the connection; about 25 GB if everything is new |
| [2. Unpack](#2-unpack) | 2 min |
| [3. NVDB extract](#3-extract-nvdb) | 4 min |
| [4. Dev build](#4-dev-build) | 4 min |
| [5. Device map](#5-build-the-device-map) | 30 min, and 7 min to verify |
| [6. Web tiles](#6-build-the-web-tiles) | 22 min, and 10 min for terrain |
| [7. Release and publish](#7-record-release-and-publish) | device check, 18 min to copy the map, 10 min to upload the tiles |

## When

| Data | New version | Order again |
|---|---|---|
| Topografi 50, 100, 250, 1M | yearly; the next structure is 2027.05, from 2027-05-04 | for every refresh. Take all four together, so that the zoom levels agree |
| NVDB | continuously; the delivery names its *Betraktelsedatum* | for every refresh |
| Markhöjdmodell grid 50+ | not updated (*hdb*, last revised 2004) | no, reuse the old delivery |
| SCB's boundaries (`admin-index.zip`) | when counties or municipalities change | rarely |

**The first delivery with structure 2027.05** needs extra checks: see [below](#the-202705-structure).

## 1. Download the deliveries

Keep every delivery as downloaded, in a folder of its own, and keep the old ones until the new
map is accepted. The folders can be on a NAS. The names below are the ones Geotorget gives.

```
$DATA/
├── LM2026:173692 - Topografi 50 Nedladdning, vektor/     13 theme zips + uttag.json, 5.0 GB
├── LM2026:174946 - Topografi 100 Nedladdning, vektor/    13 theme zips + uttag.json, 2 GB
├── LM2026:174947 - Topografi 250 Nedladdning, vektor/    13 theme zips + uttag.json, 0.3 GB
├── LM2026:181367 - Topografi 1M Nedladdning, vektor/     10 theme zips + uttag.json, 23 MB
├── LM2026:176630 - Markhöjdmodell Nedladdning, grid 50+/ 76 zips (61_3.zip, …), 1.6 GB
└── NVDB 2026-11-17 - Lastkajen/                          county zips, 12 GB
```

**Lantmäteriet**, at [Geotorget](https://geotorget.lantmateriet.se/) (free account, CC0). Order
each Topografi product as *Nedladdning, vektor*, area *Sverige*, format GeoPackage. Note the date
you downloaded Topografi 50: the website shows it.

**Trafikverket**, at [Lastkajen](https://www.trafikverket.se/lastkajen) (free account, CC0):
*Färdiga datapaket → 1. Väg → Länsfiler NVDB-data*.

- Take the **GeoPackage** file of all 21 counties. The nationwide *Sverigefiler utvalda NVDB-data*
  have no street names.
- **Check the size of each zip.** On 2026-11-17 the GeoPackage zip for **Dalarna** was 589 bytes and
  empty. Check the FileGDB alternative and compare its layers before using it.
- Download all counties on the same day, so that the roads meet at the county borders.

**Afterwards**, note the download date and anything odd in a `README.txt` in the folder. On macOS,
ignore the `._*` files that appear on a network share; the tool does.

## 2. Unpack

Set the paths once. Quote them: the names have spaces, commas and colons.

```bash
DATA="/path/to/deliveries"
CACHE=~/.cache/allemanskartan
T50="$DATA/LM2026:173692 - Topografi 50 Nedladdning, vektor"
T100="$DATA/LM2026:174946 - Topografi 100 Nedladdning, vektor"
T250="$DATA/LM2026:174947 - Topografi 250 Nedladdning, vektor"
T1M="$DATA/LM2026:181367 - Topografi 1M Nedladdning, vektor"
DEM="$DATA/LM2026:176630 - Markhöjdmodell Nedladdning, grid 50+"
NVDB="$DATA/NVDB 2026-11-17 - Lastkajen"
SMALL=~/allemanskartan-data/2026-11      # a local folder for the smaller scales
```

**Topografi 50** goes to `<cache>/gpkg`, where the build looks for it. Move the old files away
first. `unpack` replaces files with the same name but never removes any, and the build reads every
GeoPackage in the folder: a theme that has changed its name would be there twice.

```bash
mv "$CACHE/gpkg" "$CACHE/gpkg-old"       # build the old data again with --gpkg-dir "$CACHE/gpkg-old"
uv run allemanskartan unpack "$T50"
```

`manifest.json` in the folder records the delivery and the checksum of every zip. Running `unpack`
again does nothing unless a zip has changed.

**Look for new object types.** The build says nothing about a type of Topografi 50 that has no row in
`mapping.csv`: it is converted and then not drawn.

```bash
uv run python scripts/new_object_types.py
```

It should end with `0 object types without a row`. Give each new type a row in
`styles/topo50/mapping.csv` (or a `drop` row with a reason), add it to
[data-inventory.md](data-inventory.md) and run `allemanskartan style generate`.

**Topografi 100, 250 and 1M** each need a folder of their own. `--cache` sets where `unpack` writes:

```bash
uv run allemanskartan --cache "$SMALL/topo100" unpack "$T100"   # → $SMALL/topo100/gpkg
uv run allemanskartan --cache "$SMALL/topo250" unpack "$T250"
uv run allemanskartan --cache "$SMALL/topo1m"  unpack "$T1M"
```

Unpack them to a **local disk**. On 2026-12-04 the Sweden build stopped after 21 minutes with
`access permission denied`, because SQLite could not open a Topografi 250 file on a read-only
network share.

What the build reads from them:

| Product | Themes | Used for | Without it |
|---|---|---|---|
| Topografi 100 | `mark` | web z8–9; the device's 2 km level (optional, not in the release map) | no land cover at z8–9 |
| Topografi 250 | `mark` | the device's 8 km level | large areas show the dark background |
| Topografi 250 | `text`, `hojd`, `kommunikation` | web z4–11: towns, names, contours, heights, trails | **no warning** for a missing file; that content is just gone |
| Topografi 250 | `text` | Garmin overview town ranks with 1M | required for Green |
| Topografi 1M | `mark`, `kommunikation` | Garmin forest, water and major roads at resolution 16 | omit the flag for the previous overview |
| Topografi 1M | `mark`, `text`, roads, railways, borders, rivers | web z0–7 | the web map is empty below z8 |

## 3. Extract NVDB

The extract keeps the street names and the road network of all counties in one file (2.3 GB).

**List the files, do not pass the folder** if it holds a county in both formats: the folder would
give that county twice.

```bash
NAME=sverige-2026-11-17                  # a new folder for every extract
FILES=("$NVDB"/*GeoPackage*.zip "$NVDB"/nvdb_dalarnas_lan_FileGDB*.zip)
echo ${#FILES[@]}                        # must be 21
uv run allemanskartan nvdb extract "${FILES[@]}" --out "$CACHE/nvdb/$NAME/nvdb-names.gpkg"
```

### December 2026 county selection

For the 2026-12-18 download, use Dalarna GeoPackage and Värmland FileGDB.
Värmland GeoPackage has a network but lacks `NVDB_DK_O_37_Vaghinder`.
The FileGDB has no explicit *Betraktelsedatum*. Keep its date unconfirmed.
Select 20 GeoPackages plus one FileGDB, excluding AppleDouble files and
the duplicate county. With the decoded Lastkajen filenames in zsh:

```zsh
NVDB="$DATA/NVDB 2026-12-18 - Lastkajen"
FILES=("$NVDB"/V*rmlands_*_FileGDB.zip)
for file in "$NVDB"/*_GeoPackage.zip; do
  [[ ${file%_GeoPackage.zip} == ${FILES[1]%_FileGDB.zip} ]] || FILES+=("$file")
done
print -l -- "${FILES[@]}"
```

Check for 21 distinct counties before passing this list to the extract command
with a new output directory. Recreate any earlier Värmland extract made with
v0.12.0. Its FileGDB reader skipped barrier codes 6 and 7.

The 2026-12-18 FileGDB and 2026-11-17 GeoPackage had 2,439 unique exact
matches among 2,440 barriers by link sequence and measure. All seven events
missing from the FileGDB domain list matched: code 6 was one
`spårviddshinder`, code 7 six `stenhinder`. A local link check closed six
short pieces to motor vehicles. The seventh event was on the cycle network.
The unmatched position was a separate code 4 event.

### Extract checks

Check the output and the sidecar `nvdb-names.json`:

- Every county has a line, with both name layers and `network … links`. *no routing network* means
  that cars cannot be routed there.
- All counties have the same *Betraktelsedatum*. FileGDB files have none.
- The number of names is close to the last one: 898,273 lines from 21 files (2026-11-17).

`--nvdb-dir` reads every GeoPackage in its folder, so each extract needs its own. An extract made by
an older version of the tool may lack layers that a newer one reads. The changelog says when a new
extract is needed. Use an extract made with v0.11.0 or later for barriers, ramps and
conditional speed limits. Check directional speed limits.

## 4. Dev build

Find problems with a town and a mountain municipality before building for half an hour. This takes
about 4 minutes, most of it for the terrain tiles.

```bash
uv run allemanskartan build --municipality Täby --municipality Storuman --dev --web \
  --topo100-dir "$SMALL/topo100/gpkg" --topo250-dir "$SMALL/topo250/gpkg" \
  --topo1m-dir "$SMALL/topo1m/gpkg" --nvdb-dir "$CACHE/nvdb/$NAME" --dem-dir "$DEM" --out dist/dev-refresh
uv run allemanskartan verify dist/dev-refresh/*.img
```

Municipality names need SCB's boundaries in `<cache>/admin-index.zip`
([README](../README.md#build-by-county-or-municipality)).

| Message | Meaning |
|---|---|
| `WARNING: <layer> has no column for <tags>` | The delivery lacks a column that the style reads, and what it draws disappears. Also in `build-report.json` as `missing_columns`. **Do not release** before you know why (#56). |
| `unknown layers (add them to THEME_LAYERS)` | A new layer. Add it last in its theme in `convert.py` (the order fixes the OSM ids) and give its object types rows in `mapping.csv`. |
| `… has unmapped object type …` | A new object type in Topografi 100, 250 or 1M. It needs a row in `mapping.csv`. |
| `missing spatial index` | A damaged or changed GeoPackage. Download it again. |
| `vector: no --topo…-dir` | A folder is missing on the command line. |

Compare the report with the last one: the number of features per theme should change by a few
percent at most.

## 5. Build the device map

Prepare the version in pyproject.toml and src/allemanskartan/__init__.py
and refresh uv.lock before the final build. Since #184 the version appears
on the device, so bumping it afterwards mislabels the maps. Commit first and
record the full SHA. Build the release map from code on `main`.

```bash
uv run allemanskartan build --region sweden --jobs 10 --topo250-dir "$SMALL/topo250/gpkg" \
  --topo1m-dir "$SMALL/topo1m/gpkg" \
  --nvdb-dir "$CACHE/nvdb/$NAME" --dem-dir "$DEM" --layout layout/sweden \
  --out dist/sweden-refresh 2>&1 | tee dist/sweden-refresh.log
uv run allemanskartan verify dist/sweden-refresh/allemanskartan.img dist/sweden-refresh/allemanskartan-skoter.img
```

Check that `garmin_overview` is `green` in the build report and review the
`green:sweden` object and town counts after any source update.

Compare with the last build in [docs/benchmarks](benchmarks/README.md):

| | v0.8.0 | v0.9.0 (with `--layout`) |
|---|---:|---:|
| Base map | 2.49 GB, 434 tiles (the limit is 3.5 GB) | 2.52 GB, 514 tiles |
| Roads / one-way / turn restrictions | 1,846,744 / 41,455 / 1,695 | 1,859,494 / 41,611 / 1,694 |
| Road length with an NVDB name | 40.4 % | 40.4 % |
| NVDB joins | 456,838 crossings, 179,740 connectors | 383,954 crossings, 204,916 touches, 186,431 connectors |
| Routing islands (`compile` in the report) | 10,424 | 5,647 |

A large drop in any of them means that something in the data has changed.

`--layout` also writes the 12 region files for download to `dist/sweden-refresh/offline`, with the
snowmobile overlay and `manifest.json` (README, *Region files for download*). With the layout
the base map has 178 tiles and 2.45 GB (2026-12-19). Keep it under about 200 tiles: the
Montana 700 draws no more than that in one view (#234). If mkgmap stops because a tile is too
large, the new delivery has outgrown the layout: compute the tiles again from the sizes in the
last base map (README, *Region files for download*). If the region bounds in `regions.json` change,
say on the download page that the regions have moved.

### What is built again

Every stage is cached by the checksums of its inputs, so nothing has to be cleared by hand.

| Change | Runs again |
|---|---|
| Topografi 50 or NVDB | everything except `dem` and `terrain` |
| Topografi 100 or 250 | the overview extracts, and then the device map and the tiles that use them |
| Topografi 1M | web extract and `vector`, plus Garmin overview and base map for changes to land or roads |
| The tool's version number or the conversion code | the conversion (about 17 min) and what follows |
| Only a style | split and compile of that map, or `vector` |

Raising the version number therefore makes the next build convert again. v0.8.0 was built first and
got its number in the release commit.

A build removes no old stages. A Sweden build leaves 11–14 GB in `<cache>/stages`, and a web build
about 4 GB more. After the release, remove what the release build no longer uses:

```sh
allemanskartan cache prune --older-than 7           # lists what would go
allemanskartan cache prune --older-than 7 --delete
```

`--max-size GB` also removes the least recently used outputs until the rest fit. Outputs used in
the last 24 hours always stay, so the release build can be rerun from its cache.
`allemanskartan cache clean` removes all stages; the next build then starts cold.

## 6. Build the web tiles

For a complete rehearsal use one web build. Each invocation replaces
build-report.json, even when it leaves previously built files in place.
Keep the Garmin and web reports in different directories. The explicit
foot-graph product is not added by --web.

```bash
uv run allemanskartan build --region sweden --jobs 10 \
  --products vector,terrain,search,car-graph,foot-graph \
  --topo100-dir "$SMALL/topo100/gpkg" --topo250-dir "$SMALL/topo250/gpkg" \
  --topo1m-dir "$SMALL/topo1m/gpkg" --nvdb-dir "$CACHE/nvdb/$NAME" \
  --dem-dir "$DEM" --out dist/web-refresh
uv run python -m allemanskartan.route_check dist/web-refresh/web > dist/web-refresh/routes.json
```

Check [NVDB corrections](delivery.md#nvdb-corrections) in the national inventory
and compare with the accepted delivery. For example, `sandavagen-throughban`
matched one row on 2026-11-17 (#199). Investigate changed counts, unmatched
rules and missing sequences against the new extract and cited regulation.
A missing sequence can mean a new identifier or incomplete coverage.
Keep the correction until the source change is understood. Check the affected
routes again after any adjustment.

Review the [routing regression report](route-check.md) before accepting a delivery.
Check the [walking and cycling blocks](foot-graph.md) whenever Topografi 50,
NVDB, access logic or network joins change. Check the car graph on those
changes too. Both require one national conversion. The two municipalities
in step 4 cannot test connectivity across independently converted regions.
Compare route reachability, distances and block counts with the
[reference probes](benchmarks/2026-12-13-foot-v1.md).

For partial rebuilds use the commands below with distinct output folders
if you need to keep multiple reports.

**Vector only**

```bash
uv run allemanskartan build --region sweden --products vector --jobs 10 \
  --topo100-dir "$SMALL/topo100/gpkg" --topo250-dir "$SMALL/topo250/gpkg" \
  --topo1m-dir "$SMALL/topo1m/gpkg" --nvdb-dir "$CACHE/nvdb/$NAME" --out dist/web-refresh
```

The conversion is reused from step 5 if the code and the data are the same. The result is
`dist/web-refresh/web/vector.pmtiles`, about 4.2 GB. Keep the adjacent `style.json` and
`maplibre-night.json` together with both densities of the day and night sprite sheets.
The night JSON supplies paint overrides for the day style.

**Terrain** only if the elevation model or `terrain.py` has changed. Otherwise the website keeps its
`terrain.pmtiles`.

```bash
uv run allemanskartan build --region sweden --products terrain --dem-dir "$DEM" --out dist/web-refresh
```

**Search index** whenever Topografi 50 or NVDB is new (26 s, [search-index.md](search-index.md)):

```bash
uv run allemanskartan build --region sweden --products search --nvdb-dir "$CACHE/nvdb/$NAME" \
  --out dist/web-refresh
```

The result is `dist/web-refresh/web/search/`, about 6,900 files and 39 MB, and `pack.txt` with all of
them in one file for the web app's offline search.

**Car routing graph** whenever NVDB is new, or `car_graph.py` has changed (about 40 s with the
conversion reused, [car-graph.md](car-graph.md)):

```bash
uv run allemanskartan build --region sweden --products car-graph --nvdb-dir "$CACHE/nvdb/$NAME" \
  --out dist/web-refresh
```

The result is `dist/web-refresh/web/car-graph/`: `car-graph.json` and the four binaries
`car-graph.bin`, `car-shape.bin`, `car-limits.bin` and `car-names.bin`. Keep all five from the
same build. Check the counts against [car-graph.md](car-graph.md) and run the
[delivery inventory and verification](delivery.md) on the complete reports before publication.

`verify` does not read PMTiles yet. Check the archive's header and layers:

```bash
uv run python -c "
from pathlib import Path
from allemanskartan.webgen import pmtiles_info
i = pmtiles_info(Path('dist/web-refresh/web/vector.pmtiles'))
print(i['min_zoom'], i['max_zoom'], i['bounds'], i['addressed_tiles'])
print([l['id'] for l in i['metadata']['vector_layers']])"
```

Expect z0–14, bounds around 7.5–26.0° E and 54.8–69.2° N, about 658,300 tiles and 11 layers. Then
look at the map on the website's local page, at every zoom from 4 to 14:

- **Cities, coast and mountains**, for example Stockholm and Mälaren, Göteborg, Siljan, Skåne, Gotland
  and Kebnekaise. Names and contours should show at z8–11.
- **The border.** *Ej karterat område* must not cover Sweden at any zoom.

**The area outside Sweden** on the website is a file of its own, made from Topografi 1M and 100.
Write it again when those are new, and compare it with the old one before replacing
`src/map/outside.json` in the website repository:

```bash
uv run python scripts/web_outside.py "$SMALL/topo1m/gpkg" "$SMALL/topo100/gpkg" dist/web-refresh/outside.json
```

## 7. Record, release and publish

1. **Benchmark.** Add an entry to [docs/benchmarks/README.md](benchmarks/README.md): commit,
   deliveries, times, sizes and what `verify` said. Copy `build-report.json` there as
   `<date>-build-sweden-<version>.json` and remove your home folder from its paths.
2. **Device.** Identify the SD card by its contents and capacity. Both volumes can have
   the same label. Use the card for test files and avoid writing to internal flash. Go through the
   [release checklist](device-testing.md#release-checklist) on the Montana 700.
3. **Release.** Check the built version against the version prepared in step 5,
   update `CHANGELOG.md`, README and `AGENTS.md`, and tag the verified revision. The release
   notes state the **delivery dates**:
   - Topografi 50: delivery number and data date. The date is `last_change` in the GeoPackage:
     `sqlite3 "$CACHE/gpkg/mark_sverige.gpkg" "select max(last_change) from gpkg_contents"`.
   - NVDB: `nvdb.betraktelsedatum` in `build-report.json`.

   A release holds code and styles only, **never map data**.
4. **Website.** Upload the tiles with `npm run publish-data` in the website repository and change the
   site in a pull request: `docs/runbooks/cloudflare-setup.md` there, section 6. Its `--topografi50`
   is the day the delivery was downloaded and `--nvdb` is the *Betraktelsedatum*. The About page
   shows both.
5. **Clean up** when the map and the website are accepted: `gpkg-old`, the old NVDB extract, the old
   stages and old files in `dist/`. Keep the deliveries.

## The 2027.05 structure

Lantmäteriet changes the structure of Topografi 50 and 100 on 2027-05-04. The tool reads both
structures ([ADR-0008](adr/0008-topografi-50-2027-structure.md)), but has only been tried on test
data. With the first real delivery (#56), also check that:

- [ ] the dev build in step 4 reports no `missing_columns`. Road numbers (`vardvagnummer`) were missing
      in the first test data;
- [ ] cycle paths (1623) come from the new layer `cykelvaglinje`, which was empty in the test data,
      and no longer from `ovrig_vag`;
- [ ] Topografi 100 still has `mark_sverige.gpkg` with the layers `mark` and `sankmark`;
- [ ] the fixture `tatort_659_67_00_2027` is made again from the real data with
      `scripts/make_fixtures.py`, and the tests pass;
- [ ] [data-inventory.md](data-inventory.md) describes the new delivery.
