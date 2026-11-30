"""Tarifi İngilizceye çevirir (Helsinki-NLP/opus-mt-tr-en, yerel, ~300 MB, CPU'da hızlı).

FLUX/SDXL'in metin kodlayıcıları (CLIP, T5) neredeyse yalnızca İngilizce bilir; Türkçe tarif
verildiğinde sahneyi büyük ölçüde görmezden gelir. Wan da İngilizce tarifle daha isabetli.
Tarif zaten İngilizce görünüyorsa olduğu gibi bırakılır.
"""
import re

from .. import config
from .base import use_mock

MODEL_DIR = config.MODELS_DIR / "opus-mt-tr-en"
_cache: dict = {}

_EN = {"the", "a", "an", "with", "and", "of", "in", "on", "at", "is", "are", "to", "her", "his", "walking",
       "woman", "man", "camera", "shot", "slowly", "while", "into", "from", "wearing", "looking"}
_TR_CHARS = set("çğıöşüÇĞİÖŞÜ")


def looks_english(text: str) -> bool:
    if any(c in _TR_CHARS for c in text):
        return False
    words = re.findall(r"[a-zA-Z']+", text.lower())
    return bool(words) and sum(w in _EN for w in words) / len(words) >= 0.12


def to_english(text: str) -> str:
    text = text.strip()
    if not text or looks_english(text) or use_mock([MODEL_DIR / "config.json"]):
        return text
    if "mt" not in _cache:
        from transformers import MarianMTModel, MarianTokenizer
        _cache["mt"] = (MarianTokenizer.from_pretrained(MODEL_DIR), MarianMTModel.from_pretrained(MODEL_DIR).eval())
    tok, model = _cache["mt"]
    # Cümle cümle çevir: uzun girdilerde model sonu atlayabiliyor
    parts = [p for p in re.split(r"(?<=[.!?;\n])\s+", text) if p.strip()]
    batch = tok(parts, return_tensors="pt", padding=True, truncation=True, max_length=400)
    out = model.generate(**batch, max_new_tokens=400, num_beams=4)
    return " ".join(tok.batch_decode(out, skip_special_tokens=True)).strip()
