# National map with 178 tiles (#234)

> The level and the layout are now part of the ordinary build (`layout/sweden`,
> `stylegen.GREEN_LEVELS`). The scripts and `layout234/` described here were removed afterwards;
> they are in commit a59977f. A fresh clone lacks it, since the branch was squashed into `main`:
> run `git fetch origin pull/248/head`, then `git show a59977f:spikes/national234.py`.
> The former layout of 514 tiles is kept in `layout514/` for the spikes.

*AK234 Sweden* (family 5845) is the ordinary Sweden map with two changes, both taken from the
Montana results in `budget234.md`:

1. **178 tiles instead of 514.** The device draws about 200 tiles at most, so all of Sweden can be
   in view at once.
2. **One more level, `7:14`**, with the content of level 6. mkgmap's empty top level moves from
   resolution 15 to 13. mkgmap allows 8 levels and production has 7, so resolution 12, which
   *Wide 180 L12* also had, does not fit without giving up a detail level.

Levels 0–6, style, routing and DEM distances are those of production. Production code is untouched.

## Layout

`layout234.py` writes `layout234/`. It keeps the 12 offline regions and gives each tile at most
13.5 MB of RGN (the format ends at 16 MB). The size is estimated from the RGN of each production
tile, shared out by splitter's node count per grid cell.

A first layout shared it out evenly by area and failed: mkgmap stopped at tile 58450086 with an RGN
over 16 MB. The node counts give 17.2 MB for that tile, the largest in that layout.

`densities-out.txt` comes from splitter on the same inputs as the build, without `--split-file`
and with `--stop-after=split --max-nodes=1600000` (40 s).

## Build and compare

```sh
uv run python spikes/national234.py build --nvdb-dir "$NVDB" --dem-dir "$DEM" \
  --topo250-dir "$T250" --topo1m-dir "$T1M" --out dist/234/national180/sweden
uv run python spikes/national234.py compare dist/234/sweden/allemanskartan.img \
  dist/234/national180/sweden/ak234-sweden.img
```

Build: split 222 s, compile 685 s. 2,451,898,368 bytes, SHA-256
`be69792bfa3283dd5a0de20f4e33331ad19baf1348f741008b6f8ae3de25c0e4`.

Against the #241 map:

- Identical: 1,925 towns, 363,542 names, 1,694 turn restrictions, types at every level 0–6.
- Fewer roads (1,967,646 against 1,983,981), one-way roads and route centres. Expected, since
  fewer tile edges cut roads in two, but not checked road by road.
- One point fewer at level 0 (2,735,164). Not traced.
- Line length and polygon area per type and level are within 0.5 %, except line `0x10e19`:
  7 % longer at levels 1–4. `compare` therefore exits 1. Both maps have it in the same places
  (nothing more than 0.01° apart), so it is the cutting at tile edges that differs.

## Montana test

Enable *AK234 Sweden* alone; it replaces *Allemanskartan* during the test.

Waypoints T1-T5 and routes R1-R2 are in `dist/234/national180/AK234-sverige-test.gpx` (on the card).

1. T1 Enköping at 25, 55, 80, 120 and 200 km, north up: no stepped gaps.
2. T2 Stockholm, T3 Ronneby (the largest tile, 13.7 MB) and T5 Hemavan: pan and zoom at 120 m,
   800 m, 3 km and 12 km. Compare the redraw time with *Allemanskartan*.
3. T4, where three tiles meet south of Uppsala, at 120 m, 800 m and 3 km: no seam or gap.
4. Calculate R1 Täby-Uppsala and R2 Täby-Gävle by car: they cross tile edges.
5. Search for a town and a street.

### Result, 2026-12-19

28 captures in `dist/234/national180/device/`. The operator reports that zooming
and panning felt good, the best so far at wide zooms. No redraw times were measured.

- **Overview: complete at 25, 55, 80 and 120 km** (125, 131, 139, 150), no stepped gaps and no
  collapse. The views are centred on Enköping, so the far north is outside the 120 km view and
  not all 178 tiles were on the screen. 200 km was not captured.
- **No town names or dots at 55, 80 and 120 km.** The 88 towns are in levels 6 and 7, and *Wide 180
  L12* showed names at those scales. The captures were taken 6-10 s apart, and a 3 km
  capture of Stockholm (210) also lacks all names while a later one (230) has them. So the names are
  probably drawn late, not missing. To be checked by waiting 30 s.
- **Detail** at 120 m, 800 m, 3 km and 8 km in Stockholm, Ronneby (largest tile) and Hemavan:
  complete, no blank areas.
- **Tile corner south of Uppsala** at 120 m, 800 m, 3 km and 8 km: no seam.
- **Routes:** Täby-Uppsala 68.18 km, 48:39 along E4 (the #241 map gave 68.19 km, 48:37). Täby-Gävle
  169.95 km, 1:41:37 along E4, across several tile edges.
- **Search:** a street in Täby was found and shown in the right place. Town search not captured.

### Second check, 2026-12-19

Captures 85 (55 km), 124 (120 km) and 143 (200 km) in `dist/234/national180/device2/`.

- **Complete with all of Sweden, and so all 178 tiles, in view** at 120 and 200 km.
- **Town names and dots are drawn** at all three scales. The first captures were taken too early.
- The choice of names is odd: Varberg, Nybro and Finspång at 120 km, but not Stockholm, Göteborg or
  Malmö. All 88 towns have the same type, so the device chooses. That is #240, not the tile layout.
