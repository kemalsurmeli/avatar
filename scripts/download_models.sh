#!/usr/bin/env bash
# Modelleri BİR KEZ indirir. Sonrasında site internet olmadan çalışır.
# Her indirmeden önce boş disk kontrol edilir; yer yetmezse o özellik atlanır (kurulum çökmez).
#
# Kullanım: bash scripts/download_models.sh [seçenekler]
#   --free             Ücretsiz/16 GB GPU profili: FLUX yerine SDXL, Qwen yerine InstructPix2Pix
#   --no-swap --no-character --no-lipsync --no-tts --no-image --no-edit --no-video
#                      İlgili özelliğin modellerini indirme
#   --with-image-edit  Qwen-Image-Edit (~58 GB; 24 GB+ VRAM, 64 GB RAM)
#   --with-wav2lip | --with-musetalk   Ek dudak senkronizasyonu motorları
#   --with-flux        --free ile bile FLUX.1-schnell indir (kaliteli görsel ve metinden video ilk karesi)
#   --with-wan14       Wan2.2-I2V-A14B (~120 GB; kaliteli video, 40 GB+ VRAM ve ~90 GB RAM)
set -uo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd); M="${AVS_MODELS_DIR:-$ROOT/models}"; T="${AVS_THIRD_PARTY_DIR:-$ROOT/third_party}"
mkdir -p "$M/insightface/models" "$T"
python3 -c "import huggingface_hub" 2>/dev/null || pip install -q huggingface_hub
HF="python3 scripts/hf_get.py"

FREE=0; SWAP=1; CHAR=1; LIP=1; TTS=1; IMAGE=1; EDIT=1; VIDEO=1; QWEN=0; WAV2LIP=0; MUSETALK=0; FLUX=0; WAN14=0
for arg in "$@"; do
  case $arg in
    --free) FREE=1 ;;
    --no-swap) SWAP=0 ;; --no-character) CHAR=0 ;; --no-lipsync) LIP=0 ;; --no-tts) TTS=0 ;;
    --no-image) IMAGE=0 ;; --no-edit) EDIT=0 ;; --no-video) VIDEO=0 ;;
    --with-image-edit) QWEN=1 ;; --with-wav2lip) WAV2LIP=1 ;; --with-musetalk) MUSETALK=1 ;;
    --with-flux) FLUX=1 ;; --with-wan14) WAN14=1 ;;
    *) echo "Bilinmeyen seçenek: $arg"; exit 1 ;;
  esac
done

SKIPPED=()
free_gb() { df -BG --output=avail "$(readlink -f "$M")" | tail -1 | tr -dc 0-9; }
# need <GB> <ad> : yeterli yer varsa 0 döner, yoksa uyarıp 1 döner
need() {
  local f; f=$(free_gb)
  if [ "${f:-0}" -lt $(( $1 + 3 )) ]; then
    echo "!! '$2' için ~$1 GB gerekiyor, boş yer ${f} GB. ATLANIYOR."
    SKIPPED+=("$2"); return 1
  fi
  echo "== $2 (~$1 GB, boş: ${f} GB) | $(python3 scripts/memtools.py status)"
}
# try <ad> <komut...> : hata olursa kurulumu durdurmadan bildirir; sonra yazılan dosyaların
# sayfa önbelleğini bırakır (düşük RAM'li konteynerlerde birikip OOM'a yol açmasın)
try() {
  local n=$1; shift
  "$@" || { echo "!! '$n' indirilemedi (yukarıdaki hataya bakın)."; SKIPPED+=("$n"); }
  python3 scripts/memtools.py drop "$M"; python3 scripts/memtools.py drop "$T"
}

if [ $SWAP = 1 ] && need 1 "Yüz değiştirme (InsightFace + inswapper + GFPGAN)"; then
  if [ ! -f "$M/insightface/models/buffalo_l/det_10g.onnx" ]; then
    try buffalo_l curl -sSL -o "$M/buffalo_l.zip" https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip
    try buffalo_l unzip -q -o "$M/buffalo_l.zip" -d "$M/insightface/models/buffalo_l"
    unlink "$M/buffalo_l.zip" 2>/dev/null
  fi
  [ -f "$M/inswapper_128.onnx" ] || try inswapper $HF ezioruan/inswapper_128.onnx "$M" --include inswapper_128.onnx
  [ -f "$M/GFPGANv1.4.pth" ] || try GFPGAN curl -sSL -o "$M/GFPGANv1.4.pth" https://github.com/TencentARC/GFPGAN/releases/download/v1.3.0/GFPGANv1.4.pth
fi

if [ $CHAR = 1 ] && need 2 "Karakter değiştirme (LivePortrait)"; then
  [ -d "$T/LivePortrait" ] || try LivePortrait git clone -q --depth 1 https://github.com/KwaiVGI/LivePortrait "$T/LivePortrait"
  try LivePortrait-weights $HF KwaiVGI/LivePortrait "$T/LivePortrait/pretrained_weights" --exclude "*.git*" "README.md" "docs/*"
