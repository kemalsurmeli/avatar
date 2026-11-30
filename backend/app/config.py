"""Tüm ayarlar ortam değişkenlerinden okunur. Hiçbir ayar dış servise bağlanmaz."""
import os
from pathlib import Path

ROOT = Path(os.getenv("AVS_ROOT", Path(__file__).resolve().parents[2]))
DATA_DIR = Path(os.getenv("AVS_DATA_DIR", ROOT / "data"))
MODELS_DIR = Path(os.getenv("AVS_MODELS_DIR", ROOT / "models"))
THIRD_PARTY_DIR = Path(os.getenv("AVS_THIRD_PARTY_DIR", ROOT / "third_party"))

UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "outputs"
WORK_DIR = Path(os.getenv("AVS_WORK_DIR", DATA_DIR / "work"))  # geçici dosyalar (Modal: yerel disk)
DB_PATH = DATA_DIR / "jobs.sqlite3"
AUDIT_LOG = DATA_DIR / "audit.log"

MAX_SECONDS = float(os.getenv("AVS_MAX_SECONDS", "20"))
MAX_UPLOAD_MB = int(os.getenv("AVS_MAX_UPLOAD_MB", "200"))
OUTPUT_FPS = int(os.getenv("AVS_OUTPUT_FPS", "25"))
OUTPUT_TTL_HOURS = float(os.getenv("AVS_OUTPUT_TTL_HOURS", "24"))
WATERMARK_TEXT = os.getenv("AVS_WATERMARK_TEXT", "AI ile uretildi")
DEVICE = os.getenv("AVS_DEVICE", "cuda")  # cuda | cpu
# T4/P100 (Colab/Kaggle) bfloat16 desteklemez: orada AVS_DTYPE=float16 kullanın.
DTYPE = os.getenv("AVS_DTYPE", "bfloat16")  # bfloat16 | float16 | float32

# Tarifle üretim model seçimleri (ücretsiz GPU için hafif seçenekler var)
T2I_MODEL = os.getenv("AVS_T2I_MODEL", "flux")       # flux | sdxl
EDIT_MODEL = os.getenv("AVS_EDIT_MODEL", "qwen")     # qwen | pix2pix
VIDEO_LONG_SIDE = int(os.getenv("AVS_VIDEO_LONG_SIDE", "1280"))  # 832 = 480p, ücretsiz GPU için
VIDEO_STEPS = int(os.getenv("AVS_VIDEO_STEPS", "40"))
# Bulut video (fal.ai). Anahtar varsa video için Kling seçilebilir ve varsayılan olur.
FAL_KEY = os.getenv("FAL_KEY") or os.getenv("AVS_FAL_KEY", "")
FAL_T2V_MODEL = os.getenv("AVS_FAL_T2V_MODEL", "fal-ai/kling-video/v2.5-turbo/pro/text-to-video")
FAL_I2V_MODEL = os.getenv("AVS_FAL_I2V_MODEL", "fal-ai/kling-video/v2.5-turbo/pro/image-to-video")
VIDEO_ENGINE = os.getenv("AVS_VIDEO_ENGINE", "kling" if FAL_KEY else "wan14")  # kling | wan14 | wan
# Kaliteli yerel video (Wan2.2-I2V-A14B): piksel alanı (832*480 = 480p, 1280*720 = 720p) ve adım sayısı
VIDEO14_AREA = int(os.getenv("AVS_VIDEO14_AREA", str(832 * 480)))
VIDEO14_STEPS = int(os.getenv("AVS_VIDEO14_STEPS", "40"))
# Az RAM/VRAM (Colab/Kaggle): her işten sonra yüklü modelleri bellekten boşalt
LOW_MEMORY = os.getenv("AVS_LOW_MEMORY", "0") == "1"

# MOCK modu: modeller kurulu değilken arayüzü ve iş akışını denemek için.
# "auto" -> model dosyası yoksa mock'a düşer, "1" -> her zaman mock, "0" -> asla.
MOCK_MODE = os.getenv("AVS_MOCK", "auto")

# Erişim şifresi: siteyi yerel ağa (telefon/tablet) açarken mutlaka ayarlayın.
ACCESS_TOKEN = os.getenv("AVS_ACCESS_TOKEN", "")

# İş kuyruğu: local = aynı süreçte tek GPU işçisi; modal = her iş ayrı Modal GPU konteynerinde
QUEUE = os.getenv("AVS_QUEUE", "local")

# Hat seçimleri
LIPSYNC_ENGINE = os.getenv("AVS_LIPSYNC_ENGINE", "latentsync")  # latentsync | wav2lip | musetalk
LATENTSYNC_STEPS = os.getenv("AVS_LATENTSYNC_STEPS", "25")
LATENTSYNC_GUIDANCE = os.getenv("AVS_LATENTSYNC_GUIDANCE", "2.0")
TTS_ENGINE = os.getenv("AVS_TTS_ENGINE", "xtts")  # xtts

# Harici depolar farklı torch sürümleri isteyebilir; her birine ayrı venv python'u verilebilir.
LIVEPORTRAIT_PYTHON = os.getenv("AVS_LIVEPORTRAIT_PYTHON", "")
LIPSYNC_PYTHON = {
    "latentsync": os.getenv("AVS_LATENTSYNC_PYTHON", ""),
    "musetalk": os.getenv("AVS_MUSETALK_PYTHON", ""),
    "wav2lip": os.getenv("AVS_WAV2LIP_PYTHON", ""),
}

for d in (UPLOAD_DIR, OUTPUT_DIR, WORK_DIR, MODELS_DIR):
    d.mkdir(parents=True, exist_ok=True)
