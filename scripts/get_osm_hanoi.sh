#!/usr/bin/env bash
set -euo pipefail
mkdir -p data/osm
cd data/osm
curl -L -o vietnam-latest.osm.pbf https://download.geofabrik.de/asia/vietnam-latest.osm.pbf
cat <<'TXT'
Downloaded Vietnam OSM PBF.
Next step: obtain a verified Hanoi boundary GeoJSON/poly and run osmium extract.
Example:
  osmium extract -p hanoi.poly vietnam-latest.osm.pbf -o hanoi.osm.pbf
Do not use an invented bounding polygon for production extraction.
TXT
