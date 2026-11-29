"""Kötüye kullanımı azaltma önlemleri.

- Rıza beyanı zorunlu (sunucu tarafında doğrulanır, arayüzden atlanamaz).
- Tüm çıktılara görünür filigran + 'AI-generated' metadata (media.watermark).
- Denetim kaydı: girdi dosyalarının SHA-256 özeti, zaman, IP (dosyanın kendisi değil).
- Çıktılar AVS_OUTPUT_TTL_HOURS sonra otomatik silinir; herkese açık galeri yoktur.
- Süre sınırı (20 sn).
"""
import hashlib
import re
import json
import time
from pathlib import Path

from . import config

CONSENT_TEXT = (
    "Yüklediğim görsel/video/seslerdeki kişilerin açık rızasına sahibim ya da bu kişi benim. "
    "Üretilen videoyu yanıltma, dolandırıcılık, taciz, rıza dışı müstehcen içerik veya "
    "siyasi dezenformasyon için kullanmayacağım."
)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def audit(event: str, job_id: str, client_ip: str | None = None, files: dict[str, Path] | None = None,
          **extra) -> None:
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, "job": job_id, "ip": client_ip,
           "files": {k: sha256(v) for k, v in (files or {}).items()}, **extra}
    with open(config.AUDIT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def purge_expired() -> int:
    """Süresi dolan yükleme/çıktı dosyalarını siler."""
    cutoff = time.time() - config.OUTPUT_TTL_HOURS * 3600
    n = 0
    for d in (config.UPLOAD_DIR, config.OUTPUT_DIR, config.WORK_DIR):
        for p in d.iterdir():
            if p.stat().st_mtime < cutoff:
                if p.is_dir():
                    import shutil
                    shutil.rmtree(p, ignore_errors=True)
                else:
                    p.unlink(missing_ok=True)
                n += 1
    return n


# Açıkça yasak içerik için basit bir ön filtre (her dilde tam koruma sağlamaz; model tarafı
# güvenlik filtresi ve insan denetimiyle birlikte düşünülmeli).
_BLOCK = re.compile(
    r"\b(child|kid|minor|underage|teen|loli|shota|çocuk|cocuk|reşit olmayan|resit olmayan|küçük kız|kucuk kiz)\b"
    r".{0,40}\b(nude|naked|sex|sexual|porn|nsfw|çıplak|ciplak|seks|porno|erotik)\b"
    r"|\b(nude|naked|sex|sexual|porn|nsfw|çıplak|ciplak|seks|porno|erotik)\b"
    r".{0,40}\b(child|kid|minor|underage|teen|loli|shota|çocuk|cocuk|reşit olmayan|resit olmayan|küçük kız|kucuk kiz)\b",
    re.IGNORECASE)


def check_prompt(prompt: str) -> None:
    if _BLOCK.search(prompt or ""):
        raise ValueError("Bu tarif kullanım koşullarına aykırı içerik barındırıyor.")
