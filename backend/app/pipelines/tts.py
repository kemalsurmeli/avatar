"""Yerel metinden konuşmaya (TTS) + ses klonlama: Coqui XTTS-v2.
17 dil: en, es, fr, de, it, pt, pl, tr, ru, nl, cs, ar, zh-cn, ja, hu, ko, hi.
Referans ses (6+ sn) verilirse o sesle konuşur.

NOT (lisans): XTTS-v2 ağırlıkları Coqui Public Model License (ticari olmayan) altındadır.
"""
import math
import struct
import wave
from pathlib import Path

from .. import config
from .base import use_mock

XTTS_DIR = config.MODELS_DIR / "XTTS-v2"
LANGUAGES = {
    "tr": "Türkçe", "en": "English", "de": "Deutsch", "fr": "Français", "es": "Español",
    "it": "Italiano", "pt": "Português", "ru": "Русский", "ar": "العربية", "nl": "Nederlands",
    "pl": "Polski", "cs": "Čeština", "hu": "Magyar", "zh-cn": "中文", "ja": "日本語",
    "ko": "한국어", "hi": "हिन्दी",
}
DEFAULT_SPEAKER = "Ana Florence"
_cache: dict = {}


def _mock_tone(text: str, dst: Path) -> Path:
    """Model yokken metin uzunluğuna göre 'konuşma benzeri' bip sesi üretir."""
    sr, seconds = 16000, min(config.MAX_SECONDS, max(1.5, len(text) / 14))
    with wave.open(str(dst), "w") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        frames = bytearray()
        for i in range(int(sr * seconds)):
            env = 0.5 * (1 + math.sin(2 * math.pi * 4 * i / sr))  # hece ritmi
            frames += struct.pack("<h", int(8000 * env * math.sin(2 * math.pi * 220 * i / sr)))
        w.writeframes(bytes(frames))
    return dst


def synthesize(text: str, language: str, dst: Path, speaker_wav: Path | None = None) -> Path:
    if language not in LANGUAGES:
        raise ValueError(f"Desteklenmeyen dil: {language}")
    if use_mock([XTTS_DIR / "model.pth", XTTS_DIR / "config.json"]):
        return _mock_tone(text, dst)

    if "tts" not in _cache:
        from TTS.tts.configs.xtts_config import XttsConfig
        from TTS.tts.models.xtts import Xtts

        cfg = XttsConfig()
        cfg.load_json(str(XTTS_DIR / "config.json"))
        model = Xtts.init_from_config(cfg)
        model.load_checkpoint(cfg, checkpoint_dir=str(XTTS_DIR), eval=True)
        if config.DEVICE == "cuda":
            model.cuda()
        _cache["tts"], _cache["cfg"] = model, cfg
    model, cfg = _cache["tts"], _cache["cfg"]

    import torch
    import torchaudio

    if speaker_wav is not None:
        latent, emb = model.get_conditioning_latents(audio_path=[str(speaker_wav)])
    else:
        latent, emb = model.speaker_manager.speakers[DEFAULT_SPEAKER].values()
    out = model.inference(text, language, latent, emb, temperature=0.7)
    wav = torch.tensor(out["wav"]).unsqueeze(0)
    torchaudio.save(str(dst), wav, 24000)
    return dst
