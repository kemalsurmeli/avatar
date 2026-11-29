#!/usr/bin/env bash
# Modelleri BİR KEZ indirir. Sonrasında site internet olmadan çalışır.
#
# Kullanım: bash scripts/download_models.sh [seçenekler]
#   --free             Ücretsiz/16 GB GPU profili: FLUX yerine SDXL, Qwen yerine InstructPix2Pix
#   --no-video         Görselden/metinden video modelini (Wan2.2, ~30 GB) indirme
#   --no-image         Metinden görsel ve düzenleme modellerini indirme
#   --with-image-edit  Qwen-Image-Edit (~58 GB; 24 GB+ VRAM, 64 GB RAM)
#   --with-wav2lip | --with-musetalk   Ek dudak senkronizasyonu motorları
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd); M="$ROOT/models"; T="$ROOT/third_party"
mkdir -p "$M/insightface/models" "$T"
python3 -c "import huggingface_hub" 2>/dev/null || pip install -q huggingface_hub
HF="python3 scripts/hf_get.py"

FREE=0; VIDEO=1; IMAGE=1; QWEN=0; WAV2LIP=0; MUSETALK=0
for arg in "$@"; do
  case $arg in
    --free) FREE=1 ;;
    --no-video) VIDEO=0 ;;
    --no-image) IMAGE=0 ;;
    --with-image-edit) QWEN=1 ;;
    --with-wav2lip) WAV2LIP=1 ;;
    --with-musetalk) MUSETALK=1 ;;
    *) echo "Bilinmeyen seçenek: $arg"; exit 1 ;;
  esac
done

echo "== Yüz değiştirme: InsightFace buffalo_l + inswapper_128 + GFPGAN"
if [ ! -f "$M/insightface/models/buffalo_l/det_10g.onnx" ]; then
  curl -sSL -o /tmp/buffalo_l.zip https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip
  unzip -q -o /tmp/buffalo_l.zip -d "$M/insightface/models/buffalo_l"
fi
[ -f "$M/inswapper_128.onnx" ] || $HF ezioruan/inswapper_128.onnx "$M" --include inswapper_128.onnx
[ -f "$M/GFPGANv1.4.pth" ] || curl -sSL -o "$M/GFPGANv1.4.pth" https://github.com/TencentARC/GFPGAN/releases/download/v1.3.0/GFPGANv1.4.pth

echo "== Karakter değiştirme: LivePortrait"
[ -d "$T/LivePortrait" ] || git clone -q --depth 1 https://github.com/KwaiVGI/LivePortrait "$T/LivePortrait"
$HF KwaiVGI/LivePortrait "$T/LivePortrait/pretrained_weights" --exclude "*.git*" "README.md" "docs/*"

echo "== Dudak senkronizasyonu: LatentSync 1.5"
[ -d "$T/LatentSync" ] || git clone -q --depth 1 https://github.com/bytedance/LatentSync "$T/LatentSync"
$HF ByteDance/LatentSync-1.5 "$T/LatentSync/checkpoints" --include "whisper/tiny.pt" "latentsync_unet.pt"

echo "== Metinden ses + ses klonlama: XTTS-v2"
$HF coqui/XTTS-v2 "$M/XTTS-v2"

if [ $IMAGE = 1 ]; then
  if [ $FREE = 1 ]; then
    echo "== Metinden görsel (hafif): SDXL base 1.0 fp16"
    $HF stabilityai/stable-diffusion-xl-base-1.0 "$M/sdxl-base-1.0" \
      --include "model_index.json" "*/config.json" "*/*.txt" "*/*.json" "*/*.fp16.safetensors" "scheduler/*"
    echo "== Tarifle görsel düzenleme (hafif): InstructPix2Pix"
    $HF timbrooks/instruct-pix2pix "$M/instruct-pix2pix" --include "model_index.json" "*/*.json" "*/*.txt" "*/*.safetensors"
  else
    echo "== Metinden görsel: FLUX.1-schnell"
    $HF black-forest-labs/FLUX.1-schnell "$M/FLUX.1-schnell" --exclude "flux1-schnell.safetensors" "ae.safetensors"
  fi
fi
if [ $QWEN = 1 ]; then
  echo "== Tarifle görsel düzenleme: Qwen-Image-Edit"
  $HF Qwen/Qwen-Image-Edit "$M/Qwen-Image-Edit"
fi
if [ $VIDEO = 1 ]; then
  echo "== Görselden/metinden video: Wan2.2-TI2V-5B"
  $HF Wan-AI/Wan2.2-TI2V-5B-Diffusers "$M/Wan2.2-TI2V-5B-Diffusers"
fi
if [ $WAV2LIP = 1 ]; then
  [ -d "$T/Wav2Lip" ] || git clone -q --depth 1 https://github.com/Rudrabha/Wav2Lip "$T/Wav2Lip"
  echo "!! wav2lip_gan.pth dosyasını $T/Wav2Lip/checkpoints/ altına elle koyun (resmi depodaki bağlantı)."
fi
if [ $MUSETALK = 1 ]; then
  [ -d "$T/MuseTalk" ] || git clone -q --depth 1 https://github.com/TMElyralab/MuseTalk "$T/MuseTalk"
  (cd "$T/MuseTalk" && bash download_weights.sh)
fi
echo "Bitti."
