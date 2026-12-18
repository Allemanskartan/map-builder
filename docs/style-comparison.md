# Style comparison against Karta 1:50 000 (issue #68)

## TYP audit

The [generated comparison by product, geometry and type](translation-table.md#day-colour-and-width-audit)
covers the 159 custom day entries across the three products. Source measurements
come from Karta 1:50 000 [sampled for the web style](adr/0012-web-export-targets.md)
and the [four-scene comparison](benchmarks/2026-12-18-cartography.md). The TYP
uses the first mapping for each geometry and code. Several source classes can
therefore share one line. The audit preserves multiple reference colours and
uses the widest named stroke, excluding secondary strokes such as railway ticks.
Device-only colours, invisible labels and the separate overlay keys have no
implied raster measurement. Night colours still follow #92.

### Legend and line widths

Lantmäteriet, *Topografisk webbkarta, Teckenförklaring*, 2026-05-27,
`tf-twk.pdf`, p. 6, “Skala / Scale ~ 1:50 000”. Read the vector stroke
widths at native A4 size with `pdftocairo -f 6 -l 6 -svg tf-twk.pdf page.svg`.
For a band use the outer stroke once and exclude its central stripe. Check
the transform scale (absolute value 1 for these strokes). The PDF samples
illustrate the symbols. Their dimensions differ from the actual raster.

On a 5-inch 480 × 800 display the nominal density is
`hypot(480, 800) / (5 × 25.4) = 7.346 px/mm`. Multiply PDF points by 25.4/72
to obtain mm. One 5 m raster pixel is 0.1 mm at 1:50 000. The last column
counts the configured width plus a pixel on each side for solid cased
lines. These are nominal screen widths. Verify the device's rendering separately.

| PDF symbol | PDF pt | mm | PDF → px | Raster → px | TYP px |
|---|---:|---:|---:|---:|---:|
| Motorväg | 4.375 | 1.543 | 11.34 | 6.61 | 9 |
| Motortrafikled | 3.750 | 1.323 | 9.72 | 5.88 | 8 |
| Mötesfri väg | 3.750 | 1.323 | 9.72 | 5.14 | 8 |
| Landsväg | 3.498 | 1.234 | 9.07 | 4.41 | 8 |
| Landsväg, liten | 2.999 | 1.058 | 7.77 | 4.04 | 6 |
| Småväg | 2.248 | 0.793 | 5.83 | 1.91 | 3 |
| Småväg, enkel standard | 1.375 | 0.485 | 3.56 | 1.32 | 2 |
| Övergripande länk | 4.000 | 1.411 | 10.37 | 3.67 | 4 |
| Huvudgata | 2.750 | 0.970 | 7.13 | 3.67 | 6 |
| Lokalgata stor / liten | 2.248 / 1.375 | 0.793 / 0.485 | 5.83 / 3.56 | 1.76 / 1.18 | 2 |
| Järnväg | 0.709 | 0.250 | 1.84 | 2.42 | 2 |
| Länsgräns | 2.126 | 0.750 | 5.51 | 9.55 | 3 |
| Kommungräns | 1.134 | 0.400 | 2.94 | 6.61 | 2 |

Keep the device-tuned widths. The roads lie between the two estimates.
Opaque boundary lines would overpower the roads at the widths of the
translucent raster bands. Check the 2 px ferry against road 274 at Vaxholm
on the device, since the desktop reader does not emulate its dash pattern.

### Paint order and colour decisions

[PLAN §4](PLAN.md) proposed terrain overlays below water. The effective
TYP order is land and forest (1), built land, agriculture and airports (2),
water and glaciers (3), wetlands and terrain (4), protected areas and
facilities (5), buildings and runways (6). Keep that deviation so wetland
and terrain marks remain visible at shorelines. Check for bleed into
water. The polygon order table does not control Garmin line stacking.
Contours below hydrography below roads remains the visual target. Check
crossings on hardware before inferring line order from desktop output.

The test uses the same eight views as #221. Deciduous forest is #E3F7C7.
For rock on mixed forest the target is #C7D9B3. A 50% transparent checker
with ink #BAC4AF averages to that RGB over #D4EEB7. This preserves the
underlying land colour and reduces the contrast of individual marks.
The mkgmap TYP pattern repeats every two pixels. Its transparency is
identical by day and night.

Mean absolute difference per RGB channel (0–255) on the pixels that had
the old fill in the 528 × 528 detail preview, compared with the same
reference grid. This measures colour, not label legibility or geometry.

| Scene | Pixels | Original | 25% #A09AA7 | 50% #BAC4AF |
|---|---:|---:|---:|---:|
| Tyresta rock | 102,360 | 20.5 | 22.3 | 16.0 |
| Vaxholm rock | 6,541 | 21.2 | 24.2 | 18.4 |

Vaxholm deciduous forest (1,157 pixels) improves from 27.0 to 12.3.
The mountain previews and Täby detail are pixel-identical to the control.
Keep the [combined Montana check](device-testing.md#cartography-221)
open for visual texture, shaded relief, night contrast and #80.

## Historical v0.7 comparison

The measurements above supersede the earlier assumptions about the legend,
rock and deciduous forest below.

A small check of the v0.7.0 style against Lantmäteriet's Karta 1:50 000, made 2026-11-30.
Sources: the two CI reference rasters (`tests/data/*.ref50k.tif`: Täby and the mountains by
Nedre Björknäs), the raster comparison of the fixture builds (`render`, see
[raster-comparison.md](raster-comparison.md)), and screenshots of the Sweden map on the
Montana 700 (2026-11-30).

### Area colours

The land-cover colours in `styles/topo50/mapping.csv` are the reference colours: every
polygon class uses the same RGB value as the reference palette in `render.py`. Overlap with
the reference (IoU, CI fixtures):

| Class | Täby | Mountains | Note |
|---|---:|---:|---|
| Water | 94 % | 99 % | |
| Coniferous and mixed forest | 84 % | 93 % | |
| Mountain birch forest | – | 88 % | |
| Open mountain | – | 90 % | |
| Field | 87 % | 90 % | |
| Open ground | 87 % | 54 % | lower in the mountains; the boundary to birch forest and open mountain differs |
| Built-up | 93 % | – | |
| Wetland | 1 % | 1 % | hatch-line overlap only; not a colour error (see raster-comparison.md) |
| Deciduous forest | 0 % | 0 % | no overlap; the class is rare or absent in both windows |

Differences in area shape come from the source: Karta 1:50 000 is drawn from Topografi 10,
the Garmin map from Topografi 50. No area colour needs to change.

### Line colours

The most common reference colours that are not area colours, compared with the style:

| Feature | Karta 1:50 000 | Style | Finding |
|---|---|---|---|
| Footpaths (`Gångstig`, `Svårorienterad gångstig`) | brown, dotted (≈ `#A05828`) | `#333333` dashed | **differs**: near-black paths dominate the forest in Täby |
| Power lines (`Kraftledning *`) | mid grey with pylon dots (≈ `#808080`) | `#333333` / `#555555` solid | **differs**: drawn darker than any road |
| Contours | light brown (≈ `#A88868`; `#C0C090` over forest) | `#A89274` | matches |
| Marked trails (`Vandringsled`) | magenta (≈ `#C04880`) | `#C44982` | matches |
| Nature reserve border | green (≈ `#80D058`) | `#5AB032` | close; ours darker |
| Municipal border | lilac (≈ `#C8A8E0`) | `#D4B0F0` | matches |
| Exposed rock (`Berg i dagen`) | pale grey over the forest tint | `#B4B4B4` solid | ours reads darker; check on the device |

The reference's snowmobile trails (orange, `#D06808`/`#F89000`) belong to the separate
overlay, which has its own style (ADR-0004).

### Line widths (mm → px)

Not done. It needs the line widths of the Karta 1:50 000 legend in millimetres, which are not
in the repository. On the Montana 700 (480×800 px, 5″, about 186 px per inch) 0.1 mm is
0.7 px, so every legend width from 0.1 to 0.35 mm rounds to 1–2 px: the device-tuned widths
(1–2 px for paths and minor lines, 6 px for motorways) are already at that floor. A legend
comparison would mainly check the wide roads.

### Draw order

Documented in [PLAN.md](PLAN.md) §4 and in
the header of `styles/topo50/mapping.csv` (1 background, 2 built-up and fields, 3 water,
4 wetland and terrain, 5 overlays, 6 buildings). Nothing to change.

### Changes

1. Footpaths (`Gångstig`, `Svårorienterad gångstig`) brown `#A05828` instead of `#333333`,
   keeping the dash. Tractor roads (`#606060`) stay grey so they still stand apart from paths.
2. Power lines mid grey `#808080` instead of `#333333`/`#555555`, keeping the solid line.

Exposed rock stays `#B4B4B4`. TYP colours look different on the screen, and the night colours
(`stylegen.night`) follow from the day colours.

**Device check (Montana 700, 2026-11-30)**, Täby, Hemavan, Syter and Nedre Björknäs at 120 m
and 250 m, day and night, with and without shaded relief: the brown footpaths are thin dark
brown dashes, clearly apart from the solid contours; the grey power lines are visible without
standing out; exposed rock is not too heavy. At night the paths turn light dashes and stay
readable. Tractor roads (grey, 3 px dashes) are now the strongest path-like lines; they were
not changed.

### Tooling note

`render` decodes the whole `.img`, which is impractically slow on the Sweden map; use the
fixture builds or a dev map. It now skips one-point lines, which NVDB maps can hold and which
stopped it (`GEOSException: point array must contain 0 or >1 elements`).

### Measured again for the web (2026-12-02)

For the web look (`styles/topo50/web.csv`, ADR-0012) the colours in the raster were sampled along
the vectors and inside the polygons of each type. Some findings above were wrong, and they concern
the Garmin style too. **The Garmin style has not been changed.**

| Feature | Karta 1:50 000 | Garmin style |
|---|---|---|
| `Gångstig` (1624) | grey dots `#666666` | brown dashes `#A05828` |
| `Cykelväg` (1623), `Parkväg` (1842) | brown dashes `#A65B29` | brown dashes `#8A6A3A` |
| `Lövskog` (2646) | `#E3F7C7` | `#C7D9B3` |
| `Berg i dagen` (1571) | a translucent grey over the land cover; over forest it gives `#C7D9B3` | `#B4B4B4` solid |
| `Sluten bebyggelse` (2636) | `#D99461` | `#D58B5B` |
| `Industri- och handelsbebyggelse` (2639) | `#F0F0F0` | `#E0E0E0` |
| `Byggnad` | `#7F7F7F` | `#464646` |
| Facility areas (2831–2833) | a thin dashed edge, no fill | hatched fill |
| `Vattendrag` (1581), shore lines | `#00A6FF`, `#40BAFF` | `#0080E6` (the colour of water names) |

The brown dashes that the first comparison read as footpaths are cycle paths, and `#C7D9B3`, read
as deciduous forest, is bare rock over coniferous forest. That is why deciduous forest had 0 %
overlap.
