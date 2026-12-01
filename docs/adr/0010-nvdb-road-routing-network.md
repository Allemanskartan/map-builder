# 0010 – NVDB as the road routing network in the Topografi 50 map

Status: **Accepted** · 2026-11-28 (#105; #112, #113, #114) · partly supersedes
[0009](0009-no-car-routing-on-topografi-50.md)

## Context
ADR-0009 closed the Topografi 50 map to cars. Car routing on Topografi 50 geometry was a
no-go because that geometry has no one-way streets or turn restrictions, and it has false
junctions at grade-separated crossings. The target picture was set instead: NVDB as the
routing network on roads for every mode, and Topografi 50 off road, joined to NVDB where the
two meet. It was open whether that meant one map or two.

## Options
1. **A separate routable NVDB road map** loaded next to the Topografi 50 map.
2. **One map:** Topografi 50 as the picture, with NVDB's own network as the road routing
   network inside it. Topografi 50 paths and trails are joined to that network, and
   Topografi 50 roads are drawn but not routed.

## Decision
**Option 2.** The `topo50` map holds the NVDB road network, theme `nvdb_vagnat`
(`nvdb_network.py`, `roadnet.py`). Its ways are routable, nearly invisible lines, at
resolution 24 only:

| Garmin type | Network | Access |
|---|---|---|
| 0x13 | car network | everyone; motorways and motortrafikleder not for walking or cycling |
| 0x12 | cycle network | walking and cycling |
| 0x12 | footway network | walking only |

The ways keep NVDB's direction of travel, turn restrictions, speed class (from the speed
limit) and road class (from motorway status and functional road class). They also carry
names with municipality and county, so the address search works on them.

Topografi 50 paths and trails are joined to the network (`network.py`):

- a crossing gets a shared node, except at an NVDB bridge, underpass or tunnel;
- a loose path end within 25 m of an NVDB way gets a connector.

A Topografi 50 road that NVDB covers is drawn as before but not routed (`lm:route=no`). The
same goes for a cycle or park path that runs along NVDB's cycle and foot networks. Roads
NVDB does not have stay routable for walking and cycling.

What still holds from ADR-0009: no car routing on Topografi 50 geometry. Without NVDB, or
where NVDB does not reach, Topografi 50 roads stay closed to cars.

