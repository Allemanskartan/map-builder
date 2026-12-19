# National detail map ending at resolution 18 (#243)

Part A of the two-map trial in #234. The Montana leaves gaps at 50 km when 514 tiles have
overview data, also with the 12-tile overview (`AK234 Wide 12`) on top. This map is the
#241 national map without its widest level, to test whether the device then leaves the
wide view to Wide 12. It is an experiment: the ordinary build, the styles and the web are
unchanged. Wide 12 is used as it is.

## Design

`detail243.py build` runs the ordinary `allemanskartan.build` with three things replaced while it
runs:

- **Level table** `0:24, 1:23, 2:22, 3:21, 4:20, 5:18`. Level `6:16` is gone from the
  compiled file, not only from the style. `compile_img` derives the DEM distances from the
  table, so there are six instead of seven.
- **Style rules.** Rules that only draw below 18 are dropped (the six Green overview rules),
  and rules that start below 18 start at 18. mkgmap would otherwise fit a 16–16 rule to
  the nearest level. The dropped layers (`mark1000`, `vaglinje1000`) have no other rule,
  so their objects, which are still in the split tiles, fall through to nothing.
- **Ids.** Family 5833, tiles 58330001–58330514, name *AK243 Detail 18*. The last four
  digits are the production tile number, so tile 57500234 is 58330234 here.
  **#244 reserves 5833 for its background variant.** Remove this map from the card before
  that one is tested.

The split tiles are those of the #241 build, read from the stage cache and linked under the
new numbers. `--reuse-only` stops the build instead of converting or splitting again.

## Reproduce

Run from the repository root. Use the deliveries and `--jobs` of the #241 build so that its
tiles are found, and a new output folder. Without those tiles in the cache, leave out
`--reuse-only`: conversion and splitting then run first (about 18 minutes more).

```sh
uv run python spikes/detail243.py build --reuse-only --jobs 10 \
  --nvdb-dir "$NVDB" --dem-dir "$DEM" --topo250-dir "$T250" --topo1m-dir "$T1M" \
  --out dist/243/sweden
uv run python spikes/detail243.py check dist/243/sweden/ak243-detail-18.img
uv run python spikes/detail243.py compare dist/234/sweden/allemanskartan.img \
  dist/243/sweden/ak243-detail-18.img
```

`check` and `compare` exit with 1 on a problem. `compare` decodes both national maps
completely and took 6 minutes. `Levels243.java` reads the level, DEM and index tables
directly, because `ImgDump` lists features and so cannot show an empty level.

## Result, 2026-12-19

Compiled in 6.6 minutes; convert, DEM, overview and split stages all reused.

| | #241 `allemanskartan.img` | `ak243-detail-18.img` |
| --- | ---: | ---: |
| Family | 5750 | 5833 |
| Tiles | 514 | 514 |
| Bytes | 2526937088 | 2526412800 |
| Levels with features | 0–6 (24 … 18, 16) | 0–5 (24 … 18) |
| Empty top level | 7, resolution 15 | 6, resolution 17 |
| DEM levels | 7 (3312 … 211968) | 6 (3312 … 105984) |
| Overview types `0x10e01`–`03`, `0x10f09` | level 6 | none |
| Towns at level 0 (`0x0400`, `0x0800`) | 1,938 | identical names and positions |
| Distinct names at level 0 | 363,542 | identical |
| Index: cities / streets / POIs | 142,814 / 175,795 / 34,333 | same counts |
| Roads in NET, one-way | 1,983,981, 41,870 | same in every tile |
| NOD route centres, turn restrictions | 23,918, 1,694 | same in every tile |

SHA-256 of the candidate:
`1ec43a028f2823784b216744bb8ee18891788de8ad7d50e6674ce3f5bbdd7b00`

Levels 0–5 have the same types and the same number of points. Lines and polygons differ by
at most 33 pieces per level (of 8.6 million lines at level 0), and the length or area per
type by at most 0.01 %. All of it is in five tiles (production numbers 57500220, 57500256,
57500261, 57500381 and 57500470). mkgmap divides each level inside the areas of the level
above, so removing level 6 moved some cuts there. No features were lost.

Background (`0x4b`) is present at levels 0–5 and sea (`0x28`) at all of them.

**The empty top level.** mkgmap always adds one level without features above the widest
one, here at resolution 17. All 514 tiles therefore still list something wider than 18,
with one empty area each. The production map has the same at 15. Whether the Montana
draws nothing, or its next level, when a tile has no data for the scale is what the device
test below shows: it draws the next level.

## Montana 700 result, 2026-12-19

**Failed at 50 km.** With only *AK243 Detail 18* and *AK234 Wide 12* enabled (capture 54),
the device did not leave the wide view to Wide 12. Captures 187, 200 and 206 at 50 km show
level 5 (resolution 18) of this map, drawn with its thick roads and a symbol for every town,
and large stepped gaps where Wide 12 is not drawn either. The operator reports heavy lag.

- Registered against `layout/sweden/areas.list`, drawing ends around production tiles
  218–234. The #241 map ended around 216–234.
- Level 5 has about 174,000 features nationwide against about 7,500 at the removed level 6,
  23 times as many. This probably explains the lag; it was not timed.
- Not assessed: 8–25 km, 80 km, Hemavan, search and routing.

So keep level 6:16 in the production map. A likely reading is that the 514 tiles use up a
drawing budget before Wide 12 is reached. The limit itself is not measured.

## Device test steps

The map has its own family and tile numbers, so it can lie on the card next to the others.

1. Copy `ak243-detail-18.img` (2.53 GB) and `ak234-wide-12.img` to `Garmin/` on the SD card.
   Leave the installed `allemanskartan.img` where it is.
2. In *Map Manager* enable only *AK243 Detail 18* and *AK234 Wide 12*. Disable the ordinary
   *Allemanskartan*: it covers the same area and still has resolution 16. Also disable Wide
   514, the snowmobile overlay and other optional maps.
3. Select *AK243 Detail 18* as the search map before checking Cities or a route.

Rollback: enable *Allemanskartan*, disable the two test maps, then delete their files.
