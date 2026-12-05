# Garmin map IDs

Each map family installed on a Garmin needs its own family ID and a separate
range of tile IDs. Keep the production assignments in
[`products.py`](../src/allemanskartan/products.py).

| Map | Family ID | Tile numbering starts at |
|---|---:|---:|
| Allemanskartan | 5750 | 57500001 |
| Allemanskartan Skoter | 5751 | 57510001 |
| Allemanskartan (dev) | 5752 | 57520001 |
| Allemanskartan Skoter (dev) | 5753 | 57530001 |
| OSM Skoterkomplement | 5754 | 57540001 |
| OSM Skoterkomplement (dev) | 5756 | 57560001 |

Regional builds of the same product share its IDs. Install only one build of each product at a
time. The region files of an offline-map layout (`build --layout`) are the exception: they are
tiles of one Sweden build, numbered 57500001–57500514 across the regions, so any of them can be
installed together, but not with a Sweden file, which uses the same numbers. The development
outputs use separate IDs and can coexist with their production equivalents.

## v0.1 candidate check

The Sweden build from `1140add` has 403 base tiles (57500001–57500403) and one
snowmobile overlay tile (57510001). The two files have distinct families and
tile IDs. Their IDs were compared with the maps already on the device: the TopoActive map
(family 13545), the geo-POI test map (5772), and the Garmin basemap and time-zone map. Only
the family and tile IDs in the file headers were read; no map content of other maps was
decoded.
No tile or reported family IDs overlapped. The basemap and time-zone map had
readable tile directories and did not expose family IDs in MPS metadata.

Confirm that both Allemanskartan products are listed and selectable on the Montana before
release. Other third-party map sets require their own compatibility checks.
