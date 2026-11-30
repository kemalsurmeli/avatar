"""Bulut video üretimi (fal.ai): Kling gibi üst düzey modeller.

Yerel Wan 5B modeli tarifi iyi takip etmiyor, yüz ve kamera açıları bozuk çıkabiliyor. Bu modül
aynı işi fal.ai'nin kuyruk API'si üzerinden yapar. Yalnızca FAL_KEY (ya da AVS_FAL_KEY) tanımlıysa
ve kullanıcı video motoru olarak "kling" seçtiyse çalışır; GPU gerektirmez.

Kling tek seferde 5 ya da 10 sn üretir. Daha uzun süreler, önceki parçanın son karesinden
görsel->video ile devam ettirilip birleştirilir (en fazla MAX_SECONDS); fazlası filigran adımında kırpılır.
"""
import base64
import json
import mimetypes
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import config

QUEUE_URL = "https://queue.fal.run"
NEGATIVE = "blur, distort, low quality, deformed face, extra fingers, watermark, text"


def available() -> bool:
    return bool(config.FAL_KEY)


def _request(method: str, url: str, body: dict | None = None, timeout: float = 60) -> dict:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Key {config.FAL_KEY}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:500]
        if e.code in (401, 403):
            raise RuntimeError("fal.ai anahtarı geçersiz ya da yetkisiz (FAL_KEY).") from e
        if e.code == 402 or "balance" in detail.lower() or "credit" in detail.lower():
            raise RuntimeError("fal.ai bakiyesi yetersiz. fal.ai/dashboard/billing üzerinden kredi ekleyin.") from e
        raise RuntimeError(f"fal.ai hatası {e.code}: {detail}") from e


def _data_uri(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


def _run(model: str, args: dict, progress, lo: float, hi: float, limit: float = 1200) -> dict:
    """İsteği kuyruğa koyar, bitene kadar bekler. Kuyruktayken/işlenirken ilerlemeyi tahminle gösterir."""
    sub = _request("POST", f"{QUEUE_URL}/{model}", args)
    status_url = sub.get("status_url") or f"{QUEUE_URL}/{model}/requests/{sub['request_id']}/status"
    result_url = sub.get("response_url") or f"{QUEUE_URL}/{model}/requests/{sub['request_id']}"
    start = time.time()
    while True:
        st = _request("GET", status_url)
        state = st.get("status")
        if state == "COMPLETED":
            break
        if state not in ("IN_QUEUE", "IN_PROGRESS"):
            raise RuntimeError(f"fal.ai işi başarısız: {json.dumps(st)[:300]}")
        if time.time() - start > limit:
            raise RuntimeError("fal.ai işi zaman aşımına uğradı.")
        # Kling 5 sn'lik klibi genelde 1-3 dk'da bitirir; ilerlemeyi zamana göre yaklaşık göster
        progress(lo + (hi - lo) * min(0.95, (time.time() - start) / 150))
        time.sleep(4)
    out = _request("GET", result_url)
    progress(hi)
    return out


def _download(url: str, dst: Path) -> Path:
    with urllib.request.urlopen(url, timeout=300) as r:
        dst.write_bytes(r.read())
    return dst


def _clip_lengths(seconds: float) -> list[int]:
    """İstenen süreyi Kling'in 5/10 sn'lik parçalarına böler (fazlası sonra kırpılır)."""
    seconds = min(max(seconds, 1.0), config.MAX_SECONDS)
    parts = []
    while seconds > 0.05:
        n = 5 if seconds <= 5 else 10
        parts.append(n)
        seconds -= n
    return parts


def video(prompt: str, dst: Path, seconds: float = 5, aspect: str = "16:9", image: Path | None = None,
          progress=lambda p: None) -> Path:
    """Tarif (ve isteğe bağlı başlangıç görseli) ile video üretir."""
    from . import generate  # ffmpeg yardımcıları (son kare, birleştirme)
    if not available():
        raise RuntimeError("Kling için fal.ai anahtarı (FAL_KEY) tanımlı değil.")
    lengths = _clip_lengths(seconds)
    parts, start = [], image
    for i, n in enumerate(lengths):
        lo, hi = 0.02 + 0.96 * i / len(lengths), 0.02 + 0.96 * (i + 1) / len(lengths)
        args = {"prompt": prompt, "duration": str(n), "negative_prompt": NEGATIVE, "cfg_scale": 0.5}
        if start is not None:
            args["image_url"] = _data_uri(start)
            out = _run(config.FAL_I2V_MODEL, args, progress, lo, hi)
        else:
            args["aspect_ratio"] = aspect if aspect in ("16:9", "9:16", "1:1") else "16:9"
            out = _run(config.FAL_T2V_MODEL, args, progress, lo, hi)
        url = (out.get("video") or {}).get("url")
        if not url:
            raise RuntimeError(f"fal.ai beklenmeyen yanıt: {json.dumps(out)[:300]}")
        part = _download(url, dst.parent / f"cloud{i}.mp4")
        parts.append(part)
        if i + 1 < len(lengths):
            start = generate._last_frame(part, dst.parent / f"cloud{i}.png")
    if len(parts) == 1:
        return parts[0].rename(dst)
    return generate._concat(parts, dst)
