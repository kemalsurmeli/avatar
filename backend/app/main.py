"""avatar-ses: offline yüz/karakter değiştirme + çok dilli dudak senkronizasyonu."""
import hmac
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, jobs, media, safety
from .pipelines import lipsync, tts

FRONTEND = config.ROOT / "frontend"
MODES = {"faceswap", "character", "lipsync"}


@asynccontextmanager
async def lifespan(app: FastAPI):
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


@app.get("/api/info")
def info():
    return {
        "max_seconds": config.MAX_SECONDS,
        "languages": tts.LANGUAGES,
        "lipsync_engines": list(lipsync.ENGINES),
        "default_lipsync_engine": config.LIPSYNC_ENGINE,
        "consent_text": safety.CONSENT_TEXT,
        "mock_mode": config.MOCK_MODE,
        "auth_required": bool(config.ACCESS_TOKEN),
    }


@app.post("/api/jobs")
async def create_job(
    request: Request,
    mode: str = Form(...),
    consent: bool = Form(False),
    target: UploadFile = File(...),
    reference: UploadFile | None = File(None),
    audio: UploadFile | None = File(None),
    voice_ref: UploadFile | None = File(None),
    text: str = Form(""),
    language: str = Form("tr"),
    lipsync_engine: str = Form(""),
    all_faces: bool = Form(False),
):
    if mode not in MODES:
        raise HTTPException(400, "Geçersiz mod.")
    if not consent:
        raise HTTPException(400, "Rıza beyanını onaylamadan video üretilemez.")
    if lipsync_engine and lipsync_engine not in lipsync.ENGINES:
        raise HTTPException(400, "Geçersiz dudak senkronizasyonu motoru.")
    if text and language not in tts.LANGUAGES:
        raise HTTPException(400, "Desteklenmeyen dil.")
    if len(text) > 400:
        raise HTTPException(400, "Metin en fazla 400 karakter olabilir (~20 sn).")

    visual = media.IMAGE_EXT | media.VIDEO_EXT
    files = {"target": await _save(target, visual)}
    files["reference"] = await _save(reference, visual)
    files["audio"] = await _save(audio, media.AUDIO_EXT | media.VIDEO_EXT)
    files["voice_ref"] = await _save(voice_ref, media.AUDIO_EXT)

    if mode in {"faceswap", "character"} and not files["reference"]:
        raise HTTPException(400, "Bu mod için referans yüz/karakter görseli gerekli.")
    if mode == "character" and media.kind_of(files["target"]) != "video":
        raise HTTPException(400, "Karakter değiştirmede hedef, hareketi verecek bir video olmalı.")
    if mode == "lipsync" and not (files["audio"] or text.strip()):
        raise HTTPException(400, "Dudak senkronizasyonu için ses dosyası ya da metin girin.")

    params = {k: str(v) for k, v in files.items() if v}
    params.update(text=text.strip(), language=language, lipsync_engine=lipsync_engine,
                  all_faces=all_faces)
    job_id = jobs.create(mode, params)
    safety.audit("job_created", job_id, request.client.host if request.client else None,
                 {k: v for k, v in files.items() if v}, mode=mode, consent=True)
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(404, "İş bulunamadı.")
    return {k: job[k] for k in ("id", "mode", "status", "progress", "stage", "error", "queue_position")}


@app.get("/api/jobs/{job_id}/result")
def job_result(job_id: str):
    job = jobs.get(job_id)
    if not job or job["status"] != "done" or not Path(job["output"]).exists():
        raise HTTPException(404, "Sonuç hazır değil ya da süresi doldu.")
    return FileResponse(job["output"], media_type="video/mp4", filename=f"avatar-ses-{job_id}.mp4")


@app.get("/sw.js")
def service_worker():
    # Service worker kök kapsamda ve önbelleksiz sunulmalı
    return FileResponse(FRONTEND / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="ui")
