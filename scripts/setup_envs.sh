#!/usr/bin/env bash
# LivePortrait / LatentSync / MuseTalk için ayrı Python ortamları kurar (sürüm çakışmalarını önlemek için).
# third_party/ indirildikten sonra çalıştırın.
#
#   AVS_SHARE_TORCH=1  Sistemdeki torch'u kullan (Colab/Kaggle): her ortama ayrıca ~5 GB torch+CUDA
#                      kurulmaz, disk ve süre tasarrufu sağlar.
set -uo pipefail
cd "$(dirname "$0")/.."
V=${VENVS_DIR:-/venvs}; mkdir -p "$V"
command -v uv >/dev/null || pip install -q uv
export UV_CACHE_DIR=${UV_CACHE_DIR:-$V/.uv-cache}
for name in LivePortrait LatentSync MuseTalk; do
  repo="third_party/$name"; [ -f "$repo/requirements.txt" ] || continue
  env="$V/$(echo "$name" | tr A-Z a-z)"
  [ -f "$env/.ok" ] && continue
  echo "== $name ortamı kuruluyor ($env)"
  req="$repo/requirements.txt"
  if [ "${AVS_SHARE_TORCH:-0}" = "1" ]; then
    uv venv -q --allow-existing --system-site-packages --python "$(command -v python3)" "$env"
    req="$V/$name.requirements.txt"
    grep -viE '^\s*(torch|torchvision|torchaudio|xformers|triton|--extra-index-url|--index-url)\b' "$repo/requirements.txt" > "$req"
  else
    uv venv -q --allow-existing --python 3.10 "$env"
  fi
  if VIRTUAL_ENV="$env" uv pip install -q -r "$req"; then
    touch "$env/.ok"
  else
    echo "!! $name ortamı kurulamadı; bu özellik MOCK modunda çalışır."
  fi
done
uv cache clean -q 2>/dev/null || true
