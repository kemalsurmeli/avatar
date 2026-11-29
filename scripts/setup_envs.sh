#!/usr/bin/env bash
# LivePortrait / LatentSync / MuseTalk için ayrı Python 3.10 ortamları kurar
# (torch sürüm çakışmalarını önlemek için). third_party/ indirildikten sonra çalıştırın.
set -euo pipefail
cd "$(dirname "$0")/.."
V=${VENVS_DIR:-/venvs}; mkdir -p "$V"
command -v uv >/dev/null || pip install -q uv
for name in LivePortrait LatentSync MuseTalk; do
  repo="third_party/$name"; [ -f "$repo/requirements.txt" ] || continue
  env="$V/$(echo $name | tr A-Z a-z)"
  [ -f "$env/.ok" ] && continue
  echo "== $name ortamı kuruluyor ($env)"
  uv venv -q --python 3.10 "$env"
  # requirements.txt'deki gpu dışı onnxruntime ve opencv-gui çakışmalarını yok say
  VIRTUAL_ENV="$env" uv pip install -q -r "$repo/requirements.txt"
  touch "$env/.ok"
done
