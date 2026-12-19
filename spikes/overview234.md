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
