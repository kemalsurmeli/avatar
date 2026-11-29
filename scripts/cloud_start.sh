#!/usr/bin/env bash
# Colab / Kaggle ücretsiz GPU'da siteyi kurar, başlatır ve telefondan açılabilen geçici bir
# https adresi verir (Cloudflare hızlı tüneli, hesap gerekmez).
#
# Ortam değişkenleri:
#   AVS_CLOUD_VIDEO=1      Görselden/metinden video modelini de kur (Kaggle'da önerilir; ~25 GB, ~29 GB RAM ister)
#   AVS_CLOUD_DIR=...      Modellerin konacağı klasör (Kaggle: /tmp/avs, Colab: /content)
#   AVS_ACCESS_TOKEN=...   Boşsa rastgele üretilir
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
DIR=${AVS_CLOUD_DIR:-$ROOT}
mkdir -p "$DIR/models" "$DIR/third_party" "$DIR/data" "$DIR/.venvs"
[ "$DIR" != "$ROOT" ] && for d in models third_party; do [ -e "$ROOT/$d" ] || ln -s "$DIR/$d" "$ROOT/$d"; done

say() { echo; echo "=================== $* ==================="; }

nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || { echo "!! GPU bulunamadı. Çalışma zamanını GPU olarak değiştirin."; exit 1; }

say "1/5 Python paketleri"
pip install -q -r requirements-cloud.txt 2>&1 | grep -v "^ERROR: pip's dependency resolver" || true

say "2/5 Modeller indiriliyor (ilk seferde 10-25 dk)"
ARGS="--free"
[ "${AVS_CLOUD_VIDEO:-0}" = "1" ] || ARGS="$ARGS --no-video"
bash scripts/download_models.sh $ARGS

say "3/5 Karakter ve dudak senkronizasyonu ortamları (ilk seferde ~5-10 dk)"
VENVS_DIR="$DIR/.venvs" bash scripts/setup_envs.sh

say "4/5 Site başlatılıyor"
export AVS_ROOT="$ROOT" AVS_DATA_DIR="$DIR/data" AVS_MOCK=auto AVS_DTYPE=float16 \
       AVS_T2I_MODEL=sdxl AVS_EDIT_MODEL=pix2pix AVS_VIDEO_LONG_SIDE=832 AVS_VIDEO_STEPS=25 \
       AVS_LOW_MEMORY=1 AVS_OUTPUT_TTL_HOURS=6 COQUI_TOS_AGREED=1 \
       AVS_LIVEPORTRAIT_PYTHON="$DIR/.venvs/liveportrait/bin/python" \
       AVS_LATENTSYNC_PYTHON="$DIR/.venvs/latentsync/bin/python"
export AVS_ACCESS_TOKEN=${AVS_ACCESS_TOKEN:-$(python3 -c "import secrets;print(secrets.token_urlsafe(9))")}
pkill -f "uvicorn backend.app.main:app" 2>/dev/null || true
nohup python3 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 > "$DIR/data/server.log" 2>&1 &
for i in $(seq 1 60); do curl -sf http://127.0.0.1:8000/api/info >/dev/null && break; sleep 2; done
curl -sf http://127.0.0.1:8000/api/info >/dev/null || { tail -50 "$DIR/data/server.log"; exit 1; }

say "5/5 Geçici https adresi açılıyor"
[ -x "$DIR/cloudflared" ] || curl -sSL -o "$DIR/cloudflared" \
  https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 && chmod +x "$DIR/cloudflared"
pkill -f "cloudflared tunnel" 2>/dev/null || true
nohup "$DIR/cloudflared" tunnel --no-autoupdate --url http://127.0.0.1:8000 > "$DIR/data/tunnel.log" 2>&1 &
URL=""
for i in $(seq 1 45); do
  URL=$(grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" "$DIR/data/tunnel.log" | head -1 || true)
  [ -n "$URL" ] && break; sleep 2
done
[ -n "$URL" ] || { tail -30 "$DIR/data/tunnel.log"; echo "!! Tünel açılamadı."; exit 1; }
echo "$URL" > "$DIR/data/url.txt"; echo "$AVS_ACCESS_TOKEN" > "$DIR/data/token.txt"

echo
echo "############################################################"
echo "  Site hazır. Telefon, tablet ya da bilgisayardan açın:"
echo
echo "     $URL"
echo
echo "  Şifre: $AVS_ACCESS_TOKEN"
echo "############################################################"
echo "Bu adres, not defteri açık kaldığı sürece çalışır."
