# Inventory and compare completed deliveries

Run locally after the [data refresh](data-refresh.md). Keep a separate output
directory per build invocation. A later invocation in the same directory
overwrites build-report.json. A report covers only the products of that invocation.
Use the same code, inputs, region and NVDB extract for both builds.

```sh
# Capture the full SHA before building from a clean checkout.
revision=$(git rev-parse HEAD)
# Example for LM2026:173692. Replace both values for a new delivery.
uv run allemanskartan delivery create dist/current \
  garmin/build-report.json site/build-report.json \
  --revision "$revision" --delivery LM2026:173692 --topografi50 2026-10-16
uv run allemanskartan delivery verify dist/current
uv run allemanskartan delivery compare dist/accepted/delivery.json dist/current/delivery.json
```

With the folders of the [data refresh](data-refresh.md), the root is `dist`:

```sh
uv run allemanskartan delivery create dist \
  sweden-refresh/build-report.json web-refresh/build-report.json \
  --revision "$revision" --delivery LM2026:190207 --topografi50 2026-12-18
uv run allemanskartan delivery verify dist
```

This writes `dist/delivery.json`. Copy it to the folder of the accepted build before the next one.

The root holds delivery.json and the two subdirectories in both examples.
Reports and product files are relative to that root. For a single build,
give its output directory as root and just build-report.json. Creation
atomically replaces delivery.json after all supplied reports have been read.
Keep the accepted copy separately. The command never publishes or deletes data.

## Contract v1

The JSON contains the builder version, operator-supplied commit and Topografi 50
delivery ID and data date, NVDB dates from the report, region IDs and bounding
boxes, development mode, tool versions, products and numeric metrics. Inputs
declared by the operator are not independently authenticated. A conflict with
source dates in product metadata, duplicate product, inconsistent common build
metrics or reported missing columns stops creation. Record other source
deliveries such as the terrain grid and overview products in the release log.

For each product, format is the index version, MapLibre style version,
PMTiles version or garmin-img. Each file has a relative path, byte count and
lowercase SHA-256. The style report retains `file` for the day style. Optional `night`
points to the paint patch relative to the report. Inventory both sprite densities
(JSON and PNG) for each declared style. Older day-only reports still cover five
files. Include the search pack and all referenced files. The car graph report
counts every binary in the graph index, excluding the index itself. Product totals include metadata. Use the existing offline manifest,
search and graph indices for their individual client contracts.

Creation checks references, available declared sizes and existing hashes.
Verify re-reads recorded files, counts and hashes. These checks cover only
reported products. Neither command establishes that the expected product set
was requested or that an IMG or a route works. Run the independent IMG,
graph and device checks and keep the manifest outside public release assets.

## Comparison

Compare the same region and mode. Product and format changes, missing or new
metrics, any change from zero and absolute relative changes above 5% trigger
review. Override with `--percent 0` when repeating a build with identical inputs and
the same tool version. Moving from 0.12.0 to 1.0.0rc1 added two bytes to the
version string in the offline manifest, enough to flag `offline.bytes` at zero
tolerance. The 5%
default is a triage choice, not a cartographic tolerance. Compare returns 0
for no findings, 1 for review, 2 for invalid input or incompatible coverage.
It compares metadata only. Verify each delivery separately before comparing.

Metrics include output sizes and counts, individual region sizes, addressed
tiles, converted features, NVDB network statistics, Garmin routing islands,
search categories and graph counts where available. Hashes identify files
within a build. A copied file must match its own manifest. Across Garmin
builds, timestamps and parallel mkgmap compilation can change IMG hashes.
In #224 the trial and RC differed in object ordering on 37 of 178 sheets.
Compare sheet IDs, sizes, per-level counts from `verify`, object classes
and route probes. Investigate unexplained differences even if counts match.

## NVDB corrections

Each conversion with an NVDB road network records `detail.road_network.nvdb_corrections`
in the build report. The inventory carries these entries under
`nvdb_corrections[region][id]`. Each stable ID identifies one rule across deliveries.
Keep the ID when updating its match criteria. The issue links back to the reason
for the correction. Counts refer to distinct extent rows after deduplication
across extracts, before road splitting and clipping.

| Status | Meaning |
|---|---|
| `matched` | The rule removed the indicated number of rows. |
| `unmatched` | The sequence was present but no row matched the rule. |
| `sequence_absent` | No link for the sequence was selected in the conversion bounding box. |

Compare flags every change per ID, including counts, even with `--percent 100`.
It also flags rules added or removed. An older delivery without this field
has no observations and displays as `not reported`. When two reports cover
the same conversion, their observations must agree. Never add regional
counts together as bounding boxes may overlap.
