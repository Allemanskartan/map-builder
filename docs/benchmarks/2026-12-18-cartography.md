# Day cartography at two scales (#221)

Desktop baseline on `9bc2dea`. Four scenes, two scales and three views per
scene. The Montana comparison is pending. No production style changed.

## Decisions

1. **Start #68 with exposed rock in forest and deciduous forest.** The solid
   grey rock fill hides a large part of Tyresta's forest. Test a sparse,
   transparent TYP pattern that preserves the underlying land cover. Check
   open terrain too before choosing a shade. Test the lighter deciduous
   green separately. Keep the existing water, urban and mountain colours.
2. **Use #80 to separate settlement names from towns.** Compare Ensta
   with Tibble. Keep the visible town and the searchable settlement. Reject
   any variant that loses search, adds a second result or leaves a stray dot.
3. **Keep the web overview selective.** Small streets and place names may
   disappear at 20 m/px. Check protected-area names separately before adding
   density across all categories. Check ferry contrast in Vaxholm on hardware
   before changing line widths. Retain the device-tuned widths as controls.

## Scenes and observations

Coordinates are WGS84 latitude, longitude. The last column gives the rounded
SWEREF 99 TM centre in metres. Use the same positions for device checks.

| ID | Scene | Latitude | Longitude | East, north |
|---|---|---:|---:|---|
| A | Täby, urban | 59.445 | 18.071 | 674114, 6593624 |
| B | Tyresta, forest | 59.175 | 18.250 | 685724, 6564064 |
| C | Sågbäcken by Gakkervattnet, mountain | 65.665 | 15.280 | 512875, 7282599 |
| D | Vaxholm, coast | 59.402 | 18.350 | 690165, 6589604 |

| Scene | Detail, 5 m/px | Overview, 20 m/px |
|---|---|---|
| A | Raster and web distinguish the weight of Täby, Tibble and Ensta. Web text is smaller and leaves more street detail visible. The IMG encodes Ensta as 0x0a00 and Tibble as 0x0800. Both looked bold in the earlier [Montana test](../device-testing.md) (v0.2, capture 59). | E18 and the railway remain easy to follow on the web with fewer local streets. The decoded IMG retains a denser network. Both place types remain encoded at level 3. |
| B | Bylsjön, wetlands and the trail network align well on the web. The raster names Sörmlandsleden in this window. The web shows its line without the name. The IMG preview is dominated by grey rock and reserve hatching. | The park outline survives in both vector views. The raster names Tyresta nationalpark. The web view lacks that name and the IMG contains it at level 1 only of the two levels sampled. The protected nature rule starts at web z12 and Garmin resolution 23. |
| C | Wetland stripes, contours, Sågbäcken and the trail crossing align well. The web preserves the separation of trail colours. The desktop IMG preview cannot test the actual device dashes. | Gakkervattnet and Gaekere both appear on the web. The decoded level 3 includes Gakkervattnet. Gaekere is present at level 1. Check both names with the same centre on device. |
| D | The web keeps the ferry distinct from road 274. The IMG preview shows a solid line because the renderer simplifies dashes. Vaxholm and the fjord names are encoded in the detail map. | The web prioritizes Vaxholm, Resarö and major crossings over small islands. The red ferry lines look prominent in the IMG approximation. Check on device. |

## Colour evidence for #68

Count final pixels of one Garmin fill on the **original** 528 × 528 detail
grid. Read the corresponding RGB values in the reference half of
`side-by-side.png`. Counts exclude pixels overdrawn by other colours.
These are empirical samples. A pixel can include more than one cartographic
layer and the modal RGB is not necessarily a legend colour.

| Scene and Garmin type | Preview RGB | Pixels | Most common Karta 1:50 000 RGB | Matches |
|---|---|---:|---|---:|
| B, exposed rock 0x10f05 | #B4B4B4 | 102,360 | #C7D9B3 | 82,727 |
| B, coniferous/mixed forest 0x50 | #D4EEB7 | 93,793 | #D4EEB7 | 65,521 |
| D, deciduous forest 0x10f01 | #C7D9B3 | 1,157 | #E3F7C7 | 710 |
| D, exposed rock 0x10f05 | #B4B4B4 | 6,541 | #C7D9B3 | 3,844 |

The grey fill covers 36.7% of the Tyresta detail grid. The web uses
#A09AA7 at 25% opacity for rock and #E3F7C7 for deciduous forest. The
desktop classifier currently assigns #C7D9B3 to deciduous forest and
has no separate rock class. Review that assumption before interpreting
forest intersection-over-union scores as errors in geometry. Vaxholm water
scores 0.990 at detail and 0.982 at overview on the classified pixels.

## Reproduction and limits

- Lantmäteriet Karta 1:50 000 raster sheets `65_6_55.tif` (A, B, D) and
  `72_5_50.tif` (C), Topografi 50 LM2026:173692, NVDB 2026-11-17
  (sverige8 for Garmin). No hillshade or snowmobile overlay.
- Build one small `--dev --products topo50` IMG per centre with
  `--bbox` extending 5,600 m each way, `--nvdb-dir` and `--topo250-dir`.
  Run `allemanskartan render` on each IMG with the sheet as `--reference`.
  Use `--level 1 --meters-per-pixel 5` and a bbox extending 1,320 m each
  way, then `--level 3 --meters-per-pixel 20` and 5,280 m each way.
  These are resolutions 23 and 21. The margin accommodates grid rotation.
- Web uses the archived v0.10 national vector.pmtiles (sverige6), the
  current generated day style, matching sprites, Inter glyphs and MapLibre
  GL JS 6.20.0. The day style is unchanged since v0.10. Differences in road
  data between extracts are possible. Use north up, zero pitch, 480 × 480
  CSS pixels at pixel ratio 1. Set zoom to
  `log2(40075016.68558 * cos(latitude_radians) / (512 * metres_per_pixel))`.
  Wait for idle. Reproject the sheet (bilinear) and decoded IMG preview
  (nearest neighbour) to the same EPSG:3857 bounds as each web view.
- Local gallery in `dist/221/index.html`, files
  `{taby,tyresta,fjall,vaxholm}-{5,20}-{lm,web,img}.png`, four centres in
  `dist/221/AK221.gpx`. Keep imagery and GPX local per AGENTS.md.
  The IMG preview draws geometry, approximate colours and widths. Point
  squares are placeholders. It cannot verify labels, symbol collision,
  Garmin patterns or search. The four files have overlapping map IDs.
  Use a single combined build for the [device session](../device-testing.md#cartography-221).
