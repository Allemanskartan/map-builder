# Style comparison against Karta 1:50 000 (issue #68)

A small check of the v0.7.0 style against Lantmäteriet's Karta 1:50 000, made 2026-11-30.
Sources: the two CI reference rasters (`tests/data/*.ref50k.tif`: Täby and the mountains by
Nedre Björknäs), the raster comparison of the fixture builds (`render`, see
[raster-comparison.md](raster-comparison.md)), and screenshots of the Sweden map on the
Montana 700 (2026-11-30).

## Area colours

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

## Line colours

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

## Line widths (mm → px)

Not done. It needs the line widths of the Karta 1:50 000 legend in millimetres, which are not
in the repository. On the Montana 700 (480×800 px, 5″, about 186 px per inch) 0.1 mm is
0.7 px, so every legend width from 0.1 to 0.35 mm rounds to 1–2 px: the device-tuned widths
(1–2 px for paths and minor lines, 6 px for motorways) are already at that floor. A legend
comparison would mainly check the wide roads.

## Draw order

Documented in [PLAN.md](PLAN.md) §4 and in
the header of `styles/topo50/mapping.csv` (1 background, 2 built-up and fields, 3 water,
4 wetland and terrain, 5 overlays, 6 buildings). Nothing to change.

## Changes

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

## Tooling note

`render` decodes the whole `.img`, which is impractically slow on the Sweden map; use the
fixture builds or a dev map. It now skips one-point lines, which NVDB maps can hold and which
stopped it (`GEOSException: point array must contain 0 or >1 elements`).

## Measured again for the web (2026-12-02)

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
