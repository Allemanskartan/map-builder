# Device testing – Garmin Montana 700

Pending Montana checks and results from past device tests. The release checklist is tracked
in [issue #20](https://github.com/Allemanskartan/map-builder/issues/20).

## Cartography 221

Montana 700 session for #221, #68 and #80. See the [four centres,
colour evidence and desktop comparison](benchmarks/2026-12-18-cartography.md).

The closed experiment in PR #231 (7ae6891) used a full-detail city point
and a separate label. The control was ad96962. Both used the same NVDB,
DEM and Topografi 250 inputs and these SWEREF 99 TM bounds:

- Täby and Vaxholm: 665000,6583500,696000,6600000
- Tyresta: 680000,6558400,691400,6570000
- Hemavan: 500000,7260000,525000,7310000

Local comparison (2026-12-18): all 528 full-detail settlements have one
`0x0e00` point each. A diagnostic using mkgmap's LBL reader matched each
point to exactly one city record by tile, subdivision and point number.
All 1,463 settlement label occurrences across levels 0–4 retain the control's
name, coordinates and level as `0x2800`. All other point tuples match.

### Device results, 2026-12-18 (Montana 700, firmware 25.70)

AK80 7ae6891 and control ad96962, both labelled 0.11.2. Map selection
screens 73 and 494 show the switch. BMP numbers below refer to local files.

- Täby 111/118 vs 533. Settlement names turn dark blue at 250 m.
  Grindtorp has the same 61 × 15 px glyph bounds in both versions.
  Comparing the red channel below 128 in crops starting at (200,415)
  and (208,427) from the top left gives 367 identical foreground pixels
  and zero mismatches. No thinning here. The blue also resembles water text.
- Tyresta 142/151 vs 551. The new rock pattern reduces the dominance of
  solid grey. Contours and Sörmlandsleden remain readable, though reserve
  hatching overlaps the texture. Night 247/260/274/279 retains the trail
  label and contours. Relief state cannot be inferred from these captures.
- Sågbäcken 167/175. The dashed trail is traceable across contours at 250 m,
  less distinct at 1.2 km. Vaxholm 189/195 separates the dashed ferry from
  solid roads at 250 m. Other dashed routes crowd the overview.
- 401 shows one “Maisorliden, SWE” result 110 m north. The search mode
  and source are not visible. No Ensta result screen. At 80 m Maisorliden
  (408) and Ensta (452) have black labels without an obvious extra city
  dot. The captures cannot identify which point supplies the black text.

