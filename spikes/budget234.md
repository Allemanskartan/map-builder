# How many tiles can the Montana draw at once? (#234)

Wide 12 covers the 50 km view and Wide 514 leaves stepped gaps, with the same content. The
detail map ending at resolution 18 failed in the same way (#243). These three maps narrow
down the limit before any new national layout is built.

Content, style, levels and the 88 towns are those of `standalone234.py`, from the very same two
input files. Each of the 12 regions is cut in halves with equally many production tiles until
the wanted number is reached, so a place keeps its relative tile density. The footprint is
identical in all five maps. The cuts follow the production order of regions, south to north.

| Map | Family | Tiles | Bytes | SHA-256 |
| --- | ---: | ---: | ---: | --- |
| AK234 Wide 100 | 5840 | 100 | 677888 | `72bc77f1f23b5e6212a7ce82e4a48ec6ff5e531b7e9974f615f4149883580b47` |
| AK234 Wide 200 | 5841 | 200 | 1677312 | `c7db3f39e1f98ab0d4516a24f7feb90feea9d2aae4f3a450239b067a537cc994` |
| AK234 Wide 300 | 5842 | 300 | 2447360 | `78a52169a56d3de7b3ad95bdafcca33903de87ddf4b62a789a4052415d8101b8` |

One tile in Wide 200 and two in Wide 300 have no features: they lie over Finland.

```sh
uv run python spikes/budget234.py --inputs dist/234/wide2 --out dist/234/budget
```

`--inputs` is the output folder of `standalone234.py`.

## Tiles in view

Calculated from the layouts, with the map scale measured in the 50 km captures of #243.
Approximate, for a north-up view centred on the place.

| View | Wide 12 | Wide 100 | Wide 200 | Wide 300 | Wide 514 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Enköping 25 km | 5 | 21 | 43 | 66 | 95, works |
| Enköping 50 km | 8, works | 55 | 117 | 171 | 269, gaps |
| Enköping 80 km | 9 | 75 | 157 | 239 | 387 |
| Enköping 120 km | 11 | 91 | 183 | 277 | 464 |

If the number of tiles in view decides, the limit is between about 95 and 269. The order of
the results in this table then gives it more closely.

## Device test

Enable one map at a time and disable all others. North up, centred on Enköping. Start with
Wide 300. At 50, 80 and 120 km wait 30 seconds and capture. Then do the same with Wide 200, and
with Wide 100 if Wide 200 has gaps. Capture Map Manager once per map.

A result that follows the number of tiles in view supports a tile limit. If the maps fail at
the same zoom whatever their tile count, look elsewhere. These maps are light, so a detail
map may meet another limit earlier.

## Montana 700 result, 2026-12-19

Captures stay local in `dist/234/budget/device/`. Wide 200 was identified from the order of the
captures; Map Manager was captured for Wide 300 (65) and Wide 100 (191) only.

| Map | 50 km | 55 km | 60 km | 80 km | 120 km |
| --- | --- | --- | --- | --- | --- |
| Wide 300 | complete (90) | complete (126) | collapsed (121) | collapsed (104) | collapsed (111) |
| Wide 200 | complete (156) | complete (168) | collapsed (172) | collapsed (160) | collapsed (164) |
| Wide 100 | complete (206) | complete (220) | collapsed (212) | collapsed (215) | not captured |

There are two separate limits.

1. **Tiles.** Wide 300 is complete with about 183 tiles in view at 55 km. Wide 514 had gaps with
   about 269 at 50 km. The limit for these light maps is therefore between about 183 and 269
   tiles in view, if the number of tiles decides. A detail map may meet a limit earlier.
2. **Zoom.** From 60 km all three maps are reduced to the same patch by Falkenberg and Helsingborg.
   It is tile number 1 (54.84–57.35° N, 7.43–12.70° E) in each of them. Wide 100 fails with
   fewer tiles in view than Wide 300 shows at 55 km, so this is not the tile limit.
   A likely cause is the level table: all maps end at resolution 16, above which mkgmap
   adds one empty level at 15. The device seems to change to that level between 55 and 60 km.
   Not proven. The #241 map and Wide 12 end in the same way; neither was captured at 60 km.

Next: a Wide 300 with one more level with features, for example `3:14`, to see whether the
map then stays complete from 60 km. If so, try a national layout of about 300 tiles or fewer.

## Wide 300 with a level at resolution 14

*AK234 Wide 300 L14* (family 5843, 2453504 bytes, SHA-256
`26c96a0b54d8ee0008174a325f016dfe1d60f26d54fc0c41ca5a2f8966b9f333`) is Wide 300 with level
`3:14` added. Same input, tiles, types and 88 towns; mkgmap drops the smallest shapes at level 3.
mkgmap's empty top level moves from resolution 15 to 13.

```sh
uv run python spikes/budget234.py --deep 5843 --inputs dist/234/wide2 --out dist/234/budget-l14
```

Enable this map alone, north up at Enköping. Wait 30 seconds and capture at 55, 60, 80, 120 and
200 km, and note the first scale where it collapses to one tile, if any.

- Complete from 60 km: the missing level caused the collapse.
- Collapse at a wider scale: the same happens when the device reaches the new empty level.
- Stepped gaps instead: this is the tile limit, with up to 300 tiles in view.
- Collapse at 60 km as before: the level table is not the cause.

### Result, 2026-12-19

Captures in `dist/234/budget-l14/device/`: Map Manager 36, 50 km 71, 55 km 76, 60 km 80/81/99,
70 km 88, 80 km 116. 120 and 200 km were not captured.

- **The added level removes the collapse.** The map is drawn at 60, 70 and 80 km, where every map
  ending at resolution 16 was reduced to tile 1. So the cause was the level table, and the #241 map
  presumably needs a wider level too.
- **The tile limit is about 200.** Registered on 35–50 town dots per capture, the highest tile drawn
  at 70 and 80 km, and in the last 60 km capture, is 199 of 300. Everything after it in the
  tile order is blank. The edge is the same in repeated captures. At 55 km drawing ends at
  tile 211, with several lower numbers out of view. This agrees with the earlier maps: about
  183 tiles complete, about 269 with gaps.
- Tile 1 is blank on the west coast from 60 km. Not explained.

The device seems to take tiles in number order until about 200 are used. Whether other enabled
maps share the limit is not tested.

### What this means for a national layout

Sweden must fit in fewer than about 200 tiles, with a level wider than resolution 16. Estimated
from the #241 subfiles, merging by tile count is not enough: at 180 tiles 25 of them would
have more than 16 MB in RGN, which its 3-byte offsets cannot address. The total is 1,874 MB,
so 180 tiles balanced by size would average 10.4 MB. That is feasible on paper, not built.

Next, still cheap: a light map with about 180 tiles and levels at 14 and 12, checked from 60 km to
the widest zoom. A national build only after that, since copying it takes about 43 minutes.

## 180 tiles with levels at resolution 14 and 12

*AK234 Wide 180 L12* (family 5844, 1554432 bytes, SHA-256
`46784b6b2b37ca7247bb4f4d4409867e29566580dba22a085f5f1cf4dd7ef521`) stays under the limit of about
200 tiles with all of Sweden in view. Levels `3:14` and `4:12` have the same types and 88
towns; mkgmap's empty top level is at 11.

mkgmap normally drops polygons smaller than 8 pixels. At resolution 12 that removed three
quarters of the forest and almost half of the sea, which would look like missing tiles. This
map is compiled with `--min-size-polygon=0`, and level 4 then keeps 93 % of the sea and 90 % of
the forest area of level 2, but half of the lake area. A national map needs a better
solution: geometry generalized for that scale.

```sh
uv run python spikes/budget234.py --deep 5844 --inputs dist/234/wide2 --out dist/234/budget-180
```

Enable this map alone, north up. Wait 30 seconds and capture at 55, 80, 120, 200, 300 and
500 km, with all of Sweden in view where it fits. Expected: complete at every scale until the
device reaches the empty level. Small holes in forest or lakes are not missing tiles; look for
straight, stepped edges and for roads that end at one.

### Result, 2026-12-19

**Passed from 25 to 120 km.** Captures in `dist/234/budget-180/device/`: Map Manager 40, 25 km 68,
55 km 75, 80 km 83, 120 km 94. No stepped gaps and no collapse. At 120 km all of Sweden, and so
all 180 tiles, is on the screen at once. 200 km and wider were not captured.

Both conditions together solve the wide view for this light map: fewer than about 200 tiles in
total, and levels with features wider than resolution 16. Not tested: the same layout with
national detail, whose tiles are far heavier (about 10 MB of RGN each on average), and
redraw times.
