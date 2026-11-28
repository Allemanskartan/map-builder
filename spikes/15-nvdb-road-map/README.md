# S15 – NVDB road network on the Montana (issue #105, step 1)

Throw-away spike, not production code.

- `nvdb_osm.py` – NVDB county GeoPackage → OSM PBF for one municipality (default Täby):
  links and nodes from NVDB's own topology (`Net_VAG_Link`, read with sqlite because pyogrio
  cannot open the Z/M geometry), ways split where an attribute changes, direction of travel,
  speed limits, functional road class, motorways, street names, and turn bans as
  `type=restriction` relations whose type comes from the turn angle (mkgmap drops a
  restriction whose type does not match the angle).
- `style/` + `build.sh` – a transparent, routable mkgmap map without TYP (family 5762).
- `routes.py` – GPX test routes: C1–C5 (from #99), T1–T3 (turn bans), W1 (street → path).
- Step 2, the merged map: `merge.py` joins a Topografi 50 tile PBF from the build (stage
  `split`) with the NVDB PBF – NVDB ways become the road routing network, Topografi 50 paths
  stay routable and get a shared node where they cross an NVDB line and a connector where
  an end is within 25 m of one. `make_style.py` writes a style from `styles/topo50` with
  Topografi 50 roads as plain lines and NVDB on nearly invisible routable types (0x12, 0x13);
  `build_merged.sh` compiles it as the dev map (family 5752).

Results (Montana 700, 2026-11-28) are on issue #105: the device routes on one map per area,
so roads and paths must be in one routable map; on the NVDB map alone one-way streets, ramps,
roundabouts and turn bans are respected; the merged Täby map routes cars on NVDB and walks
from street onto path in one route, with the NVDB lines invisible.