The tester confirmed finding both names through Cities and Spell Search
without reselecting the search map. The search source may persist across
Map Manager changes, so these hits cannot establish AK80 indexing on device.
The palette and general review were accepted (#68 and #221 closed).

The colour change prompted the controlled test below.
Do not infer both search paths from one results screen.

### Synthetic settlement follow-up (#80, 2026-12-18)

Run `python spikes/10-label-sizes/settlements.py` from the project root.
Install only `ak80-test.img` and `AK80TEST.gpx` from its out-settlements
directory on SD. Enable AK80 Typetest alone. Use north up and day mode.
Capture AK80 TEST 80m at 80 m and AK80 TEST 250m at 250 m and 400 m.
Each grey tick marks one row. Missing text is evidence. A is the regular
city, B the label alone, C the 0x0e00 city alone, D the #231 combination,
E both at every tested level and F the alternative 0x0f00 city alone.
Compare the common Grindtorp substring. The suffix identifies the site.

Select AK80 Typetest explicitly in Spell Search. Search near the 80 m
waypoint for D Grindtorp 80 and check Cities there too. The unique name
distinguishes this source from the Sweden map. Expect one D result in each.

Montana 700 firmware 25.70, build 0d14ffd. Local captures in
`dist/80/screens`. Screen 28 shows AK80 Typetest enabled.

| Row | 80 m (74/75) | 250 m (97) | 400 m (130) |
| --- | --- | --- | --- |
| A, C, E, F | Black | Black | Black |
| B | Dark blue | Dark blue | Dark blue |
| D | Black | Dark blue | Dark blue |

All six labels appear once at each scale. With transparent TYP icons the
isolated 0x0e00 and 0x0f00 points show black text without a visible city dot.
This differs from the earlier unstyled city kit. D changes colour when its
city point drops out. E stays black. Compare the word Grindtorp alone in
74, 97 and 130 after thresholding red < 128 and trimming empty margins.
All 18 masks match exactly (62 × 16 px, 374 foreground pixels each).

184 lists the test map as a search option. 226 shows D Grindtorp 80 and
D Grindtorp 250 once each with SWE. 237 opens the 80 site. Only the test
map contains these names, confirming searchability. The captures do not
separately establish both Cities browsing and Spell Search for this map.

Decision (#80): retain the existing single city point. PR #231 was closed without merging. The split adds records
and a scale-dependent colour change without reducing label weight.

## Release checklist

Use the same verified `allemanskartan.img` and `allemanskartan-skoter.img` for both
[#12](https://github.com/Allemanskartan/map-builder/issues/12) and
[#24](https://github.com/Allemanskartan/map-builder/issues/24).

- [ ] In **Map Manager**, enable the build being tested, e.g. **Allemanskartan 0.9.1**, and
  disable other detailed maps for the same area (an older build still on the device shows its
  own version, #184). Start with the snowmobile overlay off. Restart the device, record the
  time until the map is usable, and check that both Allemanskartan products are listed with
  the version being tested.
- [ ] In **Täby / Ensta** (59.45393, 18.06203) and **Hemavan / Syterstugan**
  (65.89296, 15.39556), pan and zoom at **250 m**, **2 km**, and **8 km** or the
  closest scale shown. Record approximate redraw times. Check that roads and
  contours are legible close in, that major roads, lakes and relevant names
  remain identifiable in the overview, and that labels with diacritics render.
- [ ] Near Täby, open **Where To? → Cities** and choose **Select Map → Allemanskartan**
  from the search menu. Find **Vallentuna** in the list or with **Spell Search**.
  The search-map setting is independent of **Map Manager**. Record which method
  worked and roughly how long it took.
- [ ] For a build with `--nvdb-dir`: at **120 m** or closer, check that streets carry NVDB
  names in **Täby / Ensta** and in the centre of a town in the county read from the FileGDB:
  **Karlstad** (59.3793, 13.5036) for the 2026-12-18 download, **Falun** (60.6065, 15.6355) for
  2026-11-17 ([county selection](data-refresh.md#3-extract-nvdb)). Check that names follow the
  street where it changes name. At **250 m**, only the larger named roads should be labelled
  ([earlier result](#2026-11-21--street-names-from-nvdb-issue-60)). In **Map Manager →
  Allemanskartan → map info**, check that the copyright lists **Trafikverket (NVDB)** next to
  Lantmäteriet.
- [ ] In daylight at normal brightness, enable the snowmobile overlay in
  **Map Manager**. At the [Syter example locations](#2026-11-19--snowmobile-overlay-issue-24),
  check the four line styles and the red 1836 marker at **180–250 m**. Toggle the
  overlay near Syterstugan and check that the base winter trail is still visible.

Record the build commit and firmware, the enabled maps, startup and redraw
times, search result, and the result of each overlay check. For any rendering
issue, take a screenshot from the pause menu with the scale bar visible and
note the location and display conditions. BMPs are stored under `Garmin/scrn/`.

Copy this record for each candidate.

| Check | Result |
|---|---|
| Build commit and device firmware | |
| Enabled maps and startup time | |
| Täby redraw and legibility at 250 m, 2 km, 8 km | |
| Hemavan/Syter redraw and legibility at 250 m, 2 km, 8 km | |
| Vallentuna search using Allemanskartan | |
| NVDB street names in Täby and the FileGDB county; Trafikverket in map info | |
| Overlay toggle and 1836 marker | |
| Four statuses, brightness and lighting | |
| Screenshot files and follow-up issues | |

## 2026-12-23 – Montana 700 v1.0.0-rc.1 acceptance

Both SD card tests passed on `a609de9`. The operator approved the results.
Screenshot numbers refer to local BMPs. Firmware and exact timings were not recorded.
Both routes in A and the route in B were calculated previews, without a road trip.

### A – National map and snowmobile overlay

[National test report](https://github.com/Allemanskartan/map-builder/issues/224#issuecomment-8004783776).
Both files matched the delivery hashes. Map Manager showed 1.0.0rc1 (44–53).
Ensta and Karlstad showed street names at 120 m (94, 143). Enköping at
25, 50, 120 and 200 km (175–232) showed no obvious missing Swedish sheets.
Shaded relief was on for early views and off for the overlay checks near
Syterstugan (332–374). All four styles and the red square were visible.
Vallentuna was found (420, 423). Both E4 routes from Täby calculated
(439–456), 68.18 km to Uppsala and 169.95 km to Gävle.

### B – Regional search and routing

[Regional test report](https://github.com/Allemanskartan/map-builder/issues/224#issuecomment-8005320013).
The two files matched the SHA-256 values in `offline/manifest.json`.
The national map and overlay were removed. This tested switching coverage.
Upgrading an older regional installation still requires the
[full replacement procedure](data-refresh.md#regional-upgrade).

| Check | Evidence | Result |
|---|---|---|
| Map selection | 47 | Map Manager showed regions 03 and 06 separately, both enabled. |
| City detail | 74, 150 | Örebro and Arboga rendered at 250 m. |
| E18/E20 near 59.37867° N, 15.644531° E | 93, 113, 121, 136 | No visible road or terrain gap at 250 m, 500 m or 2 km. |
| Cities | 197, 215, 228 | Select Map offered one Allemanskartan 1.0.0rc1 entry. Both cities were found. |
| Driving | 242, 244 | Örebro to Arboga via E18/E20, 43.25 km, estimated 31 min 7 s. The southeast corner outside coverage is in region 05. |

To repeat, use just two route points, Örebro (59.275007, 15.208911) and
Arboga (59.393741, 15.839823). Inspect the crossing separately so no
intermediate point forces the route.

## 2026-12-19 – Sweden v0.12.0 release check

Montana 700, firmware 25.70, build 86b5315 on SD. Startup about 25 seconds,
normal for the tester. Local reference set: 42 BMPs under `dist/v012/montana/`.
Numbers below are filenames without the extension, in scale order. AK80 flags
are old waypoints and can obscure labels independently of map selection.

| Scene | Scale and frame |
|---|---|
| Base map active | 70 |
| Ensta | 80, 120, 180, 250, 400, 600, 800 m → 85, 93, 100, 105, 110, 115, 118. 1, 1.5, 2, 3, 5, 8 km → 122, 128, 135, 142, 148, 153 |
| Syterstugan | 80, 120, 180, 250, 400, 800 m → 177, 183, 186, 189, 195, 206. 1.2, 2, 4, 8 km → 212, 216, 224, 228 |
| Falun | 80, 120, 180, 250, 400, 800 m → 244, 248, 255, 258, 261, 268. 1.2, 2, 4, 8 km → 275, 277, 285, 289 |
| Eastern Sweden | 25 km → 374 |
| Search and attribution | 445 shows one Vallentuna, SWE. 465 credits Lantmäteriet and Trafikverket (NVDB). |
| Both 0.12.0 maps active | 486 |
| Overlay | 511 at 250 m, then 532, 550 and 566 at 200 m |

Street names are clear at 120 m in both towns. Syter shows dense contours
and reserve hatching around 1.2 km, then fewer landmarks at 4–8 km. E12
remains visible. Compare 189 and 511 for the trail with and without the overlay.
The dashed grey restriction north of the hut, solid red route and red square,
solid orange route and dashed light orange branch southwest of F are visible.
The final branch has less contrast against the wetland pattern. Lighting,
search method and exact redraw times cannot be verified from stills.

No release-blocking regression observed. The tester reports longstanding slow
loading and panning from about 25 km. Frame 374 shows many green town dots
and no visible Stockholm or Uppsala name. Track timing and legibility separately
in [#234](https://github.com/Allemanskartan/map-builder/issues/234).

## Pending Montana checks

Enable one test map at a time. For each comparison, keep the same map centre and
orientation and include the scale bar in the screenshots. Use the pause menu to
capture the screens and keep the BMPs from `Garmin/scrn/` locally. Record the map
build, device firmware, scale and result here when a check is complete.

- [ ] **Retest overview label priority after the next label build**
  ([issue #16](https://github.com/Allemanskartan/map-builder/issues/16)). Recheck
  Stor-Laisan at **8 km** and Vallentunasjön at **2 km** and **8 km**.
  Compare Swedish and Sámi name selection around Tärnaby. Use the centres in
  the [recorded comparison](#2026-11-20--combined-overview-polygons-and-labels).
  Time redraw separately if evaluating a performance change.
- [ ] **Topografi 50 fallback around Tärnaby** ([PR #42](https://github.com/Allemanskartan/map-builder/pull/42)).
  At northern Stormyrtjärnen (**65.69294, 15.22104**) and **2 km**, compare the
  locally archived **Tarnaby myr fore** and **Tarnaby myr efter** after reloading
  them onto the device. Check that the larger
  firm wetlands are still easy to recognize. This covers builds without
  Topografi 100.
- [x] **Lake search** ([issue #16](https://github.com/Allemanskartan/map-builder/issues/16)).
  Use **LM Test geo-POI**. In the category results, open the menu and choose
  **Select Map → LM Test geo-POI** before choosing **Spell Search**. Check this
  selection again after switching the displayed map in **Map Manager**. On the
  Montana, both the **Water Features** list and **Spell Search** returned one
  Vallentunasjön and two distinct Stormyrtjärnen locations.
- [x] **Mountain and town search** ([issue #16](https://github.com/Allemanskartan/map-builder/issues/16)).
  Select **LM Test geo-POI** as the search map. From Täby, use **Search Near**
  with a waypoint at **65.89220, 15.27149** before looking for Norra Sytertoppen
  under **Land Features**. Vallentuna appears under **Cities** near Täby.
- [ ] **Snowmobile overlay contrast in direct sunlight** ([issue #24](https://github.com/Allemanskartan/map-builder/issues/24)).
  Check the physical display at normal riding brightness, especially the grey
  dashed routes against snow or open terrain.

## 2026-12-16 – v0.11.0 release check (#199, #201)

Montana 700, firmware 25.70. Sweden build of `e02089f` (2.53 GB) and the snowmobile overlay on the
32 GB SD card, replacing v0.9.0. Map Manager lists *Allemanskartan 0.11.0* and *Allemanskartan
Skoter 0.11.0*. Waypoints and routes in `allemanskartan-v011-tests.gpx`, planned with the car
profile in the *Route Planner*. Screenshots in `dist/montana-2026-12-16-v0110/`.

| Check | Result |
|---|---|
| C11 car Hagbyvägen north → south, past the locked gate (#201) | ✅ 327 m, 1:09, round the gate on the road to the east, not through it (about 240 m) |
| C12 car Hagbyvägen south → north | ✅ 327 m, 0:51, the same way round |
| C13 car Sandavägen east → west (#199) | ✅ 1.04 km, 1:35, along Sandavägen, not the 3.3 km detour |
| C14 car Sandavägen west → east | ✅ 1.04 km, 1:35, along Sandavägen |

Notes:

- The lengths match the web car graph built from the same extract: 316 m round the gate and
  1.11 km along Sandavägen between slightly different end points.
- The device's trip times are its own estimates and do not use the car graph's class factors.

## 2026-12-12 – map version in Map Manager (#184)

Montana 700, firmware 25.70 (as in the release check below). Täby + Hemavan dev map built from `842c4e2` (PR #186), on the SD
card next to the v0.9.0 Sweden map:
`build --area taby --area hemavan --dev`, `install --device "/Volumes/GARMIN 1"`.

| Check | Result |
|---|---|
| Base map title in **Map Manager** | ✅ *Allemanskartan (dev) 0.9.0* |
| Snowmobile overlay title in **Map Manager** | ✅ *Allemanskartan Skoter (dev) 0.9.0* |

Result: **builds can be told apart on the device by version.** Family name, series name and
description all carry the version, so this test does not show which of the three the
Montana reads. Not checked yet: region files with versioned names (search should still list
one *Allemanskartan*, now with the version) and the version in map info. The v0.9.0 Sweden map
was built before #186 and is still listed as plain *Allemanskartan*.

## 2026-12-12 – v0.9.0 release check (#179)

Montana 700, firmware 25.70. Sweden build of `c68055a` (2.52 GB) and the snowmobile overlay on a
32 GB SD card (FAT32), so that large maps no longer wear the internal flash. The v0.8.0 maps were
removed from internal storage first: both builds are called *Allemanskartan* in **Map Manager**
and cannot be told apart (#184). Waypoints and routes in `allemanskartan-v09-tests.gpx`, read from
`Garmin/GPX/` on the SD card.

| Check | Result |
|---|---|
| A1 hike to a tractor track in Upplands Väsby, outside the network in v0.8 | ✅ 993 m along the track |
| A2 hike to a footpath in Upplands Väsby, outside the network in v0.8 | ✅ 693 m along the path |
| B1 car Hemavan → E12 over Syterbäcken | ✅ 4.2 km across the bridge |
| B2 car Täby C → Stockholm C | ✅ 17.7 km, 17 min |
| B3 car Stockholm C → Uppsala C | ✅ E4, 70.1 km, 49 min |
| B4 car Falun → Borlänge | ✅ 20.7 km, 16 min |
| B5 car Västerås C → Örebro C | ✅ 96.2 km, 60 min |
| C1 bike Uppsala C → Ultuna | ✅ 5.6 km along Fyrisån |
| D1 hike Hemavan → Syterstugan | ✅ 23.9 km on the trail |
| Redraw and legibility in Täby and Hemavan at 250 m, 2 km, 8 km | ✅ |
| Release checklist (search, NVDB names, map info, overlay) | ✅ |

Notes:

- A1 and A2 are two of 204 path networks in the Stockholm county test box that were cut off
  from the routable network in v0.8 and are joined by #180.
- At 8 km around Hemavan the Sámi names Bïerke and Dearna are shown; this belongs to the
  pending name-selection check for #16.
- The device asked to install new software at every start: Garmin Express had left a
  `GUPDATE.GCD` (firmware 25.80) in `Garmin/`, and *Yes* did nothing. The file was moved off the
  device so that the check ran on 25.70.

## 2026-12-05 – region files side by side (Allemanskartan/allemanskartan.se#12)

Montana 700. Three region files from one Sweden build with `--layout layout/sweden`
(`dist/sweden-regions/offline`): 03 *Vänern, Värmland och Närke*, 05 *Östergötland, Kalmar och
Gotland* and 06 *Stockholm, Uppsala och Mälardalen*, with the snowmobile overlay. The v0.8.0
Sweden map stayed on the device, renamed to `allemanskartan.img.av` so that the device does not
load it (it has the same tile numbers). Routes from `regiontest.gpx` in the *Route Planner*.

| Check | Result |
|---|---|
| R1 car Täby C → Södertälje C (06 → 05) | ✅ |
| R2 car Västerås C → Örebro C (06 → 03) | ✅ |
| R3 car Örebro C → Norrköping C (03 → 05) | ✅ The route looked like a detour, probably the fastest time on faster roads; not looked into |
| R4 car Södertälje C → Täby C (05 → 06) | ✅ |
| G1 walk Huddinge C → Stuvsta station (05 → 06) | ✅ |
| G2 walk through Gömmaren, south → north (05 → 06) | ✅ |
| K1 car Täby C → Stockholm C, inside 06 | ✅ |
| Gaps where the regions meet | None seen |
| Search | One map, *Allemanskartan*, to choose in the search; Södertälje found under *Cities* |

Result: **routes cross from one region file to the next.** The regions are subsets of the
tiles of one build, with the same family ID and their own tile numbers, so the device joins
them into one map. The download page can say that regions can be combined.

## 2026-11-29 – v0.6 Sweden map with NVDB road routing (#120)

Sweden build of `f6ed2bc` (#123), 2.49 GB ([benchmark](benchmarks/README.md)), on the
Montana 700 with LM Topo50 and LM Skoter v0.4 enabled, TopoActive and the base map off. Test
routes in `lm-v06-sweden.gpx`. Screenshots (local): `dist/montana-release/v0.6-120-r1`
(first build) and `v0.6-120-r2` (rebuild).

| Test | Profile | Result |
|---|---|---|
| S1 Täby → Stockholm C, across municipality borders | Driving | ✅ (rebuild) E18 – E20 – Klarastrandsleden, 17.7 km, 16 min. First build: a loop round Värtahamnen, 20.1 km |
| S2 Stockholm → Uppsala | Driving | ✅ (rebuild) E4 all the way, 69.8 km, 46 min. First build: via E18 and Enköping, 111.7 km, 1:17 |
| S3 Umeå → Storuman | Driving | ✅ E12, 228.9 km, 2:21 |
| S4 Åre torg → Åreskutan | Hike | ✅ streets onto the trails to Toppstugan in one route, 7.1 km |
| S5 Uppsala C → Ultuna | Cycling | ✅ cycle paths along Ulleråkersvägen and Fyrisån, 5.7 km, no motorway |
| Map info | – | ✅ "©Lantmäteriet, Trafikverket (NVDB)" |
| Copy to the device | – | 18.5 min (`install`, verified) |

Notes:

- **The first build had two network breaks**, both fixed in #123: NVDB rows with a planned end
  date were left out (E4 at Häggvik), and zero-length ways that mkgmap drops broke the Norra
  länken exit at Värtan.
- S3 is faster than real driving (about 2:45); the speed classes come from the speed limits.
- S4 first ran with the wrong map enabled and gave a straight line; with LM Topo50 it routed.

### Round 2 – release checklist and route choice

Same map and device; routes in `lm-v06-sweden-r2.gpx`. Screenshots (local):
`dist/montana-release/v0.6-120-r3`.

| Check | Result |
|---|---|
| Start-up and redraw at 250 m, 2 km, 8 km (Täby, Nedre Björknäs, Tärnaby) | ✅ satisfactory; names, road numbers and contours legible |
| Vallentuna in *Cities* with LM Topo50 | ✅ found |
| Address search outside Täby | ✅ streets in Täby, Falun and elsewhere resolve and can be navigated to |
| NVDB street names in Falun at 120 m (Dalarna from the FileGDB) | ✅ (Engelbrektsgatan, Holmgatan, Trotzgatan …) |
| Snowmobile overlay at Tärnaby | ✅ trails and markers drawn over the base map |
| G1 Kornhamnstorg → Slottsbacken, `gångfart` streets | ✅ through the lanes of Gamla stan, 709 m, 2 min |
| G2 Täby C → Tränsgatan, `gångfart` streets | ✅ round them on Reprovägen and Södervägen |
| U1 Täby C → Ensta | ✅ 1.6 km, direct |
| Long route Täby → Nedre Björknäs (Storuman) | ✅ E4 to the north and E12 inland; a turn off E4 near Timrå could be slightly shorter |

Notes:

- **`gångfart`** gives no speed class, so the way keeps the default of its road class. Route
  choice stays sensible: the lanes of Gamla stan are used for a short hop at a plausible
  time, the Täby Park streets are avoided when larger streets go round.
- NVDB has no `varierande` speed value in the 2026-11-17 extract.
- The long route keeps to E4 (road class 4, speed class 6 for 100 km/h) rather than a
  shorter cut on lower-class roads; Garmin routes long distances on the highest classes.

## 2026-11-28 – NVDB road routing in the Topografi 50 map (#113, #114, #115)

The dev map is built from branch `feat/113-join-paths` with the nationwide NVDB extract:

- Round 1: Täby + Storuman, 32.9 MB.
- Round 2: Täby + Danderyd + Storuman, 33.3 MB.
- Round 3 (2026-11-29): the same map as round 2.
- Round 4 (2026-11-29): the same map outdoors in Täby, then a rebuild with the TYP names
  from #121.

The Driving and Hike profiles had only `lm-dev-topo50` enabled. The test routes were in
`lm-v06-tests.gpx`. Screenshots (local): `dist/montana-release/v0.6-115-r1` to `v0.6-115-r4`.

| Test | Profile | Result |
|---|---|---|
| C1/C2 two-way road between roundabouts | Driving | ✅ direct, the right lap round the roundabouts (694/698 m) |
| C3 against a one-way street | Driving | ✅ detour via Södervägen–Värtavägen (407 m) |
| C4 Täby C → Arninge | Driving | ✅ E18 with the right on-ramp and the Arninge exit (6.6 km) |
| C5 Arninge → Täby C | Driving | ✅ the other carriageway (5.7 km) |
| C6 Storuman → Hemavan | Driving | ✅ E12, 146 km, 1:27 (real ≈ 1:30) |
| C7 Tärnaby → Joesjö | Driving | ✅ road 1116 to its end (22.6 km) |
| T1–T3 turn bans (Danderyd) | Driving | ✅ (round 2) every banned turn avoided with a detour: 286 m, 1.38 km, 694 m |
| W1 Täby C → forest paths | Hike | ✅ streets onto the paths in one route (2.8 km) |
| C4 on foot | Hike | ✅ streets, cycle paths and trails, not E18 (5.5 km) |
| H1 Fredriks väg, Hemavan → hiking trail | Hike | ✅ street onto the trail north of the village (4.3 km) |
| Map picture | – | ✅ Topografi 50 as before |
| Address search | – | ✅ *Where to? › Addresses* finds streets and navigates to them |
| H2 Hemavan → Syterstugan | Hike | ✅ (round 3) on the summer trails, not the winter trail (23.6 km) |
| B1 Täby C → Näsby park | Cycling / Hike | ✅ (round 4) 3.15 km by bike and 2.93 km on foot, via Grindtorp |
| Driving to a waypoint, outdoors | Driving | ✅ (round 4) legal route, quick off-route recalculations |
| Unnamed roads in the navigation bar | Driving | ✅ (round 4, after #121) "Driving on Väg" on E18, simulated GPS |

Notes:

- **Round 1 could not test T1–T3.** The turn bans are in Danderyd, outside the Täby map, so
  start and goal lay outside the map and the routes became straight lines. Round 2 added
  Danderyd to the map.
- **NVDB ways show faintly close in.** At resolution 24 (15 m scale) they appear as sparse
  dots, one faint pixel in 32. Topografi 50 cycle paths along roads are drawn as before,
  dashed, even where NVDB now routes instead. Both look acceptable.
- **No routing across municipality borders in a multi-municipality dev map.** Every
  municipality is its own region, so its network is not joined to the next one. A Sweden
  build has no such border. On the device a route across the border either hangs at
  "Calculating 80 %" (round 3, the first B1 from Täby C to Enebyberg in Danderyd) or ends in
  *Route calculation error* (round 4, probably a start in Danderyd).
- **Unnamed NVDB ways were named after the TYP string.** Before #121 the navigation bar
  read "Driving on NVDB väg (routing)" on E18. The TYP strings are now "Väg" and
  "Gång- och cykelväg".
- **The device suggests U-turns after a missed turn even with *Avoid › U-Turns*.** The map
  has no U-turn data; the device treats the setting as a cost, not a ban. Recheck in the
  release test (#120).

## 2026-11-28 – car routing spike and access restrictions (#99, #104, #109)

Täby + Storuman dev maps, test routes C1–C7 and A1 as GPX routes (`spikes/14-car-routing/routes.py`
on branch `spike/99-car-routing`). Only `lm-dev-topo50` and the time-zone map enabled in the
*Driving* and *Hike* profiles (`ImgSelectName` lists TopoActive, the basemap and the release
maps as switched off). Screenshots in `dist/montana-release/v0.5-car-spike/`.

- **NVDB direction and speed matched onto Topografi 50** (builds B–B3): one-way streets and
  ramps right after three geometric rules, but C4 Täby C → Arninge still made impossible
  turns at grade-separated crossings and avoided E18. Outcome: no-go, ADR-0009.
- **Duplicate lines** broke E12 at a tile boundary near Tärnaby (straight line to Hemavan);
  written once since #106, C6 follows E12 all the way.
- **Grade-separated crossings** (#104): with the lower road on its own node C4 no longer turns
  from Flygsvängen onto E18 or onto the bridge road at 264; walking routes make no bridge turns.
- **Access restrictions are honoured – while a legal route exists.** Map with only the
  motorways closed to everyone: route A1 between two points on E18 avoids E18 by car
  (11.3 km round Rönningesjön via 264) and on foot (7.4 km on streets and paths). Map with
  *every* road closed to cars (#109): the *Driving* profile still routes on the roads, along
  E18 and against the traffic, with no warning – the device falls back to closed roads when
  nothing is open. Closing the map to cars therefore does not stop car routing on it; it can
  only make the device prefer another map that is open to cars (to check in #105).


Täby + Storuman dev map from branch `spike/28-routing` (`dist/route2`, shared nodes, junctions
at level crossings, `--route`), only LM Dev Topo50 on. Captures in
`dist/montana-release/v0.5-routing-spike/` (local).

- Hiking Hemavan → Syterstugan, made in the *Route Planner* (`77`, `86`, `89`, `92`): the
  route follows the hiking trail up the Syjhterenjohke valley, past Norra Storfjället and
  down to Syterstugan, and does not take the winter trail. Setting a start position by hand
  (demo mode) is hard to find on the device; the Route Planner is the practical way to test
  a route from elsewhere.

- Cycling in Täby: routes are computed on streets and cycle paths; switching between the
  walking and cycling profiles changes the route.
- Paths and trails look as before in day and night colours.
- Street names show along whole streets at 80 m, so the decoder's single labelled piece per
  merged street is a decoder quirk, not a lost name.
- *Where to? › Addresses* finds streets as before.
- Not checked yet: off-route recalculation (needs a live test outdoors).

## 2026-11-26 – v0.4.0 Sweden release check (#93)

Files from `dist/sweden-v0.4` (`620ac82`, see [benchmarks](benchmarks/README.md)), installed
with `lm-garmin install` (verified, about 17 min); the v0.3.0 files were kept locally in
`dist/device-backup-v0.3`. Checked on the Montana 700 after the install: terrain shading,
night colours and street search on the Sweden map. **Accepted.**

## 2026-11-24 – night colours (#92)

Täby + Storuman dev maps (`--topo250-dir --nvdb-dir --dem-dir`), Hike profile, *Color Mode*
Night and Day at 2 km, 650 m and 120 m. Screenshots in `dist/montana-release/v0.4-night-colours`
(first palette) and `v0.4-night-colours-2` (tuned), local.

- Before #92 the TYP had one colour per entry, so day and night mode looked the same.
- With night colours derived from the day colours (`stylegen.night`: fills darkened, inks
  brightened) the device switches palettes by itself: dark green and olive land, dark blue
  water, light roads, contours and trails; labels are drawn white by the device. Street
  names, contour labels, place names and the snowmobile overlay stay readable. Accepted.
- Day mode is unchanged, terrain shading included; at night there is no shading (#90).
- First palette: open land and built-up areas turned olive and brown (the day hue kept at
  low lightness), and pattern marks (hatch, dots) were near-white and prominent in the
  mountains. Tuned: fill chroma is halved and capped (blue keeps its chroma, capped higher,
  so water stays blue), and pattern marks are only a little lighter than their fill. The
  tuned map is calm and muted at night and was accepted.

## 2026-11-24 – terrain shading (#90)

Storuman dev maps, Hike profile, day colours, around Sjulåejvie / Praahkoe and Nedre Björknäs.
Screenshots in `dist/montana-release/v0.3-shaded-relief` and `v0.3-dem-test1…4` (local).

- **Shaded relief is a Map Set**, not a setting: *Map › Map Sets* lists Shaded Relief,
  Popularity, TopoActive and CityNavigator. The profile stores the Shaded Relief toggle as
  `ShadedReliefEnabled` (0 off, 2 on). Third-party maps, ours included, are in the
  CityNavigator set. Popularity showed no visible effect.
- Shading needs DEM data in a loaded map; TopoActive Europe East has none, the Worldwide DEM
  Basemap has a coarse one. Shading shows in **day colours only**.
- A map with mkgmap `--dem` but no `--dem-dists` (one DEM distance) was **not shaded**. With
  one distance per level (3312 · 2^level) the device shades our map with the basemap off.
- DEM from Topografi 50 contours and from Lantmäteriet's Markhöjdmodell grid 50+ both look
  right; grid 50+ has no terraces between contours and is used.
- Shading shows down to the **120 m** scale and is gone at **110 m**. A finer first DEM
  distance (1656) did not move this limit, made the map 54 % bigger and showed faint
  striping; the limit is the device's.

## 2026-11-23 – v0.3.0 Sweden release check (#71)

Montana 700, 25.70, profile Hike (Detail Normal, text sizes Small, zoom levels Auto), only
LM Topo50 and LM Skoterleder on. Files from `dist/sweden-v0.3.0` (`d09ea72`, see
[benchmarks](benchmarks/README.md)). Captures in `dist/montana-release/v0.3.0-release-check/`.
**Accepted.**

- Map info: *LM Topo50 – ©Lantmäteriet, Trafikverket (NVDB)*, *LM Skoterleder –
  ©Lantmäteriet*, one © each (`97`, `107`).
- Täby at 1.2 km, 300 m and 250 m (`127`, `136`, `266`): street names in the small line
  font, place names stay dominant, reserves and road shields as before.
- Falun at 90 m (`317`): street names from the Dalarna FileGDB extract.
- Storuman–Tärnaby–Syter (`430`–`466`): lake and mountain names are back (#79), contours,
  hatching and trails as in v0.2.
- Snowmobile overlay around Tärnaby and Hemavan at 1.2–5 km (`469`, `478`).
- *Zoom Levels › Street Label = Off* hides the street names, but only after the next zoom
  step: the device keeps the labels already drawn until it loads another zoom level
  (device behaviour, not the map).

## 2026-11-23 – what *Map Points* and *Land Cover* control (#81)

Montana 700, 25.70, profile Hike, 200 m. Kit `spikes/10-label-sizes/make_category_kit.py`
(`lm-labelcat.img`, family 5758, east of Täby, no TYP): A city points `0x0100`–`0x1100`,
B label points `0x2800`–`0x2806`, C geographic POIs `0x65xx`/`0x66xx` alone, D common POIs,
E named polygons (lake `0x3c`, forest `0x50`, park `0x17`, wetland `0x51`, glacier `0x4d`),
F named lines (contour `0x20`, stream `0x18`, river `0x1f`, trail `0x16`). Captures in
`dist/montana-release/v0.3-label-categories/`.

| Setting | A city | B label pt | C geo POI | D POI | E polygons | F lines |
|---|---|---|---|---|---|---|
| Baseline: text Small, zoom Auto (`87`–`91`) | labelled | labelled | icon, **no label** | icon, no label | labelled (not the park) | labelled |
| *Zoom Levels › Map Points = Off* (`116`–`125`) | – | – | **icons hidden** | **icons hidden** | – | – |
| *Zoom Levels › Land Cover = Off* (`143`–`154`) | – | – | – | – | **land polygons and their labels hidden**; lake stays | – |
| *Text Size › Map Points = None* (`198`–`208`), *Large* (`260`–`270`) | – | – | – | – | – | – |
| *Text Size › Land Cover = None* (`225`–`237`) | – | – | – | – | **labels of forest, wetland, glacier hidden**; lake label stays | **contour label hidden**; river label stays |
| *Text Size › Land Cover = Large* (`282`–`291`) | – | – | – | – | glacier label larger, others dropped for space | contour label dropped |

"–" = no visible change.

- City points and `0x28xx` label points – all place names and map texts on our maps – follow
  **none** of these settings; only *Detail* moves them.
- *Map Points* governs POI **symbols** (geographic and common POIs); their names are not drawn
  at any text size. So the unlabelled `0x65xx`/`0x66xx` search points are firmware, not a
  setting (AGENTS.md lesson holds).
- *Land Cover* governs land polygons and their labels, and the **contour labels**: text size
  None gives a map without contour numbers. Lake polygons and river labels are not land cover.
- With street names (*Street Label*, 2026-11-22) this gives three device-side switches for an
  activity profile: street names, contour labels and POI symbols, plus all land polygons.

## 2026-11-23 – activity profiles written from the computer (#81, #78)

Montana 700, 25.70. Captures and profile copies in `dist/montana-release/v0.3-profile-test/`.
Each activity profile is an XML file `Garmin/Profiles/<name>.gpf` on the USB volume; the
file name is the profile name (there is no name field inside).

| Step | Result |
|---|---|
| Edit `Hike.gpf` while Hike is the active profile, eject | **Lost.** The device keeps the active profile in memory and writes it back over the file – when a USB connection starts (file time = plug-in time) and when it switches to another profile. *Zoom Levels* and *Text Size* still showed the old values (`22`, `28`). |
| Copy `Hike.gpf` (edited) to a new `LMTest.gpf`, eject, *Profile Change › LMTest* | **Works.** The new profile appears and has the values from the file (`33`–`98`). |
| With Hike active, change one value in the inactive `LMTest.gpf` (`LandCoverText` 0 → 1), eject, switch to LMTest | **Works.** *Text Size › Land Cover* = Medium (`27`). |

So the computer can set up profiles, but only profiles that are **not active** when the device
is connected: the device reads a profile file when it switches to that profile, and saves the
active one from memory. Map Manager choices (`ImgSelectName` lists the maps switched off) come
along with the profile. macOS writes `._<name>.gpf` AppleDouble files next to edited
profiles; remove them so the device does not see them.

Consequence for #81 and #78: a tool can ship ready-made profiles (e.g. *LM Hike*, *LM Town*,
*LM Snowmobile*) as new `.gpf` files based on the device's own profile, and update them later
as long as another profile is active. Editing the active profile has to be done on the device.

## 2026-11-22 – street names switched off per activity profile (#81, #77)

Montana 700, 25.70, the v0.3 candidate `lm-topo50.img` (`--nvdb-dir`). Captures in
`dist/montana-release/street-label-zoom-off/`.

*Map Setup › Advanced Setup* offers two street-label settings per activity profile:

| Setting | Choices | Effect on our map |
|---|---|---|
| *Text Size › Street Label* (`StreetLabelText`) | Small, Medium, Large – **no None** (`52`) | none visible (TYP `FontStyle=SmallFont` wins) |
| *Zoom Levels › Street Label* (`StreetLabelZoom`) | **Off**, Auto, 5 m, 8 m, 10 m … (`70`) | **Off hides the NVDB street names**; Auto = 1, Off = 0 in the profile |

With *Street Label* zoom = Off, Täby at 500 m and 200 m (`153`, `173`) keeps town and
settlement names, road-number shields (E18, 262, E18.20), *Naturreservat* and contour labels;
only the street names are gone. *Map Points* and *Land Cover* text sizes do have a None
(`56`, `61`).

So a calm map and a town map need no separate builds: street names can be switched per
activity profile on the device. This answers the first test of #81 and makes the
street-name overlay (#77) optional rather than required.

## 2026-11-22 – lake and mountain names missing in the Sweden map

Montana 700, 25.70, the v0.3 candidate `lm-topo50.img` (`dist/sweden-v0.3-nvdb`, `--nvdb-dir`, Topografi 250). Captures in
`dist/montana-release/v0.3-labels-missing/`: Täby at 300 m and 150 m (`234`, `240`) look as
before; around Tärnaby–Hemavan at 800 m–1.6 km (`256`, `260`, `266`, `272`) villages and
road numbers show, but **no lake or mountain names**.

Cause: since `b3b45d7` (2026-11-21, #16, so already in v0.2.0) the `continue` of the
searchable `0x6500`/`0x6600` rows sat in the `order` column of `mapping.csv` (one comma
short). Every Hydrografi and Terrängnamn text stopped at its invisible search point and never
reached the `0x2800` label rules. Fixed by moving it to `options`; `stylegen.load` now rejects
a non-numeric `order`. Storuman build: `0x2800` labels at level 0 from 176 to 3 803
(Laxfjället, Norra Sytertoppen, Stenträsk, Juktån labelled again). **Device recheck
(Storuman dev map with the fix): lake and mountain names show.**

Device settings tried at the same time: *Text Size › Map Points* None → Small made no visible
difference on our maps (so the unlabelled `0x65xx`/`0x66xx` points are not explained by that
setting), and *Street Label* Medium → Small made no visible difference to our street names in
Täby (TYP `FontStyle=SmallFont` already sets them; captures `291`, `314`, `322` at 65–150 m in
`dist/montana-release/v0.3-labels-fixed/`).

Device settings during this and the earlier checks (profile *Hike*, *Map Setup › Advanced
Setup*): Detail = Normal; Text Size: Map Points = None, User Waypoints = Small,
Street Label = Medium, Land Cover = Small.

## 2026-11-25 – street search resolves streets (#72)

Montana 700, firmware 25.70. Dev map of Täby (`--municipality 0160 --dev --nvdb-dir`,
0.7 MB): roads with an NVDB street name get `road_class`/`road_speed` and `mkgmap:city` /
`mkgmap:region` set **in the style** from `lm:kommun`/`lm:lan` (the earlier map set them on
the input, which mkgmap ignores with our style), built with `--index --net` and
`--country-abbr=SWE`. NET: 2 169 of 2 171 roads with city Täby, region Stockholms län.
OpenMapChest Northern Europe (mkgmap, with house numbers) was loaded at the same time.
Captures in `dist/street-search2/scrn/` (`184`, `236`, `248`, `280`–`310`).

| Check | Result |
|---|---|
| *Where to? › Addresses*, Sverige, street only | "None Found": the device asks for a house number first |
| Number 4 + Stora Marknadsvägen | Hits from both maps: ours as "Stora Marknadsvägen Täby, SWE", OpenMapChest's with number and postcode ("… 2 18334 Täby Kommun") |
| Number + Vesslevägen, choose our hit | **Resolved**: the map opens on the street with a pin |

So a street resolves once roads carry a city set in the style. The device still wants a
number; without house numbers in the map it falls back to the street. House numbers need an
address source and `--housenumbers`.

## 2026-11-22 – street search dev map (#72)

Montana 700, firmware 25.70. Dev map of Täby, Hemavan and Falun (`--bbox` ×3,
`--nvdb-dir` with Stockholm, Västerbotten and Dalarna): named roads as roads
(`road_class`/`road_speed`), `mkgmap:city` = municipality and `mkgmap:region` = county from
NVDB KommunLanReg, built with `--index --net` (7.5 MB), then with `--index --route`
(8.0 MB). Captures in `dist/montana-release/v0.3-street-search/` (`74`, `82`, `149`, `293`)
and `dist/montana-release/v0.3-street-route/` (`34`, `36`).

| Check | Result |
|---|---|
| *Where to? › Addresses* | **Appears** after a restart (it did not with earlier maps) |
| Search area | Only nearby municipalities (Täby from Täby); others need *Search Near* a point there. *Select Map* is not offered in the address search |
| Street name | Found as a suggestion (Enstavägen, Ängesdal) |
| Choosing the street | **"None Found"**, empty result list, with `--net` and with `--route` alike |

So the street index (MDR) holds the names, but the device does not resolve a street to a
road. Not yet known: whether it needs house numbers (`--housenumbers`, no address source
yet), a different country/region setup (`--country-abbr` is "SE"; a mailing-list thread
suggests three letters), or roads without the duplicate unnamed copy at lower levels.

## 2026-11-22 – Sweden map with NVDB street names (#71)

Montana 700, firmware 25.70. Build `c732baf` (`lm-topo50.img` 1.88 GB, 410 tiles, NVDB
Betraktelsedatum 2026-11-17; `lm-skoter.img` unchanged from v0.2.0), installed with
`lm-garmin install` (verified copy, 13 min 55 s). Captures in `dist/montana-release/v0.3-nvdb/`.
**Works as intended**, with one style finding.

| Check | Captures | Result |
|---|---|---|
| Täby / Ensta, 120 m and 65 m | `217`, `226` | Streets named from NVDB (Sportvägen, Lindvägen, Djäknevägen …). |
| Falun centrum, 120 m and 60 m (FileGDB) | `279`, `282`, `286` | Streets named (Svärdsjögatan, Östra Hamngatan, Åsgatan …). |
| Täby, 800 m | `354` | Towns and road shields only, no street names. |
| Map info | `307` | "©© Lantmäteriet, Trafikverket (NVDB)": the device prints its own "©", so the message must not start with one. |
| Search, Cities | `394` | Vallentuna, SE, 8.97 km N. |

Finding: street labels use the device's default line font, which is larger and bolder than
the town labels (compare "Ensta" and "Falun"). They compete with place names, and where a
street changes name the labels do not fit, so the change is not visible. 

Dev build with `FontStyle=SmallFont` on the street-name types (captures in
`dist/montana-release/v0.3-small-font/`: `47`, `55` Täby at 120 m and 65 m; `84`, `86`, `94`
Falun at 120 m, 50 m and 180 m): name changes along a street now show (Ilervägen/Mårdvägen,
Svärdsjögatan/Kristinegatan), but street names look as large and bold as town and waypoint
labels. A second dev build with `DayCustomColor=#505050` on streets and `LargeFont` /
`NormalFont` on town and settlement points (`dist/montana-release/v0.3-grey/`: `32`, `44`)
looked **the same**. TopoActive Europe at the same place (`51`, `71`, `82`, `94`) draws
street names large and bold like our first build, but Täby larger and "Ella gård" in a
compact font.

### Label kit (`spikes/10-label-sizes`, 2026-11-22)

One small map (`lm-labelkit.img`, family 5759) near Täby, shown alone, night colours.
Captures in `dist/montana-release/labelkit/` (`80`–`133`, at 120 m and 50 m).

| Object | Result |
|---|---|
| City points `0x0100`–`0x0d00` | Same bold label for all types; only the dot shrinks |
| City points `0x0e00`–`0x1100` | Dot, **no label** |
| Label points `0x2800`–`0x2804` with TYP `FontStyle` Small/Normal/Large, `DayCustomColor` | Same small, thinner label for all: TYP font and colour are **ignored on points** |
| Road lines `0x01`–`0x13` without TYP | Same bold label (the default line font) |
| Lines with TYP `FontStyle` | **Honoured**: SmallFont clearly smaller, NormalFont = default, LargeFont larger |
| Line with `DayCustomColor` red | Not seen in night colours; with the grey dev build in day colours, streets stayed black |
| Streams, rivers (`0x18`, `0x1f`) | Small font by default; boundary and railway use the default line font |

Decision: street-name road types keep `FontStyle=SmallFont` (`font=small` in `mapping.csv`,
lines only); the grey colour and town fonts are dropped. The device offers no TYP control
over point labels, so the town–street hierarchy cannot be widened further from the TYP.

## 2026-11-21 – v0.2.0 Sweden release check

Montana 700, firmware 25.70. Release build `1a8f5d6` (`lm-topo50.img` 1.87 GB, 410 tiles;
`lm-skoter.img` 0.9 MB), installed with `lm-garmin install` (verified copy, 13 min 55 s).
Development maps removed from the device. Captures in `dist/montana-release/v0.2.0/`.
**Accepted** ("everything looks excellent").

| Check | Captures | Result |
|---|---|---|
| Täby / Ensta, 250 m | `59` | Streets, names, contours and reserve hatching as in the accepted dev maps. |
| Stockholm, 8 km | `72` | Main roads with upright shields (E4, E18, 73, 77, 268…), towns readable. |
| Tärnaby / Hemavan, 8 km | `158` | E12, lakes, reserves; calm overview. |
| Syterstugan, 250–600 m, overlay on | `226`, `255`, `280` | All trail statuses and the ringed 1836 markers visible; contour labels, "Vindelfjällens nr". |
| Search, Cities with LM Topo50 selected | `324` | Villages listed as "<name>, SE". Before selecting the map, entries with "SWE" came from another map on the device (TopoActive). |
| Search result on the map | `360` | Nedre Björknäs opens at the right place. |

| Record | Result |
|---|---|
| Build commit and device firmware | `1a8f5d6`, 25.70 |
| Enabled maps | LM Topo50, LM Skoter (dev maps removed) |
| Redraw and legibility, Täby and Hemavan/Syter | fast; legible at 250 m – 8 km |
| Search | towns, villages, lakes and mountains with LM Topo50 selected |
| Overlay | four statuses and 1836 marker visible |

## 2026-11-21 – search, reserve names and 2 km contours (#16, #14)

Montana 700, firmware 25.70. Dev map from PR #67. Captures in `dist/montana-search/2026-11-21/`.
Accepted.

| Check | Captures | Result |
|---|---|---|
| Search: Rönningesjön, Stolpaskogen (Täby) | `114`, `123` | **Found** under Geographic Points, with distance and direction. |
| Search: Norra Storfjället, Gakkervattnet (Hemavan) | `213`, `232` | **Found** (also Norra Sytertoppen, Lill-Gakkervattnet, Gakkerbäcken). Results with ", 1768 M" come from another map on the device. |
| Map at 110–400 m, Täby | `257`, `279`, `294`, `354`, `360` | No new icons or duplicate names from the search POIs. Reserve names read "Täby prästgårds nr", "Rinkebyskogens nr" in full. |
| Norra Storfjället, 2 km | `492` | The 100 m contours are thin; the mountain no longer turns dark. The dark band at the top is outside the dev map. |

## 2026-11-21 – snowmobile overlay outdoors, synthetic grid at Ensta (#57)

Montana 700, firmware 25.70, outdoors in daylight at Ensta, Täby. Dev map with the synthetic
grid from `scripts/make_overlay_testgrid.py`: eight trails (1847/1848 × four statuses,
labelled "1847 Ja" … at the north end), three 1836 markers on "1847 Påbj", and bands of
sankmark våt (south third) and fast (middle third), centred at 59.45398 N, 18.06204 E. The
script places the grid anywhere; build it together with the real data as a `--dev` map. Captures in `dist/montana-skoter/2026-11-21/` (250 m, 180 m, 80 m).

| Status | Look (v0.1) | Outdoors |
|---|---|---|
| Påbjuden | red 5 px, dark edge | clearly visible |
| Ja | orange 4 px, dark edge | clearly visible |
| Nej | grey 3 px dashes | hard to see, above all over wetland hatching |
| Ingen information | light-orange 3 px dashes | hard to see |
| 1836 marker | red 9 px square | lost on the red Påbjuden line |

**First change.** Nej and Ingen information as 5 px dashes with a dark edge row; the 1836
marker as an 11 px red square with a 2 px white ring.

**Recheck outdoors** (`dist/montana-skoter/2026-11-21b/`, 250 m and 180 m): the ringed 1836
marker is clearly visible. The dark edge on the dashes was **not drawn**: Garmin line bitmaps
have two colours (dash and gap), so a third edge colour is dropped. Nej and Ingen information
are now two-tone long dashes (10 px on, 6 px off, 5 px wide) with the gap filled in a dark
colour: Nej `#B4B4B4` / `#303030`, Ingen information `#FFB060` / `#7A3A00`.

**Third check outdoors** (`dist/montana-skoter/2026-11-21c/`, 180 m and 80 m): both
two-tone lines are clearly visible over built-up ground, firm wetland and wet wetland, and
easy to tell apart from each other and from the solid Ja and Påbjuden lines. The 1836
markers stay visible. This closes the daylight check of #57.

## 2026-11-21 – street network and reserve hatching (#14)

Montana 700, firmware 25.70. Dev map from PR #64. Captures in `dist/montana-look/2026-11-21/`.
Accepted ("looks fine").

| Area and scale bar | Captures | Observation |
|---|---|---|
| Täby 2 km, 1.2 km | `63`, `70` | The town reads as built-up area with the main streets; no grey mass of local streets. |
| Täby 650 m | `92` | Local streets appear, thin and light; the network is readable. |
| Hemavan / Vindelfjällen 2 km | `153` | The sparser green hatch leaves the terrain visible. The dark look at Norra Storfjället comes from dense 2 px index contours on steep slopes, not from the hatch – a candidate for later tuning. |

## 2026-11-21 – labels and road shields (#16, #62)

Montana 700, firmware 25.70. Dev map from PR #63 (first commit). Captures in
`dist/montana-labels/2026-11-21/`.

| Area and scale bar | Captures | Observation |
|---|---|---|
| Täby 650 m – 2 km, Tärnaby 300 m – 2 km | `61`, `71`, `82`, `107`, `116`, `160`, `178`, `202` | Road numbers are **upright boxes** (E18, 262, 265, 951, E4; E12, 1113, 1117). |
| Täby 600 m – 1.2 km | `71`, `82`, `107` | Village names have no dot; town names (Täby, Danderyd, Sollentuna) keep theirs. Split names and reserves are drawn once. Reserve names are cut at about 24 characters (*Rinkebyskogens naturrese*). |
| Täby 2 km | `116` | No church "Täby" next to the town. |
| Täby 110–300 m | `88`, `97` | Street names, shields and contour labels fit. |
| Search, *Cities* | `253` | Village names are found, but every result reads "<name>, ABC": mkgmap's default country abbreviation. |

**Assessment.** The tester found the map too busy overall for outdoor navigation, above all in
town. At 800 m–1.2 km (resolution 21) nearly every Topografi 50 name was drawn, at a much
larger size than on Karta 1:50 000. The next build thins names by `textstorleksklass`:
class ≥ 3 at resolution 21, ≥ 2 at 22, all at 23; church and reserve names from 22. In the
dev map this drops the labelled points at resolution 21 from 288 to 137 in Täby and from
511 to 306 around Hemavan. The country is set to Sverige/SE.

**Second check** (captures in `dist/montana-labels/2026-11-21b/`, Täby 150 m – 2 km, Tärnaby
400 m – 2.8 km). 2 km looked right; every closer zoom was still too busy, in Täby and around
Hemavan. The captures also give the device's zoom-to-level mapping: index contour labels and
reserve names appear at 400 m and at 800–900 m, so **650–900 m is resolution 22, 1.2 km is
21, 2 km is 20** – one step coarser than assumed. The thresholds move one step: class ≥ 4
from 2 km, class 3 from 650–900 m, class 2 plus church, reserve and information texts from
400 m, class 1 only at the closest zoom. Labelled points at resolution 22: Täby 266 → 137,
Hemavan 488 → 306; at 21: Täby 137 → 68, Hemavan 306 → 125.

**Third check** (captures in `dist/montana-labels/2026-11-21c/`). Hemavan looked about right
at every zoom. Täby was still on the busy side at 400 m – 1.2 km; most labels there are
district names (Ensta, Tibble, Täby park, Näsbypark, Enebyberg). The search list now shows
"<name>, SE" for the dev map; "ABC" entries come from the v0.1 map on the device and "SWE"
from another map. The converter now tags map texts inside built-up land cover
(`lm:i_bebyggelse`, tag schema 5), and place names there come one step later (class ≥ 5
from 2 km, 4 from 650–900 m, 3 from 400 m); information texts in towns only at the closest
zoom. Hemavan is unchanged. Labelled points in Täby: 650–900 m 137 → 107, 1.2 km 68 → 44,
2 km 67 → 43. Nationwide the tagging adds 1.8 s to the text theme.

**Fourth check – accepted** (captures in `dist/montana-labels/2026-11-21d/`, Täby 400 m –
2 km, Hemavan 1.2 km). The tester found the label density OK in both Täby and Hemavan.
Remaining from #16: reserve names longer than about 24 characters are cut by the device.

## 2026-11-21 – street names from NVDB (issue #60)

Montana 700, firmware 25.70. Dev map from PR #61 (`--area taby --area hemavan --dev
--nvdb-dir`, NVDB 2026-11-17), street names on every level where streets are drawn.
Captures are kept locally in `dist/montana-street-names/2026-11-21/`.

| Area and scale bar | Captures | Observation |
|---|---|---|
| Täby, 800 m | `62.bmp` | No street names (town streets start at resolution 20–21); place names and E18 as before. |
| Täby centrum, 250 m | `72.bmp` | Street names are legible but large and dense; they dominate the map at this scale. |
| Täby, 80 m and 70 m | `88.bmp`, `271.bmp` | Street names fit well and follow the lines. Norrortsleden shows its road number **265**. Index contour labels are visible. |
| *Where to?* menu | `179.bmp`, `186.bmp`, `188.bmp` | No address or street search: the menu has Recent Finds, Waypoints, Coordinates, All POIs, Cities and POI categories only. *Later finding:* *Addresses* appears only for maps with NET data (`--net`/`--route`), which this map lacks – see #72. |

**Decision.** The Montana is mainly for navigation off-road, so street names are a bonus
for the detailed zoom. Karta 1:50 000 has no street names at all, and Karta 1:10 000 names
every street. Street names now appear only at resolution 23–24 (the levels that show index
contour labels, about 80 m and closer). Road numbers stay on every level. Street search is
not offered by the device's *Where to?* menu, so no search index is built for street names.

**Recheck with names at resolution 23–24** (same day, captures in
`dist/montana-street-names/2026-11-21b/`):

| Scale bar | Capture | Observation |
|---|---|---|
| 80 m, 120 m | `72.bmp`, `65.bmp` | All streets named and legible. |
| 250–300 m | `122.bmp` | The device already uses resolution 23 here (index contour labels show). It labels only the larger named roads (Turebergsvägen, Stockholmsvägen, Påtåkersvägen, Postvägen); small streets stay unlabelled. Accepted: a hierarchy like the raster maps. |
| 300 m and out | `122.bmp` | Road numbers (265, 873) follow the line, and which numbered roads are labelled varies. Upright shields and `--merge-lines` are tracked in [#62](https://github.com/Allemanskartan/map-builder/issues/62). |

## 2026-11-20 – v0.1 Sweden candidate

Montana 700, firmware 25.70. Used the [nationwide build from `1140add`](benchmarks/2026-11-20-build-sweden-v0.1-rc.json).
The tester reported response and loading times on the order of a second or a
few seconds. The session did not use timed individual measurements. Vallentuna
was found in the town search, and `313.bmp` shows the result selected.

| Area and scale bar | Captures | Observation |
|---|---|---|
| Täby / Stockholm, 800 m and about 2 km | `96.bmp`, `133.bmp`, `142.bmp` | Street hierarchy, shores and many names are readable. The 800 m street network and some 2 km labels are dense. |
| Täby / Stockholm, 5.6 and 8 km | `88.bmp`, `124.bmp` | Main roads and towns are readable. Irregular dark navy patches interrupt the land background. |
| Tärnaby area, 800 m and 2 km | `240.bmp`, `271.bmp` | Contours, roads, lakes and names with Sámi characters are visible. Repeated reserve labels and hatching compete with the terrain in the 2 km view. |
| Tärnaby area, 8 km | `212.bmp` | E12, Tärnaby, and the larger lakes are easy to follow. Dark exterior areas border the coverage, and smaller dark patches occur within it. |
| Syterstugan, 150, 200 and 600 m | `431.bmp`, `436.bmp`, `439.bmp` | The solid red required route is clear at all three scales. A small red square is visible southwest of the hut at 150 m. The 600 m view shows a short orange segment at the bottom-right edge. |

**Overview follow-up ([#15](https://github.com/Allemanskartan/map-builder/issues/15)).**
The navy inside the map matches the background colour outside coverage. A
decoded sample across Täby (17.99–18.18°E, 59.40–59.53°N) had Topografi 50 land
and water polygons over about 99% of the window at resolution 21 and 49% at
resolution 18. At resolution 18 the sample retains sea, lakes, and coniferous
and mixed forest. Built-up areas, open ground and fields account for most of
the missing fill.

### Täby overview retest

In matched-size Täby extracts, retaining more Topografi 50 classes at
resolution 18 increased land and water fill from 47.9% to 76.1% in the
sample window. Keeping smaller polygons in the compiler raised it to 84.8%
and produced 12,870 polygons across the extract. The Topografi 250 option
filled 95.3% with 1,979 polygons, compared with 3,397 in the original
Topografi 50 extract. The retest uses the official polygons at resolution 18.

The **8 km** Montana capture `56.bmp` shows the Täby–Stockholm area with
**LM Topo50 (dev)**. The large dark patches seen in `124.bmp` are largely
gone inside the common mapped area. Roads, towns, shoreline and open land
remain distinguishable. The dark band at the bottom is the edge of the
regional test map. The two views are slightly panned.

The device sample covers SWEREF 99 TM `630000,6540000,730000,6660000` and uses
Topografi 50 `LM2026:173692` with Topografi 250 `LM2026:174947`. The decoded
resolution-18 polygons cover 95.6% of the sample window above. The
[nationwide candidate from `70de4e1`](benchmarks/2026-11-20-build-sweden-v0.1-topo250.json)
uses the same sources and overview level. It was installed and checksum
verified as **LM Topo50**. The tester accepted the result.

### Overlay retest ([#24](https://github.com/Allemanskartan/map-builder/issues/24))

The matched Syterstugan views at **180 m** (`212.bmp` off, `223.bmp` on) show
the winter trail in the base map with the overlay off. Switching on
**LM Skoterleder** adds the red required route and the grey dashed stretch
near the hut. At **200 m**, `272.bmp` shows the solid orange permitted route
and the light-orange dashed route southwest of **65.84761, 15.33030**. The
light-orange dashes are visible and have lower contrast against wetland
hatching. The red 1836 marker is visible in the earlier `439.bmp`.

The tester accepted the result. A separate daylight check at normal
brightness has not been reported. See the
[known status locations](#2026-11-19--snowmobile-overlay-issue-24).

## 2026-11-20 – combined overview polygons and labels

Montana 700, firmware 25.70. Compared **LM Test referens** (family 5770) and
**LM Test oversikt** (family 5771) from the
[combined test build](../spikes/09-overview-labels/README.md). The captures
were slightly panned between maps. Comparisons use landmarks in their common
view. The dark surround at 8 km is outside the test-map footprint.

| Area | Scale bar | Target centre (latitude, longitude) | Observation |
|---|---:|---|---|
| Sytertoppen | 2 km | 65.89225, 15.27215 | The candidate draws additional terrain names. |
| Tärnaby–Hemavan | 2 km | 65.81933, 15.27567 | The candidate draws Norra Sytertoppen and Stor-Laisan. The reference shows Stoere Laajsere in the same lake area. |
| Tärnaby–Hemavan | 8 km | 65.81933, 15.27567 | E12, the larger lakes and the mountain areas are legible. The candidate draws Gakkervattnet and Stoere Vaerie. Stor-Laisan is encoded at this level and was absent from the screen. |
| Täby–Vallentuna | 2 km and 8 km | 59.51056, 18.04693 | The overview has a more continuous land background at 8 km. Main roads are clear in both maps. Vallentunasjön's label was absent at both scales, including in the candidate captures with the info banner closed. |

The file check confirms one candidate placement for Vallentunasjön and
Stor-Laisan per overview level. Their absence on the screen makes label
priority a follow-up for the next build. The Topografi 100 and 250 deliveries
contain Stor-Laisan and omit Stoere Laajsere. Retain verified Topografi 50
aliases where the coarse sources omit an official name as part of the next
label experiment. Redraw timings remain unverified.

In the subsequent search attempt, **All POIs** stopped responding. The user
reported finding other features under **Geographic Points → Water Features**
and no Vallentunasjön. In the two original test builds, Vallentunasjön is a
map label (`0x2800`), so the diagnostic now uses geographic POI types.

With the first diagnostic (**LM Test geo-POI**, family 5772), the device
listed Vallentunasjön in **Water Features** and opened it at the correct lake.
**Spell Search** stayed on the spinner during the test. The build has an
embedded MDR index with 5,507 point records. The next diagnostic (family
5773) uses the same encoding and has three indexed points. Both `LakeTest` and
`Vallentunasjön` were found by **Spell Search** after choosing the diagnostic
under **Select Map**. The screenshot shows **Spell Search** and **Select Map**
in the same menu. Changing the displayed map in **Map Manager** left the
search source unchanged on this device. With **LM Test geo-POI** explicitly
selected, the full-index diagnostic also returned the expected three lakes
through both paths. The two Stormyrtjärnen results opened different lakes, as
shown in the captures. Both builds and the screenshots are kept locally.

The follow-up found Vallentuna under **Cities** and Norra Sytertoppen under
**Land Features**. The mountain search took too long from Täby. Using **Search
Near** with a waypoint at the summit returned results near the waypoint. The
list also showed `Norra Sytertoppen, 1768 M` and `1768` nearby. The compiled
test map contains a named `0x6616` peak and a separate `0x6616` elevation point
labelled `1768`, about 75 m apart. The source of the combined name and elevation
entry was not established. Consider matching the named peak and elevation
point when preparing searchable peaks for the base map.

The pale-blue polygons north of Visinge also appear in the Topografi 50 data
and the Karta 1:50 000 reference. The saturated cyan stroke next to the
position arrow at Ensta is absent from the compiled test map. The source of
this device overlay was not confirmed.

## 2026-11-19 – OSM line visibility and the Täby diagnostic overlay

At Forsavan, the original designated OSM line (`0x10c00`) appeared at 200 m
and disappeared at 250 m, including with the other maps disabled. A continuous
bitmap alone did not change that threshold. With the same bitmap and geometry
but Garmin line type `0x10e0f`, the line appeared at 250 m.

Build a reusable side-by-side test of line types without any source map data:

```bash
uv run python scripts/build_line_diagnostics.py
uv run lm-garmin install dist/line-diagnostics/taby-testlinjer.img
```

Enable **Täby syntetiska testlinjer**, centre the map at **59.45393, 18.06203**
(Ensta), and keep north up. For a visibility comparison, disable the other
maps and take one screenshot per scale at 200 m, 250 m and 600 m. The rows
use equal-length lines at the same encoded zoom levels, numbered north to south:

| Row | Type | Style |
|---|---|---|
| 1 | `0x10c00` | Solid teal, original OSM code |
| 2 | `0x10e0f` | Same solid teal bitmap, revised OSM code |
| 3 | `0x10c01` | Dashed teal |
| 4 | `0x10c02` | Dotted teal |
| 5 | `0x10e14` | Solid orange, Lantmäteriet overlay |
| 6 | `0x10e16` | Dashed grey, Lantmäteriet overlay |
| 7 | `0x04` | Purple standard road type as a reference |

On the Montana 700, all seven lines appeared at 200 m. At both 250 m and
600 m, row 1 (`0x10c00`) was absent and rows 2–7 were visible. At 600 m,
the device hid several labels. The two teal solid rows use identical geometry
and bitmap styling apart from their positions and type codes.

## 2026-11-19 – snowmobile overlay (issue #24)

The paired 250 m screenshots at Syterstugan confirmed that the development
overlay toggles independently. The solid red overlay disappears when it is
disabled and the base map's trail remains. A red 1836 point symbol is visible
on the trail southwest of Syterstugan with the overlay enabled.

| Feature | Observed style | Example location (WGS84 latitude, longitude) |
|---|---|---|
| Påbjuden (required route) | Solid red line and a small red square | 65.88767, 15.38287 |
| Ja (permitted) | Solid orange line, easy to follow | 65.86460, 15.32363 |
| Nej (prohibited) | Dashed grey line, less prominent than the solid routes | 65.89296, 15.39556 near Syterstugan |
| Ingen information (no information) | Dashed light orange line, with the lowest contrast against the terrain patterns | 65.84761, 15.33030 |

All four styles could be identified in the 180–250 m screenshots. Readability
of the physical display in direct sunlight is still unverified.

## 2026-11-19 – raster-inspired style and zoom checks in Täby and Tärnaby

Built with `lm-garmin build --area taby --area hemavan --dev` and tested on the
Montana 700 with the development base map and snowmobile overlay enabled. The
comparison used the Lantmäteriet Karta 1:50 000 raster cut-outs for
[Täby](../tests/data/tatort_659_67_00.ref50k.tif) and
[Lövlund](../tests/data/fjall_727_51_05.ref50k.tif).

| Area and screen scale | Observed on the Montana 700 |
|---|---|
| Täby / Ensta, 35–300 m | Grey local streets and wider main roads are visible. The muted brown contour lines give the street network more contrast. |
| Lövlund / Nedre Björknäs, 180–400 m | Fine contours and index contour labels in metres are visible. Light green vegetation patches leave streams and paths legible. |
| Lövlund / Björknäsviken, 500 m | The fine contours and height labels disappear. Unlabelled index contours still show the terrain. The 10 km southward extension restores land coverage near Vojtjajaure chapel. |
| Stormyrtjärnen, 800–950 m | The orange snowmobile route and blue streams remain easy to follow. The dashed purple restriction boundary is visible. |
| Tärnaby / Gakkervattnet, 2–2.2 km | The sparser index contours leave more room for lakes, main roads and place names. The long terrain-vehicle notices are hidden at these scales. |

The scales above are the scale-bar readings on this device. The base style uses
resolution 23 and higher for fine contours, index contour labels and information
notices. Resolutions 21–22 show unlabelled index contours. Resolution 20 keeps
the index contours at multiples of 100 m.

On the Montana 700, take screenshots from the pause menu. The device saves BMP
files in `Garmin/scrn/`. Keep one centre point while changing scale and include
the scale bar in each capture to make before-and-after comparisons easier.

## Device facts (read from `GarminDevice.xml`, 2026-11-18)

| | |
|---|---|
| Model | Montana 700 (006-B3459-00), software 25.70 |
| Internal storage | FAT32 (`msdos`), 14 GiB, ~10 GiB free |
| Vector maps | `Garmin/*.img` – accepted as BaseMaps, SupplementalMaps, NMaps |
| Other map formats | `Garmin/CustomMaps/*.KMZ` (raster Custom Maps), `Garmin/BirdsEye/*.JNX` (BirdsEye raster), `Garmin/POI/*.gpi` |
| Largest installed map | TopoActive Europe East, one `.img` of 3.4 GB – our expected 0.5–1.5 GB for Sweden is well within what the device handles |

Idea for later (not planned): BirdsEye JNX could carry Lantmäteriet's 1:50 000 raster as an
exact-looking complement to the vector map.

## 2026-11-18 – first full-Sweden build (PR #33, issue #12)

`lm-topo50.img` (2.0 GB) and `lm-skoter.img` (0.9 MB) on internal storage. First impression:
"helt OK" – loads and is usable.

| Observation | Cause | Fix (branch `style/roads-contours`) |
|---|---|---|
| Gravel and country roads in Hemavan/Tärnaby clearly visible | standard road types `0x05`/`0x07` | – |
| Town streets in Täby **not visible** | 534 of ~570 street segments used extended types (`0x10d04` Huvudgata, `0x10d05` Lokalgata liten), and Lokalgata liten only showed on the three most detailed levels | all roads use standard Garmin road types (drawn even without TYP); streets from resolution 20–21 |
| Too much weight on contour labels | every 5 m contour was labelled | only index contours (stödkurvor) are labelled |
| Contour heights shown in **feet** | Garmin reads a contour label as feet. The label held metres, so "625" showed as 625 ft. The device uses a 12-hour clock (`Settings.fit`), so it probably also uses imperial units. | labels written in feet (`${ele|conv:m=>ft}`); a metric device then shows metres |
| Snowmobile overlay: clear, good line widths | – | – |

## 2026-11-18 – planning kits v2, v3 and label diagnostics (issue #1)

Device: Garmin Montana 700, maps on internal storage in `Garmin/`. Other maps present:
Worldwide DEM Basemap NR, TopoActive Europe East 2026.11.

| Question | Result |
|---|---|
| Several `.img` files side by side | **Yes**, each listed in *Map Manager*, as long as **every map has its own tile numbers** – a map with already-loaded tile numbers is skipped silently |
| Overlay on/off independently | **Yes** |
| Unicode (unsigned, from mkgmap) | **Loads**; á ŋ č Č đ ŧ display correctly on city and label points |
| Overlay styles (Påbjuden, Ja, Nej, Ingen information, 1836 points) | **All visible** once placed on all zoom levels (v3) |
| Labels on `0x650d` (lake) and `0x6614` (land feature) POIs | **Not drawn** (icon only) |
| Labels on `0x0c00` (city) and `0x2800` (label) points | Drawn |
| Address search | Not available – Topografi 50 has no addresses or street names (expected); the menu also needs a map with NET data (#72) |
| Place search (Lövlund, Enebyberg, Sätra) | **Works** |
| Redraw speed, colours | Fast and smooth; colours fine |
| Activity profile (Hiking vs Boating) | **No effect** on which label rows were drawn |

Details and kit descriptions: [spikes.md § S6](spikes.md#s6--device-test-kit-spikes06-device-test).

Decisions: ADR-0005 accepted (Unicode); overlay ships as its own file (ADR-0004); map texts
become label points (issue #16); tile-number ranges per map file (issue #3).
