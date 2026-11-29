"""SQLite iş deposu + tek GPU işçisi (iş parçacığı). Büyük ölçek için RQ/Celery'ye taşınabilir."""
import json
import queue
import sqlite3
import threading
import time
import traceback
import uuid
from pathlib import Path

from . import config, media, safety
from .pipelines import character, faceswap, lipsync, tts

_q: "queue.Queue[str]" = queue.Queue()
_lock = threading.Lock()


def _db():
    con = sqlite3.connect(config.DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with _db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, created REAL, mode TEXT, params TEXT, status TEXT,
            progress REAL, stage TEXT, error TEXT, output TEXT)""")
        # yeniden başlatmada yarım kalan işleri kuyruğa geri al
        for row in con.execute("SELECT id FROM jobs WHERE status IN ('queued','running')"):
            _q.put(row["id"])


def create(mode: str, params: dict) -> str:
    job_id = uuid.uuid4().hex[:12]
    with _lock, _db() as con:
        con.execute("INSERT INTO jobs VALUES(?,?,?,?,?,?,?,?,?)",
                    (job_id, time.time(), mode, json.dumps(params), "queued", 0.0, "sırada", None, None))
    _q.put(job_id)
    return job_id


def get(job_id: str) -> dict | None:
    with _db() as con:
        row = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["params"] = json.loads(d["params"])
    d["queue_position"] = _q.qsize() if d["status"] == "queued" else 0
    return d


def _update(job_id: str, **kw):
    cols = ", ".join(f"{k}=?" for k in kw)
    with _lock, _db() as con:
        con.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), job_id))


def process(job_id: str) -> Path:
    job = get(job_id)
    p = job["params"]
    mode = job["mode"]
    work = config.WORK_DIR / job_id
    work.mkdir(exist_ok=True)

    def stage(name: str, lo: float, hi: float):
        _update(job_id, stage=name, progress=lo)
        return lambda x: _update(job_id, progress=lo + (hi - lo) * x)

    # 1) Konuşma sesi (yüklenen ses ya da yerel TTS)
    speech = None
    if p.get("audio"):
        stage("ses hazırlanıyor", 0.0, 0.05)
        speech = media.normalize_audio(Path(p["audio"]), work / "speech.wav")
    elif p.get("text"):
        stage("metin seslendiriliyor (TTS)", 0.0, 0.15)
        raw = tts.synthesize(p["text"], p.get("language", "tr"), work / "tts.wav",
                             Path(p["voice_ref"]) if p.get("voice_ref") else None)
        speech = media.normalize_audio(raw, work / "speech.wav")
    if mode == "lipsync" and speech is None:
        raise ValueError("Dudak senkronizasyonu için ses dosyası ya da metin gerekli.")

    # 2) Hedef videoyu hazırla (görselse videoya çevir, 20 sn'ye kırp)
    stage("video hazırlanıyor", 0.15, 0.2)
    target = Path(p["target"])
    if media.kind_of(target) == "image":
        secs = media.duration(speech) if speech else 5.0
        base = media.image_to_video(target, work / "base.mp4", secs)
    else:
        base = media.normalize_video(target, work / "base.mp4")
    original_audio = media.extract_audio(base, work / "orig.wav")

    # 3) Ana işlem
    video = base
    if mode == "faceswap":
        video = faceswap.run(base, Path(p["reference"]), work / "swapped.mp4",
                             stage("yüz değiştiriliyor", 0.2, 0.65),
                             all_faces=bool(p.get("all_faces")))
    elif mode == "character":
        video = character.run(base, Path(p["reference"]), work / "character.mp4",
                              stage("karakter canlandırılıyor", 0.2, 0.65))

    # 4) Dudak senkronizasyonu (yeni ses varsa)
    if speech is not None:
        synced = lipsync.run(video, speech, work / "synced.mp4", stage("dudak senkronizasyonu", 0.65, 0.92),
                             engine=p.get("lipsync_engine") or None)
    else:
        synced = media.mux(video, original_audio, work / "muxed.mp4")

    # 5) Filigran (zorunlu)
    stage("filigran ekleniyor", 0.92, 1.0)
    out = config.OUTPUT_DIR / f"{job_id}.mp4"
    media.watermark(synced, out, job_id)
    return out


def worker_loop():
    while True:
        job_id = _q.get()
        try:
            _update(job_id, status="running", stage="başlıyor", progress=0.0)
            out = process(job_id)
            _update(job_id, status="done", progress=1.0, stage="tamamlandı", output=str(out))
            safety.audit("job_done", job_id)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            _update(job_id, status="error", error=str(e)[:2000], stage="hata")
            safety.audit("job_error", job_id, error=str(e)[:300])
        finally:
            _q.task_done()


def start_worker():
    init_db()
    threading.Thread(target=worker_loop, daemon=True, name="gpu-worker").start()

    def janitor():
        while True:
            safety.purge_expired()
            time.sleep(1800)
    threading.Thread(target=janitor, daemon=True, name="janitor").start()
