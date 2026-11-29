#!/usr/bin/env bash
# Tüm modelleri BİR KEZ indirir. Sonrasında site internet olmadan çalışır.
# Kullanım: bash scripts/download_models.sh [--with-image-edit] [--with-wav2lip] [--with-musetalk]
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd); M="$ROOT/models"; T="$ROOT/third_party"
mkdir -p "$M/insightface/models" "$T"
command -v huggingface-cli >/dev/null || pip install -q "huggingface_hub[cli]"

echo "== Yüz değiştirme: InsightFace buffalo_l + inswapper_128 + GFPGAN"
if [ ! -d "$M/insightface/models/buffalo_l" ]; then
  curl -L -o /tmp/buffalo_l.zip https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip
  unzip -q -o /tmp/buffalo_l.zip -d "$M/insightface/models/buffalo_l"
fi
[ -f "$M/inswapper_128.onnx" ] || huggingface-cli download ezioruan/inswapper_128.onnx inswapper_128.onnx --local-dir "$M"
[ -f "$M/GFPGANv1.4.pth" ] || curl -L -o "$M/GFPGANv1.4.pth" https://github.com/TencentARC/GFPGAN/releases/download/v1.3.0/GFPGANv1.4.pth

echo "== Karakter değiştirme: LivePortrait"
[ -d "$T/LivePortrait" ] || git clone --depth 1 https://github.com/KwaiVGI/LivePortrait "$T/LivePortrait"
huggingface-cli download KwaiVGI/LivePortrait --local-dir "$T/LivePortrait/pretrained_weights" \
  --exclude "*.git*" "README.md" "docs/*"

echo "== Dudak senkronizasyonu: LatentSync 1.5"
[ -d "$T/LatentSync" ] || git clone --depth 1 https://github.com/bytedance/LatentSync "$T/LatentSync"
huggingface-cli download ByteDance/LatentSync-1.5 whisper/tiny.pt latentsync_unet.pt \
  --local-dir "$T/LatentSync/checkpoints"

echo "== TTS + ses klonlama: XTTS-v2"
huggingface-cli download coqui/XTTS-v2 --local-dir "$M/XTTS-v2"

echo "== Tarifle üretim: FLUX.1-schnell (metinden görsel) + Wan2.2-TI2V-5B (görselden/metinden video)"
huggingface-cli download black-forest-labs/FLUX.1-schnell --local-dir "$M/FLUX.1-schnell" --exclude "flux1-schnell.safetensors" "ae.safetensors"
huggingface-cli download Wan-AI/Wan2.2-TI2V-5B-Diffusers --local-dir "$M/Wan2.2-TI2V-5B-Diffusers"

for arg in "$@"; do
  case $arg in
    --with-wav2lip)
      [ -d "$T/Wav2Lip" ] || git clone --depth 1 https://github.com/Rudrabha/Wav2Lip "$T/Wav2Lip"
      echo "!! wav2lip_gan.pth dosyasını $T/Wav2Lip/checkpoints/ altına elle koyun (resmi depodaki bağlantı)." ;;
    --with-image-edit)
      # ~58 GB; 24 GB+ VRAM ve bol RAM ister
      huggingface-cli download Qwen/Qwen-Image-Edit --local-dir "$M/Qwen-Image-Edit" ;;
    --with-musetalk)
      [ -d "$T/MuseTalk" ] || git clone --depth 1 https://github.com/TMElyralab/MuseTalk "$T/MuseTalk"
      (cd "$T/MuseTalk" && bash download_weights.sh) ;;
  esac
done
echo "Bitti. Artık AVS_MOCK=0 ile çalıştırabilirsiniz."
