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
