#!/usr/bin/env bash
# Colab / Kaggle ücretsiz GPU'da siteyi kurar, başlatır ve telefondan açılabilen geçici bir
# https adresi verir (Cloudflare hızlı tüneli, hesap gerekmez).
#
# Ortam değişkenleri:
#   AVS_CLOUD_DIR=auto       Modellerin konacağı klasör. auto: RAM diski (tmpfs) olmayan, en çok boş yeri olan yer
#   AVS_CLOUD_FEATURES=...   Kurulacak özellikler, virgülle: swap,character,lipsync,tts,image,edit,video
#                            (varsayılan: video hariç hepsi)
#   AVS_ACCESS_TOKEN=...     Boşsa rastgele üretilir
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
# İlerleme çubukları not defterine binlerce satır basar; tarayıcı arayüzünü kilitleyip oturumu
# düşürebilir. Hepsi kapatılır, yalnızca özet satırlar yazılır.
export HF_HUB_DISABLE_PROGRESS_BARS=1 TQDM_DISABLE=1 PIP_PROGRESS_BAR=off PIP_NO_INPUT=1 \
       GIT_TERMINAL_PROMPT=0 PYTHONUNBUFFERED=1

say() { echo; echo "=================== $* ==================="; }
status() {
  echo "-- disk: $(df -h --output=avail,size "$DIR" | tail -1 | awk '{print $1" boş / "$2}')" \
       " | $(python3 scripts/memtools.py status)"
}

# --- Klasör seçimi: RAM diskine yazmak RAM'i doldurup oturumu sessizce öldürür
pick_dir() {
  local best="" bestfree=0 d t f
  for d in /kaggle/temp /tmp /root /content /kaggle/working "$ROOT"; do
    [ -d "$d" ] && [ -w "$d" ] || continue
    t=$(df --output=fstype "$d" | tail -1 | tr -d ' ')
    [ "$t" = "tmpfs" ] && { echo "   $d: RAM diski, kullanılmıyor" >&2; continue; }
    # Diskte görünüp RAM'den yiyen klasörleri ölçerek ele (yazılan veri belleği artırıyor mu?)
    if python3 scripts/memtools.py ram-backed "$d" >/dev/null 2>&1; then
      echo "   $d: yazılan veri RAM'i dolduruyor, kullanılmıyor" >&2; continue
    fi
    f=$(df -BG --output=avail "$d" | tail -1 | tr -dc 0-9)
    # Kaggle /kaggle/working çıktı alanıdır ve ~20 GB ile sınırlıdır
    [ "$d" = "/kaggle/working" ] && [ "$f" -gt 19 ] && f=19
    echo "   $d: $t, ${f} GB boş" >&2
    [ "$f" -gt "$bestfree" ] && { best=$d; bestfree=$f; }
  done
  [ -n "$best" ] || best=$ROOT
  echo "$best/avs"
}

DIR=${AVS_CLOUD_DIR:-auto}
if [ "$DIR" = "auto" ]; then
  say "Klasör seçiliyor"
  DIR=$(pick_dir)
fi
mkdir -p "$DIR/models" "$DIR/third_party" "$DIR/data" "$DIR/.venvs" || exit 1
for d in models third_party; do
  if [ "$(readlink -f "$ROOT/$d")" != "$(readlink -f "$DIR/$d")" ]; then
    [ -L "$ROOT/$d" ] && unlink "$ROOT/$d"
    [ -e "$ROOT/$d" ] || ln -s "$DIR/$d" "$ROOT/$d"
  fi
done
echo "$DIR" > "$ROOT/.cloud_dir"
# Tüm önbellekler de seçilen diske (ev klasörü RAM'de olabilir)
export HF_HOME="$DIR/.hf" XDG_CACHE_HOME="$DIR/.cache" PIP_NO_CACHE_DIR=1 HF_HUB_DISABLE_XET=1 \
       UV_CACHE_DIR="$DIR/.venvs/.uv-cache" TMPDIR="$DIR/.tmp"
mkdir -p "$HF_HOME" "$XDG_CACHE_HOME" "$TMPDIR"
# Bellek günlüğü (OOM olursa son satırlar sebebi gösterir)
pkill -f "memtools.py watch" 2>/dev/null || true
nohup python3 scripts/memtools.py watch "$DIR/data/memory.log" 5 >/dev/null 2>&1 &
echo "Modeller ve veriler: $DIR"; status

