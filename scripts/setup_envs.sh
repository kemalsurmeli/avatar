#!/usr/bin/env bash
# LivePortrait ve LatentSync için ayrı Python ortamları kurar (gereksinim dosyaları
# third_party/ indirildikten sonra çalıştırın; Docker'da ilk açılışta da çalıştırılabilir).
set -euo pipefail
cd "$(dirname "$0")/.."
V=${VENVS_DIR:-/venvs}; mkdir -p "$V"
for name in LivePortrait LatentSync MuseTalk; do
  repo="third_party/$name"; [ -f "$repo/requirements.txt" ] || continue
  env="$V/$(echo $name | tr A-Z a-z)"
  [ -x "$env/bin/python" ] || python3 -m venv "$env"
  "$env/bin/pip" install -q -r "$repo/requirements.txt"
done
