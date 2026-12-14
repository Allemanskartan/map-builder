# Architecture decision records

Format: short MADR. Status is one of *Proposed*, *Accepted*, *Superseded*.
Each record gives its decision date and scope.

| # | Decision | Status |
|---|---|---|
| [0001](0001-toolchain-osm-pbf-splitter-mkgmap.md) | Toolchain: GeoPackage → OSM PBF → splitter → mkgmap | Accepted |
| [0002](0002-python-and-java.md) | Python (uv) for our code, Java only for mkgmap/splitter | Accepted |
| [0003](0003-style-independent-intermediate-and-cache.md) | Style-independent `lm:*` tags and staged cache | Accepted |
| [0004](0004-snowmobile-overlay-separate-family.md) | Snowmobile trails as a separate transparent map | Accepted |
| [0005](0005-label-encoding.md) | Label encoding: Unicode (confirmed on the Montana 700) | Accepted |
| [0006](0006-verify-by-decoding-img.md) | Verify the built `.img` by decoding it with mkgmap's reader | Accepted |
| [0007](0007-street-names-from-nvdb.md) | Street names from Trafikverket NVDB | Accepted |
| [0008](0008-topografi-50-2027-structure.md) | Current and 2027.05 Topografi 50 structure side by side | Accepted |
| [0009](0009-no-car-routing-on-topografi-50.md) | No car routing on the Topografi 50 map; NVDB as the road routing network later | Accepted, partly superseded by 0010 |
| [0010](0010-nvdb-road-routing-network.md) | NVDB as the road routing network in the Topografi 50 map | Accepted |
| [0011](0011-configure-on-the-device.md) | Configure the map on the device (activity profiles), not with build variants | Accepted |
| [0012](0012-web-export-targets.md) | Web export targets: vector tiles, terrain tiles and a MapLibre style from `mapping.csv` | Accepted, routing superseded by 0013 |
| [0013](0013-static-map-products.md) | Static products, build dependencies and client responsibilities | Accepted |