nvidia-smi --query-gpu=name,memory.total --format=csv,noheader || { echo "!! GPU bulunamadı. GPU'lu çalışma zamanı seçin."; exit 1; }

FEATURES=",${AVS_CLOUD_FEATURES:-swap,character,lipsync,tts,image,edit},"
has() { [[ "$FEATURES" == *",$1,"* ]]; }
ARGS="--free"
for f in swap character lipsync tts image edit video; do has $f || ARGS="$ARGS --no-$f"; done
echo "Kurulacak özellikler: ${FEATURES//,/ }"

say "1/5 Python paketleri"
pip install -q -r requirements-cloud.txt 2>&1 | grep -vE "dependency resolver|conflicts|requires|incompatible" || true
pip cache purge -q >/dev/null 2>&1 || true
status

say "2/5 Modeller indiriliyor"
bash scripts/download_models.sh $ARGS
status

say "3/5 Karakter ve dudak senkronizasyonu ortamları"
AVS_SHARE_TORCH=1 VENVS_DIR="$DIR/.venvs" bash scripts/setup_envs.sh
status

say "4/5 Site başlatılıyor"
export AVS_ROOT="$ROOT" AVS_DATA_DIR="$DIR/data" AVS_MOCK=auto AVS_DTYPE=float16 \
       AVS_T2I_MODEL=sdxl AVS_EDIT_MODEL=pix2pix AVS_VIDEO_LONG_SIDE=832 AVS_VIDEO_STEPS=25 \
       AVS_LOW_MEMORY=1 AVS_OUTPUT_TTL_HOURS=6 COQUI_TOS_AGREED=1 HF_HUB_OFFLINE=1 \
       AVS_LIVEPORTRAIT_PYTHON="$DIR/.venvs/liveportrait/bin/python" \
       AVS_LATENTSYNC_PYTHON="$DIR/.venvs/latentsync/bin/python"
export AVS_ACCESS_TOKEN=${AVS_ACCESS_TOKEN:-$(python3 -c "import secrets;print(secrets.token_urlsafe(9))")}
pkill -f "uvicorn backend.app.main:app" 2>/dev/null || true
nohup python3 -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 > "$DIR/data/server.log" 2>&1 &
for i in $(seq 1 60); do curl -sf http://127.0.0.1:8000/api/info >/dev/null && break; sleep 2; done
curl -sf http://127.0.0.1:8000/api/info >/dev/null || { echo "!! Site başlamadı:"; tail -50 "$DIR/data/server.log"; exit 1; }

say "5/5 Geçici https adresi açılıyor"
if [ ! -x "$DIR/cloudflared" ]; then
  curl -sSL -o "$DIR/cloudflared" https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64
  chmod +x "$DIR/cloudflared"
fi
pkill -f "cloudflared tunnel" 2>/dev/null || true
nohup "$DIR/cloudflared" tunnel --no-autoupdate --url http://127.0.0.1:8000 > "$DIR/data/tunnel.log" 2>&1 &
URL=""
for i in $(seq 1 45); do
  URL=$(grep -oE "https://[a-z0-9-]+\.trycloudflare\.com" "$DIR/data/tunnel.log" | head -1 || true)
  [ -n "$URL" ] && break; sleep 2
done
[ -n "$URL" ] || { tail -30 "$DIR/data/tunnel.log"; echo "!! Tünel açılamadı."; exit 1; }
echo "$URL" > "$DIR/data/url.txt"; echo "$AVS_ACCESS_TOKEN" > "$DIR/data/token.txt"
echo "$DIR" > "$ROOT/.cloud_dir"
[ -d /kaggle/working ] && printf "Adres: %s\nŞifre: %s\n" "$URL" "$AVS_ACCESS_TOKEN" > /kaggle/working/ADRES.txt
status

echo
echo "############################################################"
echo "  Site hazır. Telefon, tablet ya da bilgisayardan açın:"
echo
echo "     $URL"
echo
echo "  Şifre: $AVS_ACCESS_TOKEN"
echo "############################################################"
echo "Bu adres, not defteri açık kaldığı sürece çalışır."
