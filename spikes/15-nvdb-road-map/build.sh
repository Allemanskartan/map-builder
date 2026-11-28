#!/bin/sh
# SPIKE #105: compile an NVDB road-network PBF into a transparent, routable test map.
# Usage: spikes/15-nvdb-road-map/build.sh <in.osm.pbf> <out dir> [family id] [name]
set -e
here=$(dirname "$0")
in=$1; out=$2; fam=${3:-5762}; name=${4:-NVDB vagnat test}
java=${LM_GARMIN_JAVA:-/opt/homebrew/opt/openjdk/bin/java}
rm -rf "$out"; mkdir -p "$out"
cp "$in" "$out/${fam}0001.osm.pbf"
"$java" -Xmx2g -jar tools/mkgmap-r4924/mkgmap.jar --output-dir="$out" \
  --style-file="$here/style" --family-id="$fam" --product-id=1 \
  --family-name="$name" --series-name="$name" --description="$name" \
  --copyright-message="Trafikverket (NVDB)" --unicode --lower-case \
  --country-name=Sverige --country-abbr=SWE --gmapsupp \
  --transparent --draw-priority=30 \
  --index --route --drive-on=right --report-routing-islands \
  "$out/${fam}0001.osm.pbf" > "$out/mkgmap.log" 2>&1
grep -iE "error|severe|exception" "$out/mkgmap.log" | head -5 || true
ls -l "$out/gmapsupp.img"