## Evidence
Device tests on the Montana 700, Täby, 2026-11-28 (#105):

- **Option 1 fails.** With a separate NVDB map next to the Topografi 50 map, the device
  routed only on the Topografi 50 map wherever both existed, even in the car profile. NVDB
  was used only where it was alone. A route from a street onto a path stayed in one map.
  TopoActive would compete the same way.
- **NVDB alone routes correctly:**
  - the right roundabout laps and on-ramps;
  - a detour round a one-way street;
  - all banned turns avoided.

  mkgmap drops a turn restriction whose type does not match the turn angle, so the type
  comes from the geometry.
- **The merged map (option 2) passes:**
  - car routes C1–C5 are legal and take E18 with the right ramps;
  - test routes T1–T3 avoid every banned turn;
  - W1 walks from Täby C along streets onto the forest paths in one route;
  - the NVDB lines are not visible, and street names are not doubled.

Measurements (#116, #112, #113):

- **NVDB covers almost every Topografi 50 road.** Täby has 0 km without an NVDB road within
  15 m, Storuman 2.8 of 4 477 km. The rule leaves 3 km of fallback roads in Täby and 14 km
  in Storuman's bbox.
- **NVDB doubles the cycle and park paths.** 95 % of Topografi 50 cycle paths in Täby lie
  along NVDB's cycle and foot networks, and 96 % of park paths. Other path types lie along
  them at most 9 %.
- **Bridges matter for joins.** 5 % of path × NVDB crossings in Täby lie on a bridge, an
  underpass or in a tunnel.
- **Sweden:**

  | | |
  |---|---|
  | Extract | 2.3 GB, 3 min 53 s |
  | Road network | 3.65 M ways, 650 619 km car network |
  | Conversion | 4.7 min, 6.1 GB peak memory |

  Stockholms län read from its FileGDB and from its GeoPackage gives identical ways.

## Consequences
- **Car routing returns, on NVDB's network only.** Walking and cycling in towns route on
  NVDB's cycle paths and sidewalks; off road they route on Topografi 50.
- **The kommunikation theme and the NVDB network are converted in one job.** The join nodes
  are in `kommunikation.osm.pbf`, and the NVDB ways in `nvdb_vagnat.osm.pbf` refer to them.
  splitter reads the theme files as one data set.
- **The address search moves to the NVDB streets.** Topografi 50 streets that NVDB replaces
  are no longer roads in the NET data.
- **A build without `--nvdb-dir`** or with an extract made before #112 gives the v0.5 map:
  routing for walking and cycling, no cars. `build` warns when the extract has no network.
- **Memory for the Sweden build.** The kommunikation theme with the NVDB network is the
  biggest conversion job. The v0.6 Sweden build peaks at 6.9 GB (convert 6.0 GB) and fits on
  a 16 GB machine; if it ever does not, the network can be read in tiles that share NVDB node
  ids (#120).
- **Device check (#115, #120).** Route choice with speed classes from speed limits is
  sensible on the Sweden map (E4 Stockholm–Uppsala, E12, long routes stay on the highest road
  classes). `gångfart` gives no speed class and keeps the road-class default, with sensible
  routes; NVDB has no `varierande` value. The Sweden map is 2.49 GB and takes 18.5 min to
  copy to the Montana.
- **Turn restrictions follow NVDB's direction of travel (#127).** v0.6 kept 1 178 of
  2 043 written turn bans (58 %). Two matching errors lost or misplaced them:
  - a way that only touched the ban's range at its end could be taken as the from or to
    way. On a sequence that runs on past the junction, such as one carriageway of a
    divided road, that is the piece beyond the junction, and mkgmap then drops the ban
    ("from way is wrong direction in oneway");
  - where two links meet at both ends, the via node was a guess.

  Since #127 the extract keeps NVDB's `FROM_DIRECTION`/`TO_DIRECTION`. The from way must
  end, and the to way start, where NVDB's travel ends and starts, and a U-turn ban on one
  link is kept. The v0.7 Sweden build keeps 1 747 of 2 042 (86 %). The 295 that mkgmap
  still drops are bans whose direction of travel NVDB's own one-way data already forbids:
  NVDB records both the sign and the one-way street. 66 bans are not matched; most lie on
  links outside the car network or on a range without car-network pieces. The build report
  lists the dropped restrictions by mkgmap's reason (`restrictions_ignored`).
- **Car guidance from more NVDB layers (#140–#143, drive of 2026-12-01).** The device
  routed a car over a bus street (Stora vägen, Upplands Väsby), drew roundabouts as loops,
  and said "Continue to Väg" on unnamed roads such as E18. The extract now also reads:
  - traffic bans (`ForbudTrafik`): a permanent ban on all vehicles or all motor vehicles
    in both directions closes the way to them (`lm:stangd`); exceptions such as buses or
    taxis do not concern cars. A ban on all vehicles in one direction is a one-way street.
    Bans on through traffic only, time-limited bans and bans on heavy trucks do not close
    the way;
  - pedestrian streets and walking-pace zones (`Gagata`, `Gangfartsomrade`), roads banned
    to through traffic, and the speed value *gångfart*: 5 km/h, the lowest speed class.
    They stay open, because a car may cross a pedestrian street and drive to an address
    on it; with the lowest class the device uses them near the destination only.
    `mkgmap:throughroute=no` would fit pedestrian streets better, but mkgmap applies it to
    every vehicle class, walking included;
  - roundabouts (`Cirkulationsplats`) as `junction=roundabout` and Garmin's roundabout type
    0x0c. The flag alone gave a row of right turns; with the type the device says "take
    the 2nd exit" (checked on the Montana);
  - road numbers (`Vagnummer`, host numbers): they name a way without a street name, and a
    motorway or motortrafikled even with one, so E18 keeps one name through its
    interchanges. Ramps (link role `Gren`) carry their road's number in NVDB too; named
    "E18" as well, they gave "Keep left on E18" at every exit, so they keep their street
    name or none, and get Garmin's ramp type 0x09 like in mkgmap's default style. Without
    the type about half of those prompts stayed, where a ramp leaves the motorway.

  Garmin's motorway and ramp types, which would give "take the exit" instructions, are not
  used: the NVDB ways share one invisible type so they do not clash with the drawn
  Topografi 50 roads.
