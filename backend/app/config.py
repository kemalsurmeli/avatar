"""Tüm ayarlar ortam değişkenlerinden okunur. Hiçbir ayar dış servise bağlanmaz."""
import os
from pathlib import Path

ROOT = Path(os.getenv("AVS_ROOT", Path(__file__).resolve().parents[2]))
DATA_DIR = Path(os.getenv("AVS_DATA_DIR", ROOT / "data"))
MODELS_DIR = Path(os.getenv("AVS_MODELS_DIR", ROOT / "models"))
THIRD_PARTY_DIR = Path(os.getenv("AVS_THIRD_PARTY_DIR", ROOT / "third_party"))

UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "outputs"
WORK_DIR = DATA_DIR / "work"
DB_PATH = DATA_DIR / "jobs.sqlite3"
AUDIT_LOG = DATA_DIR / "audit.log"

MAX_SECONDS = float(os.getenv("AVS_MAX_SECONDS", "20"))
MAX_UPLOAD_MB = int(os.getenv("AVS_MAX_UPLOAD_MB", "200"))
OUTPUT_FPS = int(os.getenv("AVS_OUTPUT_FPS", "25"))
OUTPUT_TTL_HOURS = float(os.getenv("AVS_OUTPUT_TTL_HOURS", "24"))
WATERMARK_TEXT = os.getenv("AVS_WATERMARK_TEXT", "AI ile uretildi")
DEVICE = os.getenv("AVS_DEVICE", "cuda")  # cuda | cpu

# MOCK modu: modeller kurulu değilken arayüzü ve iş akışını denemek için.
# "auto" -> model dosyası yoksa mock'a düşer, "1" -> her zaman mock, "0" -> asla.
MOCK_MODE = os.getenv("AVS_MOCK", "auto")

# Erişim şifresi: siteyi yerel ağa (telefon/tablet) açarken mutlaka ayarlayın.
ACCESS_TOKEN = os.getenv("AVS_ACCESS_TOKEN", "")

# Hat seçimleri
LIPSYNC_ENGINE = os.getenv("AVS_LIPSYNC_ENGINE", "latentsync")  # latentsync | wav2lip | musetalk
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
