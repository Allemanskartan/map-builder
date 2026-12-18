# Routing regressions per delivery (#222)

Run after building both graphs from one national conversion and verifying the
[delivery inventory](delivery.md). The reference reader works offline.

```sh
uv run python -m allemanskartan.route_check dist/web-refresh/web > dist/web-refresh/routes.json
```

Keep the report with the local delivery. Exit 0 means all 23 cases passed.
Exit 1 with a complete report means review every row with `passed: false`.
A missing or incomplete report means the check did not run to completion.
The reader compares NVDB dates and records SHA-256 for the car graph and
geometry, and the foot index containing the individual block hashes. Matching
dates alone cannot establish that the extracts are the same.

All pairs must be reachable. A missing route gives `actual_m: null`.
Distances are between nearest graph nodes. Walk and bike minimize distance
and allow ±5%. Cars minimize travel time and measure the resulting simplified
geometry, including bends, with ±10% to allow for changes in snapping and
choice of fast roads. These initial review thresholds catch both known
regressions below. Inspect changed endpoints, road access and source data
before changing a baseline. Update the cases in `route_check.py` in review.

## Coverage

- Walk and bike use the eight [reference routes](benchmarks/2026-12-13-foot-v1.md)
  from Täby, Uppsala, Hemavan and Stockholm. Stockholm–Uppsala must use arcs
  from multiple blocks in each mode. Walkers ignore turn bans.
- Cars cover Täby–Näsbypark (road endpoints), Uppsala–Ultuna, Stockholm–Uppsala,
  E12 over Syterbäcken, Hagbyvägen and Sandavägen in both directions for the
  last two, plus [R1–R4](device-testing.md)
  across the areas of Garmin regions 03, 05 and 06. Only a device test can
  verify the handoff between installed IMG files.
- Danderyd T1 and T3 use nodes either side of the junction. The old GPX points
  snap to the same node. Require both the forbidden arc pair and a reachable
  alternative. T2's old approach on Rinkebyvägen now carries
  `lm:stangd=motorfordon`. The open parallel road shares its endpoints.
  Check the open route and require no nearby car geometry within 10 m of
  the old approach point. This tests the effective closure. It cannot prove
  the original turn relation survives conversion.

## Initial check

National car output and walking/cycling graph rebuilt from cached conversion
inputs for the v0.11 series (Topografi 50 LM2026:173692, NVDB sverige8,
2026-11-17). All 23 passed. Running the same command against the archived
v0.10 Sweden output flagged exactly four failures, two per direction pair.

| Road | Current metres | v0.10 metres | Interpretation |
|---|---:|---:|---|
| Hagbyvägen | 319 | 248.5 | Old shortcut through the locked gate |
| Sandavägen | 1,345.9 | 3,313.9 | Old detour around the incorrect access ban |

The absolute lengths differ from Montana measurements because the device
can start partway along a road. These checks cover graph behaviour. Keep
the separate [device tests](device-testing.md) for Garmin and the browser
tests for client routing and instructions.
