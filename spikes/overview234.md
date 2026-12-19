# Montana overview experiment (#234)

Keep the 1:50,000 raster reference for navigation. At overview scales compare
feature selection with Min Karta at the same ground width. The first experiment
checks the compiled data at Garmin level 6 (resolution 16). It does not measure
device speed or prove that labels will be displayed.

Run from the repository root with the usual Garmin build tools and a new
output directory. Use the national GeoPackage directories, including the
text layers. All variants share the same splitter input, including unused
features in the control. No DEM or Topografi 100 is needed for this comparison.

```sh
uv run python spikes/overview234.py --topo50 "$T50" --topo250 "$T250" \
  --topo1m "$T1M" --nvdb "$NVDB" --bbox 650000,6570000,680000,6600000 \
  --out dist/overview234
uv run python spikes/check234.py dist/overview234
```

## Stockholm, 30 × 30 km, v0.12.0 source deliveries

Counts are decoded pieces across three tiles. One lake can span several pieces.

| Map | FID | Towns | Lake polygons (0x3c) | Road segments |
| --- | ---: | ---: | ---: | ---: |
| control | 5762 | 14 | 0 | 92 |
| towns | 5763 | 9 | 0 | 92 |
| water | 5764 | 9 | 4 | 92 |
| roads | 5765 | 9 | 4 | 26 |

- Towns keeps the original Topografi 50 point and type. Rank 6+ from
  Topografi 250 requires exactly one same-name town within 6 km nationally
  (132 of 134 names). Stockholm remains. Recheck matches on newer deliveries.
- Water adds Topografi 1M water areas of at least 10 km² before clipping,
  simplified at 150 m. Inspect islands and shorelines on the device.
- Roads replaces the two detailed motorway classes at level 6 with unnamed
  Topografi 1M classes 1801–1803 and class 1804 for European routes and
  numbers 1–99. Inspect continuity, especially changes in road class.
- All 300,716 decoded features at levels 0–5 matched across variants ignoring
  tile IDs and order. The three tiles had 1,026 route centres and 173 restrictions
  in each variant. Counts alone do not prove route or search equivalence.

## Next comparison

This crop covers only about 60 pixels across at 500 m/pixel. Use a larger
multi-tile scene and a minimal control on the same tile layout before asking
for device timing. Compare cold draw separately from the median of three
identical pans at 15, 25 and 50 km. Check 8 km, Cities and Spell Search
(select the map explicitly). Include Mälaren, Stockholm–Uppsala and a sparse
northern scene. Keep the experiment out of production until verified.

## Regional pan comparison

Use the same inputs as above. Run on a filesystem that supports hard links.
The splitter runs once. Each variant gives the same PBF tiles a new family
prefix so all three maps can coexist on the SD card. The numbers in
`shared/areas.list` belong to the intermediate split only.

```sh
uv run python spikes/overview234.py --pan --topo50 "$T50" --topo250 "$T250" \
  --topo1m "$T1M" --nvdb "$NVDB" --bbox 480000,6500000,740000,6730000 \
  --out dist/pan234
uv run python spikes/check234.py --pan dist/pan234
```

| Map Manager | FID | Level 6 |
| --- | ---: | --- |
| AK234 control | 5766 | Current selection |
| AK234 roads | 5767 | Ranked towns, large water areas and generalized roads |
| AK234 minimal | 5768 | Same ranked towns as roads, only automatic tile backgrounds otherwise |

### Montana 700

Use the SD card. Enable only one test map at a time, disable other detailed
maps and overlays, keep the same map detail and use north up. Use View Map
on A (59.658521, 16.952218), near Enköping. B (59.651172, 17.395495) is
25 km east. The test map covers 260 × 230 km. Blank margins at high zoom-out
are expected. A 50 km view can include the entire crop, so interpret it as
a redraw check, not a national pan benchmark.

1. For each map, note time to first complete draw at 25 km separately. Record
   whether the device was restarted. Capture the centred view once per map.
2. At 25 km pan east from A to B three times, returning to A between attempts.
   Time from release to stable drawing. Compare medians. Repeat at 15 and
   50 km if the difference is unclear. Note any fallback basemap.
3. Compare control and roads at 8 km. Check Stockholm and Uppsala, Mälaren's
   islands and links to Västerås. Check Cities and Spell Search with the
   correct test map explicitly selected.

If minimal is also slow, investigate shared costs such as tile count and the
sea/background treatment separately. Similar timings cannot identify the
bottleneck by themselves. Test the national layout before release.

### Regional results (v0.12.0 inputs)

All maps have 56 tiles, 6,812,673 decoded features at levels 0–5, 5,509
route centres and 619 restrictions. These are counts, not a routing test.

| Level 6 | Town points | Roads | Lake pieces | Sea pieces |
| --- | ---: | ---: | ---: | ---: |
| control | 246 | 362 | 0 | 589 |
| roads | 47 | 222 | 91 | 589 |
| minimal | 47 | 0 | 0 | 0 |

Stockholm, Enköping, Västerås and Uppsala survived selection. Seven E4/E20
segments in control carry NET references. No lines in roads or minimal do
at this level. Each variant has 56 automatic background polygons.

**Strict comparison fails on two tiles.** The checker reports all differing
tile suffixes and exits nonzero. We compared the differing features separately
by decoding the individual tiles and measuring the symmetric difference of
the polygon unions per level in EPSG:3006.

- roads vs control, 0036: five forest pieces (0x50) near the southwest edge.
  Differences cover 1,113 m² at level 2 and 1,558 m² at level 3.
- minimal vs control, 0018: three sea pieces (0x28) near the eastern edge.
  The difference covers 0.293 km² of about 108.5 km² at level 5.

Other decoded detail features and per-tile routing counts matched. The cause
of the polygon differences is unresolved. Use the kit to compare level 6
only. Investigate repeatability before promoting a production change.
