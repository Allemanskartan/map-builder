# Nationwide wide-view test on Montana 700 (#234)

## Evidence and question

The Green national map uses 514 Garmin tiles, with overview geometry at
resolution 16 in the same tiles as navigation. At 25 km the Enköping view
rendered (213). At 50 km, parts stayed blank after waiting (244) and after
a pan (259). In the latter view even Eskilstuna disappeared. The two captures
are 16 seconds apart. Earlier Hemavan captures also had gaps. The driving
test from Täby C to Uppsala C followed 265 and E4 (68.19 km, 48:37).

The blank edges align with the production layout. For example, in 244 the
step from x ≈ 145 to 183 and then 211 fits the longitude edges at 15.644531,
16.303711 and 16.787109 degrees. The shape is consistent with drawing up
to tile 57500234 and then, after panning, up to 57500216 in the new view.
Those are IDs, not capacities. Candidate causes include a visible tile or
subdivision budget, total work per draw and interaction with other maps.
The experiment does not assume a documented firmware limit.

## Design

The [mkgmap option reference](https://www.mkgmap.org.uk/doc/options)
and pinned r4924 help distinguish the following mechanisms.

- `--overview-levels` adds levels to the generated overview map. It does
  not establish a device-side switch between two tile layouts. Instead,
  compile an independent device IMG with its own family and tile numbers.
- `--levels` and style resolution ranges determine which objects are
  encoded. Both test maps have levels 0:24, 1:18 and 2:16, with drawing
  rules at 16 only. The firmware chooses when to display them.
- Use `--transparent` and priority 28 above the base (25). This permits
  an overlap test without an opaque background covering the detail map.
  It cannot force the receiver to stop reading detail tiles. Blank land
  may show the device background. Judge coverage by roads, lakes and forest.
- `--gmapsupp` can package compiled tiles. Packaging alone does not reduce
  tile count. Keep separate files for independent Map Manager switches.
  Neither test build requests routing, DEM or an index. Point labels may
  still be discoverable. Test for duplicate labels with both maps enabled.

## Reproduce

Use the same unpacked national data as the Garmin build. Use a fresh output
directory. No generated map data belongs in git.

```sh
uv run python spikes/standalone234.py --topo50 "$T50" --topo250 "$T250" \
  --topo1m "$T1M" --out dist/wide234
```

Both products share the same two input PBFs, Green selection, pens and 88
towns. For compactness they use Topografi 1M also for sea, national parks,
the national border and Arctic Circle. These differ from the main map.
The large tiles use the exact integer bounds of the 12 offline regions.
The control retains the original 514 rectangles. The two footprints match.
Clipping and simplification produce different feature counts at tile seams.

| Device name | Family | Decoded tiles | Bytes | Road pieces | Lake pieces | Forest pieces |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AK234 Wide 12 | 5831 | 12 | 293376 | 792 | 476 | 1036 |
| AK234 Wide 514 | 5832 | 514 | 7266304 | 1238 | 659 | 1382 |

Both decoded without features outside level 2 or routable lines. Splitter
reported large relations crossing many tiles. Inspect coastlines and seams
on the device. Successful decoding alone does not prove complete display.

## Device matrix

Use north up, unchanged detail, no other optional maps or overlays. Centre
near Enköping. At 50 km wait 30 seconds, capture, pan north and capture
again after 15 seconds. Repeat with the same initial centre.

1. Wide 12 only.
2. Wide 514 only.
3. National Allemanskartan and Wide 12 together, Wide 514 disabled.
   Also capture 8 km to verify that detail remains visible.

If 12 works and 514 fails, prioritize reducing active tile count. If both
work separately, isolate the cost of the national product. If 12 works only
alone, try a detail build ending at resolution 18 and recheck overlap.
If both fail alone, check transparent map visibility and the level selection
before changing the production layout. No production change until tested.
