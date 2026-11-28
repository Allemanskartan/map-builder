#!/bin/sh
# SPIKE #105 step 2: compile the merged PBF (merge.py) with the merged style (make_style.py).
# Usage: spikes/15-nvdb-road-map/build_merged.sh <merged.osm.pbf named <mapid>.osm.pbf> <style dir> <out dir>
set -e
in=$1; style=$2; out=$3; fam=${4:-5752}; name=${5:-LM Topo50 NVDB (dev)}
java=${LM_GARMIN_JAVA:-/opt/homebrew/opt/openjdk/bin/java}
rm -rf "$out"; mkdir -p "$out"
"$java" -Xmx4g -jar tools/mkgmap-r4924/mkgmap.jar --output-dir="$out" \
  --style-file="$style" --family-id="$fam" --product-id=1 \
  --family-name="$name" --series-name="$name" --description="$name" \
  --copyright-message="Lantmäteriet, Trafikverket (NVDB)" --unicode --lower-case \
  --country-name=Sverige --country-abbr=SWE --allow-reverse-merge --gmapsupp \
  --index --route --drive-on=right --report-routing-islands \
  "$in" "$style/typ/$(basename "$style").txt" > "$out/mkgmap.log" 2>&1
grep -iE "severe|exception|error" "$out/mkgmap.log" | head -5 || true
grep -c "Routing island" "$out/mkgmap.log" || true
ls -l "$out/gmapsupp.img"
