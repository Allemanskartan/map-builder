# 0009 – No car routing on the Topografi 50 map

Status: **Accepted** · 2026-11-28 (spike #99; follow-ups #104, #105, #109) · partly superseded by
[0010](0010-nvdb-road-routing-network.md): cars route on NVDB's network inside this map

## Context
v0.5 makes the map routable for walking and cycling (#28). Spike #99 asked whether car
routing in the same map is feasible without the project ending in a dead end of complexity.
Topografi 50 has no one-way streets, turn restrictions or speed limits; NVDB (Trafikverket,
CC0) has them. The spike code is on branch `spike/99-car-routing` and is not merged.

## Options
1. **Topografi 50 only (variant A).** Road class as speed, shared nodes. Drives against
   one-way streets; not usable.
2. **Topografi 50 + NVDB matched onto it (variant B).** Direction of travel and speed limits
   from NVDB, matched to Topografi 50 roads by buffer and bearing like the street names
   (ADR-0007).
3. **A separate routable road map built from NVDB's own network,** loaded next to the
   Topografi 50 map.

## Decision
**No-go for car routing in the Topografi 50 map (options 1 and 2).** The map is closed to
cars (#109). Car routing, if it comes, is built on NVDB's own network (option 3), starting
with a spike (#105) whose first step is a set of device tests.

**Target picture:** NVDB is the routing network on roads for every mode – car, and walking
and cycling in towns (cycle paths, sidewalks) – and Topografi 50 is the network off road
(paths, trails, tractor roads for hiking and MTB), joined to the NVDB roads where they meet.
Joining a path end to an NVDB link is a T-junction like those `network.py` already makes,
not attribute matching along whole roads. Snowmobile (and later ATV) stays a separate
overlay. Whether this is one routable map or two depends on the device: a walk from a street
onto a trail must route across, and Garmin may route only within one map's network.

## Evidence
Täby (urban) and Storuman–Tärnaby–Hemavan (E12, rural), seven test routes (C1–C7) as GPX
routes on the Montana 700, three iterations of variant B (B, B2, B3).

Matching (variant B):

| | Täby | Storuman |
|---|---|---|
| NVDB coverage of Topografi 50 car roads | 99.7 % | 96.5 % |
| Speed limit unambiguous | 92 % | 96 % |
| One-way unambiguous | 89 % (≈ 97 % counting split as two-way) | 97 % |

Device results:

| Test | B | B3 |
|---|---|---|
| C1/C2 two-way road between roundabouts, next to a one-way parking street | detour | ✅ |
| C3 against a one-way street | ✅ detour | ✅ |
| C4/C5 Täby C ↔ Arninge via E18 | wrong way up an exit ramp | impossible turns at grade-separated crossings, avoids E18 |
| C6 Storuman → Hemavan | straight line near Tärnaby | ✅ |
| C7 Tärnaby → Joesjö | ✅ | ✅ |

Every fix was another geometric heuristic, each one found by a failing route:

- A divided road drawn as one line gets bans in both directions → "carriageways on both
  sides = two-way".
- That rule broke ramps side by side → the nearest NVDB line wins.
- A parallel parking street 2–5 m away lent its one-way to the main road (C1) → only NVDB
  lines about as near as the nearest NVDB car link count.
- Exact duplicate lines in Topografi 50 broke routing across a tile boundary (C6) → written
  once (a fix for #28 as well).

Problems the approach cannot fix on Topografi 50 geometry:

- **Grade-separated crossings.** Topografi 50 splits both roads at the crossing point, so the
  road under a bridge and the road on it share a node: 5 159 such crossings nationwide
  (#104, which also affects walking and cycling).
- **Turn restrictions.** NVDB describes them as link-to-link sequences; Topografi 50 has no
  links to hang them on.
- **Route choice.** Speed limits alone (mapped to mkgmap speed classes) made the device prefer
  local streets over E18; NVDB's functional road class would have to be matched too.
- **Updates.** NVDB changes daily, Topografi 50 yearly; every delivery needs rematching, and
  errors are silent – a route against the traffic looks plausible on the map.

Cost: about 190 lines for the matching plus 20 lines of wiring, more than the street-name
part, with more rules still needed. Different `oneway` and speed values stop mkgmap from
merging road pieces (Täby + Storuman level-0 roads 11 366 → 14 592).

## Consequences
- The Topografi 50 map is routable for walking and cycling only: roads are closed to cars
  and motorways to everyone (#109). On the device the open roads had given a car route the
  wrong way through a roundabout and up a ramp against the traffic.
- Kept from the spike: duplicate removal (#28) and the grade-separation finding (#104).
  The matching code, the NET1 one-way flag in `ImgDump` and the test-route generator stay on
  `spike/99-car-routing` as material for #105.
- No NVDB layers beyond the street names are extracted (`nvdb extract` unchanged).
