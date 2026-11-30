"""avatar-ses: offline yüz/karakter değiştirme + çok dilli dudak senkronizasyonu."""
import hmac
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, jobs, media, safety
from .pipelines import cloud, generate, lipsync, tts

FRONTEND = config.ROOT / "frontend"
MODES = {"t2i", "edit", "i2v", "t2v", "v2v", "faceswap", "character", "audio"}
ASPECTS = {"16:9", "9:16", "1:1", "4:5", "4:3", "3:4"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    if config.QUEUE == "local":
        jobs.start_worker()
    yield


app = FastAPI(title="avatar-ses", lifespan=lifespan)
PUBLIC_API = {"/api/info"}


@app.middleware("http")
async def require_token(request: Request, call_next):
    """AVS_ACCESS_TOKEN ayarlıysa tüm /api uçları şifre ister (başlık ya da ?token=)."""
    path = request.url.path
    if config.ACCESS_TOKEN and path.startswith("/api/") and path not in PUBLIC_API:
        given = request.headers.get("x-access-token") or request.query_params.get("token") or ""
        if not hmac.compare_digest(given.encode(), config.ACCESS_TOKEN.encode()):
            return JSONResponse({"detail": "Erişim şifresi gerekli."}, status_code=401)
    return await call_next(request)


@app.get("/api/auth")
def auth_check():
    return {"ok": True}


async def _save(upload: UploadFile | None, allowed: set[str]) -> Path | None:
    if upload is None or not upload.filename:
        return None
    ext = Path(upload.filename).suffix.lower()
    if ext not in allowed:
        raise HTTPException(400, f"Desteklenmeyen dosya türü: {ext}")
    dst = config.UPLOAD_DIR / f"{uuid.uuid4().hex}{ext}"
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    size = 0
    with open(dst, "wb") as f:
        while chunk := await upload.read(1 << 20):
            size += len(chunk)
            if size > limit:
                f.close(); dst.unlink(missing_ok=True)
                raise HTTPException(413, f"Dosya {config.MAX_UPLOAD_MB} MB sınırını aşıyor.")
            f.write(chunk)
    return dst


def video_engines() -> list[str]:
    """Kullanılabilir video motorları, en kaliteliden başlayarak."""
    out = ["kling"] if cloud.available() else []
    if generate.wan14_ready() or config.MOCK_MODE == "1":
        out.append("wan14")
    return out + ["wan"]


def default_video_engine() -> str:
    engines = video_engines()
    return config.VIDEO_ENGINE if config.VIDEO_ENGINE in engines else engines[0]


@app.get("/api/info")
def info():
    return {
        "max_seconds": config.MAX_SECONDS,
        "v2v_max_seconds": 5.0,
        "languages": tts.LANGUAGES,
        "lipsync_engines": list(lipsync.ENGINES),
        "default_lipsync_engine": config.LIPSYNC_ENGINE,
        "video_engines": video_engines(),
        "default_video_engine": default_video_engine(),
        "consent_text": safety.CONSENT_TEXT,
        "mock_mode": config.MOCK_MODE,
        "auth_required": bool(config.ACCESS_TOKEN),
    }


def _from_job(job_id: str) -> Path | None:
    """Zincirleme: önceki bir işin çıktısını yeni işin girdisi olarak kullan."""
    if not job_id:
        return None
    job = jobs.get(job_id)
    if job and job["output"] and config.QUEUE == "modal" and not Path(job["output"]).exists():
        from . import remote_queue
        remote_queue.reload()
    if not job or job["status"] != "done" or not job["output"] or not Path(job["output"]).exists():
        raise HTTPException(400, "Seçilen önceki çıktı bulunamadı ya da süresi doldu.")
    return Path(job["output"])


@app.post("/api/jobs")
async def create_job(
    request: Request,
    mode: str = Form(...),
    consent: bool = Form(False),
    target: UploadFile | None = File(None),
    target_job: str = Form(""),
    reference: UploadFile | None = File(None),
    reference_job: str = Form(""),
    audio: UploadFile | None = File(None),
    voice_ref: UploadFile | None = File(None),
    prompt: str = Form(""),
    aspect: str = Form(""),  # boş/orig = kaynağın oranı (t2v: 16:9, t2i: 1:1)
    resolution: str = Form("auto"),  # auto | 480 | 720 | 1080 (kısa kenar)
    seconds: float = Form(0.0),  # 0 = otomatik (kaynak/ses süresi)
    seed: str = Form(""),
    text: str = Form(""),
    language: str = Form("tr"),
    sync: bool = Form(True),
    fit: str = Form("video"),
    lipsync_engine: str = Form(""),
    all_faces: bool = Form(False),
    video_engine: str = Form(""),
):
    mode = "audio" if mode == "lipsync" else mode
    if mode not in MODES:
        raise HTTPException(400, "Geçersiz mod.")
    if not consent:
        raise HTTPException(400, "Kullanım koşullarını onaylamadan üretim yapılamaz.")
    if lipsync_engine and lipsync_engine not in lipsync.ENGINES:
        raise HTTPException(400, "Geçersiz dudak senkronizasyonu motoru.")
    if text and language not in tts.LANGUAGES:
        raise HTTPException(400, "Desteklenmeyen dil.")
    if len(text) > 400 or len(prompt) > 1000:
        raise HTTPException(400, "Metin çok uzun.")
    if video_engine and video_engine not in video_engines():
        raise HTTPException(400, "Bu video modeli kullanılamıyor.")
    if resolution not in ("auto", *media.RESOLUTIONS):
        raise HTTPException(400, "Geçersiz çözünürlük.")
    if aspect not in ASPECTS | {"", "orig"}:
        raise HTTPException(400, "Geçersiz en-boy oranı.")
    if fit not in ("video", "audio"):
        raise HTTPException(400, "Geçersiz ses uyumu.")
    try:
        safety.check_prompt(prompt)
        safety.check_prompt(text)
    except ValueError as e:
        raise HTTPException(400, str(e))

    visual = media.IMAGE_EXT | media.VIDEO_EXT
    files = {
        "target": await _save(target, visual) or _from_job(target_job),
        "reference": await _save(reference, visual) or _from_job(reference_job),
        "audio": await _save(audio, media.AUDIO_EXT | media.VIDEO_EXT),
        "voice_ref": await _save(voice_ref, media.AUDIO_EXT),
    }
    tkind = media.kind_of(files["target"]) if files["target"] else None

    need_prompt = mode in {"t2i", "edit", "i2v", "t2v", "v2v"}
    if need_prompt and not prompt.strip():
        raise HTTPException(400, "Ne üretmek istediğinizi tarif edin.")
    if mode != "t2i" and mode != "t2v" and not files["target"]:
        raise HTTPException(400, "Bir görsel ya da video seçin.")
    if mode in {"edit", "i2v"} and tkind != "image":
        raise HTTPException(400, "Bu adım için bir görsel gerekli.")
    if mode in {"v2v", "character"} and tkind != "video":
        raise HTTPException(400, "Bu adım için bir video gerekli.")
    if mode in {"faceswap", "character"} and not files["reference"]:
        raise HTTPException(400, "Referans yüz/karakter görseli gerekli.")
    if mode == "audio" and not (files["audio"] or text.strip()):
        raise HTTPException(400, "Ses dosyası, kayıt ya da metin gerekli.")

    params = {k: str(v) for k, v in files.items() if v}
    params.update(prompt=prompt.strip(), aspect=aspect or "orig", resolution=resolution, seconds=0.0 if seconds <= 0 else min(max(seconds, 1.0), config.MAX_SECONDS),
                  seed=seed, text=text.strip(), language=language, sync=sync, fit=fit,
                  lipsync_engine=lipsync_engine, all_faces=all_faces,
                  video_engine=video_engine or default_video_engine(), target_job=target_job)
    job_id = jobs.create(mode, params)
    safety.audit("job_created", job_id, request.client.host if request.client else None,
                 {k: v for k, v in files.items() if v}, mode=mode, consent=True, prompt=prompt[:300])
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "İş bulunamadı.")
    d = {k: job[k] for k in ("id", "mode", "status", "progress", "stage", "error", "queue_position")}
    d["output_kind"] = media.kind_of(Path(job["output"])) if job["output"] else None
    d["prompt"] = job["params"].get("prompt", "")
    d["prompt_en"] = job.get("prompt_en")
    d["waited"] = round(time.time() - job.get("created", time.time())) if job.get("created") else None
    return d


