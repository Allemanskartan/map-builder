# Allemanskartan

**Open maps of Sweden for everyone who spends time outdoors.** Allemanskartan turns
Lantmäteriet's open topographic data **Topografi 50** into maps styled like the printed
**Karta 1:50 000**, and makes them freely available in formats that work where you need them:
on the hiking trail, the ski track, the paddling route or the snowmobile trail, with or
without mobile coverage. The name comes from *allemansrätten*, the Swedish right of public
access: like the land, the map should be open to all.

This repository holds the tool that builds the maps:

- **Web:** vector and terrain tiles, a MapLibre style and a search index of place and street
  names for the web map at
  [allemanskartan.se](https://allemanskartan.se). The builder also exports a
  [car graph](docs/car-graph.md) and an opt-in [walking and cycling graph](docs/foot-graph.md).
- **Offline:** maps for GPS devices in Garmin's `.img` format, tested on a **Garmin
  Montana 700**. Garmin's format is the only offline format supported for now.

> **v1.0.0** – 178 sheets for a complete national overview on Montana 700.
> [Replace all installed regions together](docs/data-refresh.md#regional-upgrade)
> when upgrading. Older files use different sheet numbers.
>
> **v0.12.0** – revised Garmin forest and rock colours, NVDB correction reports and
> [23 route checks](docs/route-check.md). National Garmin and web builds verified.
> **v0.11.2** – vector builds include night colours and sprites. Delivery checks cover
> both styles and all car graph files. This version retained the v0.11.0 Garmin map.
> **v0.11.1** – road names in the web car graph, and a third of the memory for the conversion.
> Same map as v0.11.0.
> **v0.11.0** – delivery manifests to verify and compare builds, road barriers that close roads
> to cars, and roundabout, ramp and posted speed limit data in the web car graph. Built and
> verified for all of Sweden; needs a new NVDB extract.
> **v0.10.0** – versioned Garmin map titles and a [walking and cycling graph](docs/foot-graph.md)
> for offline routing. Use `--products foot-graph` with a full NVDB extract.
> **v0.9.0** – the map comes as 12 region files for download, and paths join the road network
> where they only touch it: half as many routing islands. The build also writes a search index
> and a car routing graph for the web map. Built and verified for all of Sweden.
> **v0.8.0** – car guidance: roads closed to traffic are avoided, roundabout exits are counted
> and roads without a street name are named by their number. The build can also write vector
> and terrain tiles for a web map. Built and verified for all of Sweden.
> **v0.7.0** – 86 % of NVDB's turn bans reach the map (was 58 %). Built and verified
> for all of Sweden.
> **v0.6.0** – road navigation for cars, walking and cycling on Trafikverket's NVDB road
> network inside the map, with Lantmäteriet's paths and trails joined to it (one-way streets,
> turn restrictions, speed limits). Built for all of Sweden and accepted on a Garmin Montana
> 700. **v0.5.0** – routing for walking and cycling off road (trails, paths and the roads that
> lead to them).
> **v0.4.0** – the nationwide base map with NVDB street names, street search, terrain shading
> and night colours, and the separate Lantmäteriet snowmobile overlay, are built, verified and
> accepted on a Garmin Montana 700; the converter is ready for Lantmäteriet's 2027 structure
> change. See [CHANGELOG.md](CHANGELOG.md), the
> [device test record](docs/device-testing.md) and [AGENTS.md](AGENTS.md) for the state of the
> project and next steps.

Map data © Lantmäteriet (CC0). This repository contains **no map data** except small test
cut-outs in [`tests/data`](tests/data/PROVENANCE.md).

*An unofficial, independent project. It is not affiliated with, sponsored or endorsed by
Garmin, Lantmäteriet or Trafikverket; their names only say where the data comes from and
which device the maps are tested on. Garmin and Montana are trademarks of Garmin Ltd. or its
subsidiaries.*

## What it does

- Convert all 13 themes of Topografi 50 (GeoPackage, SWEREF 99 TM) to a routable-ready
  OSM intermediate, then compile it with [mkgmap](https://www.mkgmap.org.uk/) and a custom
  style and TYP file into `gmapsupp.img`.
- Build all of Sweden or just a region (bounding box, county, municipality).
- Build Lantmäteriet's snowmobile information (winter trails with *skoterkörning tillåten*
  Ja / Påbjuden / Nej / Ingen information, mandatory snowmobile routes) as a **separate,
  transparent overlay** that can be switched on and off on the device.
- Make place names searchable on the device.
- Routable for walking and cycling on roads, paths and trails. With `--nvdb-dir` and an
  NVDB extract that holds the road network, roads route on Trafikverket's NVDB network,
  for cars too: one-way streets, turn restrictions, speed limits and road classes, with the
  Topografi 50 paths and trails joined to it
  ([ADR-0010](docs/adr/0010-nvdb-road-routing-network.md); built for all of Sweden and
  checked on the Montana 700 in v0.6). **Without NVDB the map is not for car navigation**:
  Topografi 50 has no one-way streets or turn restrictions, and although the roads are
  closed to cars the device's driving profile can still compute routes on them, including
  against the traffic ([ADR-0009](docs/adr/0009-no-car-routing-on-topografi-50.md)).
- Verify the built map by decoding it again (snowmobile completeness, coverage metrics,
  rendering for visual comparison with Karta 1:50 000).

## Requirements

- Python ≥ 3.12 and [uv](https://docs.astral.sh/uv/)
- Java ≥ 21 (for mkgmap, splitter and Planetiler)
- GDAL command line tools – only for `scripts/make_fixtures.py`
- ~80 GB free local disk to build all of Sweden (the unpacked data alone is ~15 GB); a few
  counties need much less

On macOS:

```bash
brew install uv openjdk gdal
```

## Install (development)

```bash
git clone https://github.com/Allemanskartan/map-builder.git
cd map-builder
uv sync
uv run allemanskartan tools fetch      # downloads pinned mkgmap and splitter, verifies SHA-256
uv run pytest
```

## Get the data from Geotorget

1. Create a free account at [Geotorget](https://geotorget.lantmateriet.se/).
2. Order **Topografi 50 Nedladdning, vektor** (*Geodataprodukter → Topografi 50
   Nedladdning, vektor → Beställning*), area *Sverige* (or a county), format GeoPackage.
   The product is free (CC0).
3. Download the delivery. You get one zip per theme (`hojd_sverige.zip`, `mark_sverige.zip`, …)
   and `uttag.json` — about 5.4 GB zipped, 15.3 GB unpacked for all of Sweden.
4. For the release overview, order **Topografi 250** and **Topografi 1M**
   (Nedladdning, vektor, Sverige, GeoPackage, CC0). Unpack them separately
   on local storage as in the [refresh runbook](docs/data-refresh.md).
   Garmin uses `mark` and `text` from 250 and `mark` and `kommunikation` from 1M.
   Without 250, large areas at 8 km can show the dark background colour
   ([device test](docs/device-testing.md#täby-overview-retest)).
5. Optional, for **street names**: Trafikverket's road database **NVDB** (CC0). Create a
   free account at [Lastkajen](https://www.trafikverket.se/lastkajen) and open *Färdiga
   datapaket → 1. Väg → Länsfiler NVDB-data*. Download the **GeoPackage** file of each
   county you build (`<Län>_geopackage.zip`; all 21 for Sweden). The FileGDB file of a county
   also works. Take it when the county's GeoPackage is incomplete, which varies between
   downloads: **Dalarna** in 2026-11 and **Värmland** in 2026-12
   ([which and why](docs/data-refresh.md#3-extract-nvdb)). The nationwide *Sverigefiler utvalda
   NVDB-data* have **no** street names. A county file is 0.2–2.2 GB unpacked with about 124 layers; keep only the
   street names and the road network in one GeoPackage, without unpacking the zips yourself:

   ```bash
   uv run allemanskartan nvdb extract "/path/to/lastkajen-zips" --out "/path/to/nvdb/nvdb-names.gpkg"
   ```

   All 21 counties give 898 000 name lines and the road network in a 2.3 GB file (4 min). A sidecar
   `nvdb-names.json` records the source files, checksums and each delivery's
   *Betraktelsedatum* (from `Leveransinformation_*.txt`; FileGDB zips have none), and the
   build report repeats the dates under `nvdb`.

6. Optional: **Topografi 100** (same steps) for the 2 km overview level, and
   **Karta 1:50 000 Nedladdning, raster** (GeoTIFF) for visual comparison.
7. Optional, for **terrain shading**: order **Markhöjdmodell Nedladdning, grid 50+** for
   the counties you build (or all of Sweden: 76 zips, 1.6 GB). Keep the zips (`71_5.zip`, …)
   as delivered in one folder; the `metadata/` folder is not used.

Keep the delivery anywhere; paths may contain spaces and colons
(e.g. `LM2026:173692 - Topografi 50 Nedladdning, vektor`).

When new deliveries come, follow the [data refresh runbook](docs/data-refresh.md). It also covers
the web tiles, which need Topografi 100, 250 and 1M.

## Build a map

```bash
# S0: unpack the delivery once into the cache (~/.cache/allemanskartan/gpkg); re-runs are no-ops
uv run allemanskartan unpack "/path/to/LM2026:173692 - Topografi 50 Nedladdning, vektor"

# S1–S3: build the maps for a region. The release map (≈ 35 min, about 2.5 GB, 16 GB RAM):
uv run allemanskartan build --region sweden --topo250-dir "/path/to/topografi250/gpkg" \
  --topo1m-dir "/path/to/topografi1m/gpkg" --nvdb-dir "/path/to/nvdb" --dem-dir "/path/to/grid50+" --out dist/
# smaller regions
uv run allemanskartan build --bbox 500000,7250000,550000,7310000 --out dist/   # SWEREF 99 TM
uv run allemanskartan build --bbox-wgs84 14.5,65.4,16.0,65.9 --out dist/

# S4: decode the built maps and check them
uv run allemanskartan verify dist/allemanskartan.img dist/allemanskartan-skoter.img
```

For the base map, pass either or both directories of unpacked nationwide
GeoPackages in SWEREF 99 TM to use Lantmäteriet's generalized polygons at the
overview levels. Each directory must contain its delivery's `mark_sverige.gpkg`.

```bash
uv run allemanskartan build --area hemavan --dev --products topo50 \
  --topo100-dir "/path/to/topografi100/gpkg" --topo250-dir "/path/to/topografi250/gpkg"
```

Add `--nvdb-dir "/path/to/nvdb"` (the folder with `nvdb-names.gpkg`, or with unpacked county
GeoPackages) to name streets and small roads from NVDB. Topografi 50
roads are matched to NVDB name lines by distance (15 m), direction (±30°) and overlap, and
split where the name changes ([how](docs/street-names.md)). Street names are drawn only at
the most detailed zoom (about 80 m and closer); roads with a road number keep the number on
every level. The base map's copyright then reads "© Lantmäteriet, Trafikverket (NVDB)" (the
device adds the "©").
Matching adds about 20 s per county; the result is cached per region and NVDB file.

```bash
uv run allemanskartan build --area taby --dev --nvdb-dir "/path/to/nvdb" --out dist/dev
```

Add `--dem-dir "/path/to/grid50+"` to put a terrain model in the base map for **hill
shading** (#90). The 50 m grid is turned into 1° elevation tiles (cached per region and
delivery) and added with mkgmap's `--dem`. The map grows by about a third. On the Montana
700, turn on *Map › Map Sets › Shaded Relief*; shading shows in day colours and down to the
120 m scale ([device test](docs/device-testing.md#2026-11-24--terrain-shading-90)).

```bash
uv run allemanskartan build --municipality Storuman --dev --dem-dir "/path/to/grid50+" --out dist/dev
```

Topografi 100 replaces land cover, water surfaces and wetlands at resolution 20.
Topografi 250 replaces them at resolution 18. Each option works independently.
If omitted, the corresponding level uses Topografi 50. With both
`--topo250-dir` and `--topo1m-dir`, the widest Garmin overview uses generalized
forests, water and major roads from 1M and ranks existing towns using 250.
Without 1M the previous overview remains available. See the [overview source plan](docs/overview-sources.md).

### Rebuild after editing a style

See [delivery checks](docs/delivery.md) for a local inventory and baseline comparison.

Run the same `build` command after editing the style. Data conversion, geographic
extracts and Garmin tile splitting are reused for matching inputs. Only products
with a changed generated style are recompiled. The first build fingerprints its
input files. Later builds reuse digests while the file metadata matches, and
`build-report.json` marks reused stages with `cached: true`.

`allemanskartan cache info` reports the number and size of cached stage outputs.
`allemanskartan cache prune --older-than DAYS` lists the outputs no build has used for that many
days, and `--max-size GB` the least recently used ones beyond that size. Add `--delete` to remove
them. Outputs used in the last 24 hours stay, and pruning refuses while a build is running.
`allemanskartan cache clean` removes the whole stage cache. Neither touches the unpacked source
GeoPackages, downloaded tools or maps already written to the output directory.

### Build by county or municipality

Download the ArcView-shape ZIP from [SCB's digital boundaries](https://www.scb.se/hitta-statistik/regional-statistik-och-kartor/regionala-indelningar/digitala-granser/)
and pass the ZIP as downloaded. The default is `admin-index.zip` in the build
cache. Both `build` and `convert` accept names or SCB codes.

```bash
uv run allemanskartan build --county "Jämtlands län" --admin-index /path/to/scb.zip
uv run allemanskartan build --municipality Storuman --admin-index /path/to/scb.zip --dev
```

The build matches names to closed polygons made from Topografi 50 boundary lines
and reports when it uses a simplified SCB polygon instead. The converter uses
the GeoPackage spatial index for the bounding box, keeps objects that intersect
the boundary polygon and cuts those that cross it at the boundary, so the map
ends cleanly at the county or municipality border. Bounding-box regions and
Sweden are not clipped.

Output in `dist/`:

| File | Contents |
|---|---|
| `allemanskartan.img` | base map (family id 5750), searchable place names |
| `allemanskartan-skoter.img` | transparent snowmobile overlay (family id 5751), only if the region has winter trails |
| `allemanskartan-osm-skoter.img` | optional, independently toggleable OpenStreetMap supplement (family id 5754) |
| `build-report.json` | time and peak memory per step, tile counts, sizes |

### Region files for download

`--layout layout/sweden` splits the base map into the fixed tiles of the offline-map layout
(allemanskartan.se ADR-0003) and writes one file per region to `<out>/offline`, with the
snowmobile overlay and a `manifest.json` (names, rectangles, sizes, SHA-256, delivery dates).
The 12 regions are rectangles of about 200 MB each; no tile crosses a region edge, so the
files never share a tile number and can be loaded side by side. Use it with `--region sweden`:

```bash
uv run allemanskartan build --region sweden --layout layout/sweden --out dist/sweden
```

The layout is computed once from the `densities-out.txt` of an ordinary Sweden split and kept
in the repository, so the regions stay put from one delivery to the next. Compute it again
only if a tile grows too large for mkgmap. `--base` is the last base map built with the layout in
`--out`; its tile sizes keep the new tiles few (the Montana 700 draws about 200) and within
mkgmap's limit. The regions follow the densities and can move if the data has changed much:

```bash
uv run allemanskartan layout ~/.cache/allemanskartan/stages/split/<key>/tiles/densities-out.txt \
  --base dist/sweden/allemanskartan.img --regions 12 --out layout/sweden
```

### Add the optional OpenStreetMap snowmobile supplement

```bash
uv run allemanskartan build --area hemavan --osm /path/to/region.osm.pbf --dev --out dist/dev
# Or use --products skoter-osm to build just the supplement.
```

Use an OpenStreetMap `.osm` or `.osm.pbf` extract with complete way nodes. Providing
`--osm` adds a separate **OSM Skoterkomplement** map alongside the default Lantmäteriet
products. The development filename is `allemanskartan-osm-skoter-dev.img`. Install it like the
other maps and toggle it in Map Manager.

Teal identifies the OpenStreetMap source. A solid line marks `snowmobile=designated`,
a dashed line marks `yes` or `permissive`, and a dotted line marks `ice_road=yes`
with one of those access tags. These are OSM tags, including the ice-road tag.
The supplement keeps stretches that differ from Topografi 50. It uses a 40 m
corridor around the source winter trails and treats overlaps of at least 120 m,
or 80% of a shorter way, as matches. It retains short crossings and drops
fragments under 30 m left by an overlap. All Lantmäteriet trail statuses count
when finding matches, including `Nej`.

The overlay carries **© OpenStreetMap contributors** attribution. The source is
available under the [OpenStreetMap ODbL terms](https://www.openstreetmap.org/copyright).

### Development loop (iterating on the look)

```bash
# ~10 s: Täby (town) + Hemavan–Syter (mountains, snowmobile trails) in one small map
uv run allemanskartan build --area taby --area hemavan --dev --out dist/dev
# copy to a connected device: verified, atomic, removes macOS ._ files
uv run allemanskartan install dist/dev/allemanskartan-dev.img dist/dev/allemanskartan-skoter-dev.img
```

`--dev` maps use their own family ids (5752/5753) and file names (`lm-dev-*.img`), so they can
sit next to the full map on the device; switch one of them off in *Map Manager* while
comparing. `--bbox` can also be repeated to combine several areas.

Use `allemanskartan convert …` to run S1 by itself. Use `allemanskartan style generate`
to regenerate the mkgmap styles, TYP files and the
[translation table](docs/translation-table.md) from `styles/*/mapping.csv`.

### Compare the base map to Karta 1:50 000

Compare a built map with a reference GeoTIFF covering the same area.

```bash
uv run allemanskartan render dist/dev/allemanskartan-dev.img \
  --reference tests/data/tatort_659_67_00.ref50k.tif --out dist/raster-taby
```

The comparison uses a common SWEREF 99 TM grid at 5 metres per pixel. Use `--bbox`
for a smaller window, `--level` to inspect a Garmin overview, and `--style-mapping`
if the map was built from a different `mapping.csv`. With a reference, the command
writes a side-by-side PNG (reference left), a difference PNG and per-class IoU in
`comparison.json`. A bbox alone produces `render.png`.

The preview uses the matching TYP colours, fill patterns and polygon draw order.
It approximates line strokes and leaves text and Garmin's own placement rules to
the device. Read [how to interpret the comparison](docs/raster-comparison.md).

### Measure snowmobile trail coverage

```bash
uv run allemanskartan coverage --img dist/allemanskartan-skoter.img --gpx "/path/to/tracks"
```

Pass a GPX file or a directory of GPX files. The command samples track segments at
intervals of up to 5 m and reports the share of track length within 25 m and 50 m
of any trail in the decoded snowmobile overlay, across all four status values.
Use an overlay that covers the same region as the reference tracks. The command
prints aggregate figures. GitHub Actions checks the synthetic track in `tests/data/tracks/`.

The optional Skoterleder.org regression check uses local GPX files for comparison.
The [optional supplement](#add-the-optional-openstreetmap-snowmobile-supplement)
reads OpenStreetMap directly. For the comparison, build the same region as the
[coverage spike](docs/spikes.md#s5--coverage-against-skoterlederorg-gpx-spikes05-coverage):

```bash
uv run allemanskartan build --bbox 470000,7240000,595000,7320000 --products skoter --out dist/coverage
uv run pytest -q -m local_data --capture=tee-sys
```

The check defaults to `dist/coverage/allemanskartan-skoter.img` and
`/Volumes/scratch/lm-kartdata/snowmobile tracks`. Override these with
`ALLEMANSKARTAN_COVERAGE_IMG` and `ALLEMANSKARTAN_COVERAGE_GPX`. The test skips when the GPX
files are missing and fails if coverage within 50 m falls below 44.9%, one
percentage point below the 45.9% baseline. Keep the reference tracks local.

## Install on the Montana 700

1. Connect the device with USB (it appears as a drive), or put its microSD card in a reader.
2. Copy `allemanskartan.img` and `allemanskartan-skoter.img` to the `Garmin/` folder
   (internal storage or SD card). Remove `lm-topo50.img` and `lm-skoter.img` from earlier
   versions, which hold the same family ids. Files must be < 4 GB (FAT32); the build fails above 3.5 GB.
3. Eject, restart the device, then use *Map Manager* to enable or disable the base
   map and the snowmobile overlay. Disable other maps covering the same area if
   they hide this one. See the [Montana release checklist](docs/device-testing.md#release-checklist).
4. Choose what the map shows per activity profile in *Map Setup* (decision:
   [ADR-0011](docs/adr/0011-configure-on-the-device.md)). There is one build for town and
   mountain use:
   - *Map Manager*: switch the base map and the snowmobile overlay on or off per profile.
   - *Advanced Setup › Zoom Levels › Street Label = Off*: hides the street names. Road numbers
     and place names stay.
   - *Text Size › Land Cover = None*: hides the contour numbers and land-cover labels.
   - *Zoom Levels › Map Points = Off*: hides the POI symbols.

## Licence and attribution

Code, styles and TYP sources: [MIT](LICENSE). Map data: Lantmäteriet, CC0 – attribution is
not required, but maps built with this tool carry "© Lantmäteriet" and we ask you to keep it.
Street names (optional): Trafikverket NVDB, CC0; maps built with them also carry
"Trafikverket (NVDB)". Terrain model (optional): Lantmäteriet Markhöjdmodell grid 50+, CC0.
mkgmap and splitter (GPL-2.0) are downloaded at build time and run as separate programs.

### Sharing built maps

Ready-built maps for the whole of Sweden are published at
[allemanskartan.se/offlinekartor](https://allemanskartan.se/offlinekartor/): the 12 region files
from `--layout layout/sweden` and the snowmobile overlay, with install steps, sizes, SHA-256
checksums and the delivery dates of the data. You do not need to build them yourself to use them.

Maps built with the default products (`allemanskartan.img`, `allemanskartan-skoter.img`) contain only CC0
data, so you may copy, give away or sell them. This is our reading of the licences, not
legal advice.

- **Data.** Topografi 50, 250 and 1M, Markhöjdmodell grid 50+ (Lantmäteriet) and NVDB
  (Trafikverket) are CC0: no permission, attribution or share-alike needed. Keep the source
  notice that the maps carry ("Lantmäteriet, Trafikverket (NVDB)") and state the delivery
  dates (in `build-report.json`) so users know how current the map is.
- **Tools.** The GPL of mkgmap and splitter covers the programs, not the maps they write.
  The MIT licence of this project needs no notice in the map files; include `LICENSE` if you
  pass on the code.
- **OpenStreetMap.** The optional `skoter-osm` overlay and any Skoterleder.org data are
  OpenStreetMap data under the [ODbL](https://www.openstreetmap.org/copyright). A map built
  from it must say "© OpenStreetMap contributors", and the ODbL's share-alike rules apply to
  the underlying data. Leave it out, or follow the ODbL, when you share maps.
- **No endorsement.** Do not suggest that Lantmäteriet, Trafikverket or Garmin made or
  approve the map, and do not use their logos. Naming them as data sources, or saying the
  map works on a Garmin Montana 700, is fine.
- **Garmin.** Garmin's licence for the device software forbids reverse-engineering the
  device software; it does not cover maps you load on the device, and copying a `.img` to
  `Garmin/` changes no device software. Garmin's own map products have their own licences
  and are not part of these maps.
- **No warranty.** The data comes as is. If you sell maps, you answer to your buyers under
  consumer law; say that the map is not meant for safety-critical navigation.

---

## Sammanfattning på svenska

**Allemanskartan** ska göra Sveriges kartor fritt tillgängliga för alla som är ute i naturen,
i format som fungerar där man behöver dem: på vandringsleden, i skidspåret, i kanoten eller på
skoterleden, med eller utan mobiltäckning. Namnet kommer från allemansrätten – precis som
marken ska kartan vara öppen för alla. Verktyget gör om Lantmäteriets öppna **Topografi 50**
till kartor med ett utseende som liknar **Karta 1:50 000**: vektor- och terrängtiles för
webbkartan på [allemanskartan.se](https://allemanskartan.se), och offlinekartor i Garmins
`.img`-format, som i dag är det enda offlineformat som stöds (provat på **Garmin Montana 700**).
Skoterlederna i Lantmäteriets data (vinterleder med uppgift om skoterkörning är tillåten,
påbjuden eller förbjuden) byggs som ett eget genomskinligt lager som kan slås av och på
i enheten. Ortnamn, sjöar och fjäll blir sökbara.

*Ett inofficiellt, fristående projekt utan koppling till Garmin, Lantmäteriet eller
Trafikverket, som varken står bakom eller har godkänt det. Namnen anger bara var datan kommer
ifrån och vilken enhet kartorna provas på. Garmin och Montana är varumärken som tillhör Garmin
Ltd. eller dess dotterbolag.*

Data hämtas gratis från Geotorget (se ovan): Topografi 50 och, för översiktsnivåerna,
Topografi 250 och 1M. Gatunamn kan läggas till från Trafikverkets NVDB (Lastkajen, CC0) med
`--nvdb-dir`, efter `allemanskartan nvdb extract` på länsfilerna. Hela Sverige med gatunamn
byggs på cirka 35 minuter till en karta på 2,5 GB. Med `--dem-dir` och Markhöjdmodell grid 50+
får kartan terrängskuggning, och gator går att söka fram under *Vart? › Adresser*. Kartan har
också nattfärger. Kartan går att navigera i till fots och på cykel. Med `--nvdb-dir` och ett NVDB-extrakt
med vägnätet routas vägarna på Trafikverkets NVDB-nät, även för bil: enkelriktning,
svängförbud, hastighetsgränser och vägklasser, med Topografi 50:s stigar och leder
kopplade till nätet (ADR-0010).
Utan NVDB är kartan **inte** gjord för bilnavigering: Topografi 50 saknar enkelriktning och
svängförbud, och enhetens bilprofil kan ändå beräkna rutter på vägarna, även mot
färdriktningen. Version 0.6.0 med NVDB-routing för bil, gång och cykel är byggd för hela
Sverige och provad och godkänd på en Montana 700. I version 0.7.0 kommer 86 % av NVDB:s svängförbud med i kartan. Version 0.8.0 håller bilrutter borta från
vägar med trafikförbud, räknar utfarter i rondeller och visar vägnummer på vägar utan gatunamn.
Version 0.9.0 delar kartan i 12 regionfiler att ladda ned och kopplar stigar till vägnätet även där
de bara nuddar en väg, så att rutter till fots och på cykel inte tar slut strax intill vägen.
Version 0.11.0 stänger vägar för bil vid låsta bommar och andra vägtekniska hinder, och ger
webbens bilgraf rondeller, ramper och skyltade hastigheter. Varje leverans kan inventeras och
jämföras med en godkänd. Version 0.11.1 ger bilgrafen vägnamn och bygger kartan med en tredjedel
av minnet. Version 0.11.2 ger webbkartan nattfärger och kontrollerar alla filer i
bilgrafen och båda kartstilarna. Version 0.12.0 justerar färgerna för lövskog och berg i Garmin,
redovisar NVDB-korrigeringar och kontrollerar 23 rutter för bil, gång och cykel.
Version 1.0.0 använder 178 kartblad för att visa hela Sverige vid utzoomning.
**Byt alla installerade regionkartor samtidigt.** Äldre regionfiler har samma
filnamn men andra kartbladsnummer. Blandade versioner kan ge luckor eller överlapp.
Bygget kan också skriva vektor- och terrängtiles och ett sökindex med ort- och gatunamn för en webbkarta (`--web`). Gatunamn, höjdkurvornas siffror och
POI-symboler kan slås av och på per aktivitetsprofil i enheten. Repot innehåller ingen kartdata utöver små
testutsnitt. Planen finns i [docs/PLAN.md](docs/PLAN.md), läget och nästa steg i
[AGENTS.md](AGENTS.md), och arbetet följs i GitHub Issues. Koden är MIT-licensierad;
data © Lantmäteriet (CC0). Byggda kartor med enbart Lantmäteriets och Trafikverkets data
(CC0) får kopieras, ges bort och säljas, så länge man inte antyder att Lantmäteriet,
Trafikverket eller Garmin står bakom dem. Kartor med OpenStreetMap-data följer ODbL. Se
[Sharing built maps](#sharing-built-maps).