fi

if [ $LIP = 1 ] && need 6 "Dudak senkronizasyonu (LatentSync 1.5)"; then
  [ -d "$T/LatentSync" ] || try LatentSync git clone -q --depth 1 https://github.com/bytedance/LatentSync "$T/LatentSync"
  try LatentSync-weights $HF ByteDance/LatentSync-1.5 "$T/LatentSync/checkpoints" --include "whisper/tiny.pt" "latentsync_unet.pt"
fi

if [ $TTS = 1 ] && need 3 "Metinden ses + ses klonlama (XTTS-v2)"; then
  try XTTS $HF coqui/XTTS-v2 "$M/XTTS-v2" --exclude "samples/*"
fi

if [ $IMAGE = 1 ]; then
  if [ $FREE = 1 ] && [ $FLUX = 0 ]; then
    need 8 "Metinden görsel (SDXL base 1.0, fp16)" && try SDXL $HF stabilityai/stable-diffusion-xl-base-1.0 "$M/sdxl-base-1.0" \
      --include "model_index.json" "scheduler/*" "*/config.json" "tokenizer*/*" \
      "unet/diffusion_pytorch_model.fp16.safetensors" "vae/diffusion_pytorch_model.fp16.safetensors" \
      "text_encoder/model.fp16.safetensors" "text_encoder_2/model.fp16.safetensors"
  else
    need 34 "Metinden görsel (FLUX.1-schnell)" && try FLUX $HF black-forest-labs/FLUX.1-schnell "$M/FLUX.1-schnell" --exclude "flux1-schnell.safetensors" "ae.safetensors"
  fi
fi
if [ $EDIT = 1 ] && [ $FREE = 1 ]; then
  need 3 "Tarifle görsel düzenleme (InstructPix2Pix, fp16)" && try Pix2Pix $HF timbrooks/instruct-pix2pix "$M/instruct-pix2pix" \
    --include "model_index.json" "scheduler/*" "*/config.json" "tokenizer/*" "feature_extractor/*" "*/*.fp16.safetensors"
  # fp16 dosyaları yoksa tam (fp32) ağırlıkları indir
  if [ -d "$M/instruct-pix2pix" ] && ! ls "$M"/instruct-pix2pix/unet/*.safetensors >/dev/null 2>&1; then
    need 5 "InstructPix2Pix (fp32 ağırlıklar)" && try Pix2Pix $HF timbrooks/instruct-pix2pix "$M/instruct-pix2pix" \
      --include "unet/*.safetensors" "vae/*.safetensors" "text_encoder/*.safetensors"
  fi
fi
if [ $QWEN = 1 ]; then
  need 58 "Tarifle görsel düzenleme (Qwen-Image-Edit)" && try Qwen $HF Qwen/Qwen-Image-Edit "$M/Qwen-Image-Edit"
fi
if [ $VIDEO = 1 ]; then
  need 24 "Görselden/metinden video (Wan2.2-TI2V-5B)" && try Wan $HF Wan-AI/Wan2.2-TI2V-5B-Diffusers "$M/Wan2.2-TI2V-5B-Diffusers"
fi
if [ $WAN14 = 1 ]; then
  need 120 "Kaliteli görselden video (Wan2.2-I2V-A14B)" && try Wan14 $HF Wan-AI/Wan2.2-I2V-A14B-Diffusers "$M/Wan2.2-I2V-A14B-Diffusers"
fi
if [ $IMAGE = 1 ] || [ $VIDEO = 1 ] || [ $WAN14 = 1 ]; then
  # Tarifler Türkçe yazılabilir; görsel/video modelleri İngilizceyi çok daha iyi anlar
  need 1 "Tarif çevirisi (opus-mt-tr-en)" && try Ceviri $HF Helsinki-NLP/opus-mt-tr-en "$M/opus-mt-tr-en" \
    --include "*.json" "*.spm" "vocab*" "pytorch_model.bin" "*.safetensors"
fi
if [ $WAV2LIP = 1 ]; then
  if need 1 "Dudak senkronizasyonu (Wav2Lip GAN)"; then
    [ -d "$T/Wav2Lip" ] || try Wav2Lip git clone -q --depth 1 https://github.com/Rudrabha/Wav2Lip "$T/Wav2Lip"
    [ -d "$T/Wav2Lip" ] && try Wav2Lip-weights python3 scripts/get_wav2lip.py "$T/Wav2Lip"
  fi
fi
if [ $MUSETALK = 1 ]; then
  [ -d "$T/MuseTalk" ] || git clone -q --depth 1 https://github.com/TMElyralab/MuseTalk "$T/MuseTalk"
  (cd "$T/MuseTalk" && bash download_weights.sh)
fi
echo "Bitti. Boş disk: $(free_gb) GB | $(python3 scripts/memtools.py status)"
if [ ${#SKIPPED[@]} -gt 0 ]; then
  echo "!! Kurulamayanlar (bu özellikler MOCK modunda çalışır): ${SKIPPED[*]}"
fi
exit 0