@app.get("/api/jobs")
def recent_jobs():
    """Sunucudaki son çıktılar: telefonun yerel listesi silinse bile Çıktılarım dolu kalır."""
    return [{"id": j["id"], "mode": j["mode"], "created": j.get("created"), "prompt": j["params"].get("prompt", ""),
             "kind": media.kind_of(Path(j["output"]))} for j in jobs.recent_done()]


@app.get("/api/jobs/{job_id}/result")
def job_result(job_id: str):
    job = jobs.get(job_id)
    if job and job["status"] == "done" and config.QUEUE == "modal":
        from . import remote_queue
        for _ in range(4):  # çıktı başka (GPU) konteynerde yazıldı; görünmesi birkaç saniye sürebilir
            if Path(job["output"]).exists():
                break
            remote_queue.reload()
            time.sleep(0.5)
    if not job or job["status"] != "done" or not Path(job["output"]).exists():
        raise HTTPException(404, "Sonuç hazır değil ya da süresi doldu.")
    out = Path(job["output"])
    mt = "image/png" if out.suffix == ".png" else "video/mp4"
    return FileResponse(out, media_type=mt, filename=f"avatar-ses-{job_id}{out.suffix}")


@app.get("/sw.js")
def service_worker():
    # Service worker kök kapsamda ve önbelleksiz sunulmalı
    return FileResponse(FRONTEND / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="ui")
