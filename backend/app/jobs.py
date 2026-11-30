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
from .pipelines import character, cloud, faceswap, generate, lipsync, translate, tts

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
        if "prompt_en" not in {r["name"] for r in con.execute("PRAGMA table_info(jobs)")}:
            con.execute("ALTER TABLE jobs ADD COLUMN prompt_en TEXT")
        # yeniden başlatmada yarım kalan işleri kuyruğa geri al
        for row in con.execute("SELECT id FROM jobs WHERE status IN ('queued','running')"):
            _q.put(row["id"])


def _remote():
    return config.QUEUE == "modal"


def create(mode: str, params: dict) -> str:
    job_id = uuid.uuid4().hex[:12]
    if _remote():
        from . import remote_queue
        kind = worker_kind(mode, params)
        remote_queue.put({"id": job_id, "created": time.time(), "mode": mode, "params": params,
                          "status": "queued", "progress": 0.0,
                          "stage": "başlatılıyor" if kind == "cpu" else "GPU bekleniyor (ilk açılış 1-3 dk)",
                          "error": None, "output": None})
        remote_queue.commit()  # yüklenen dosyalar iş konteynerine görünsün
        remote_queue.spawn(job_id, kind)
        return job_id
    with _lock, _db() as con:
        con.execute("INSERT INTO jobs(id, created, mode, params, status, progress, stage, error, output) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (job_id, time.time(), mode, json.dumps(params), "queued", 0.0, "sırada", None, None))
    _q.put(job_id)
    return job_id


def worker_kind(mode: str, params: dict) -> str:
    """Modal'da işin gideceği konteyner: cpu (bulut API), big (Wan 14B, 80 GB GPU) ya da gpu (24 GB)."""
    if mode in ("i2v", "t2v"):
        engine = params.get("video_engine")
        if engine == "kling":
            return "cpu"
        if engine == "wan14":
            return "big"
    return "gpu"


def recent_done(limit: int = 40) -> list[dict]:
    """Süresi dolmamış, tamamlanmış son işler (Çıktılarım'ı sunucudan tamamlamak için)."""
    cutoff = time.time() - config.OUTPUT_TTL_HOURS * 3600
    if _remote():
        from . import remote_queue
        rows = [j for _, j in remote_queue.store().items()]
    else:
        with _db() as con:
            rows = [dict(r, params=json.loads(r["params"])) for r in
                    con.execute("SELECT * FROM jobs WHERE status='done' ORDER BY created DESC LIMIT ?", (limit,))]
    rows = [j for j in rows if j.get("status") == "done" and j.get("output") and j.get("created", 0) > cutoff]
    rows.sort(key=lambda j: j.get("created", 0), reverse=True)
    return rows[:limit]


def get(job_id: str) -> dict | None:
    if _remote():
        from . import remote_queue
        d = remote_queue.get(job_id)
        if d is not None:
            d = dict(remote_queue.check_call(d), queue_position=0)
        return d
    with _db() as con:
        row = con.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["params"] = json.loads(d["params"])
    d["queue_position"] = _q.qsize() if d["status"] == "queued" else 0
    return d


def _update(job_id: str, **kw):
    if _remote():
        from . import remote_queue
        return remote_queue.update(job_id, **kw)
    cols = ", ".join(f"{k}=?" for k in kw)
    with _lock, _db() as con:
        con.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), job_id))


def _speech(p: dict, work: Path, stage, limit: float) -> Path | None:
    """Yüklenen ses dosyası, mikrofon kaydı ya da yerel TTS."""
    if p.get("audio"):
        stage("ses hazırlanıyor", 0.0, 0.05)
        return media.normalize_audio(Path(p["audio"]), work / "speech.wav", limit)
    if p.get("text"):
        stage("metin seslendiriliyor (TTS)", 0.0, 0.15)
        raw = tts.synthesize(p["text"], p.get("language", "tr"), work / "tts.wav",
                             Path(p["voice_ref"]) if p.get("voice_ref") else None)
        return media.normalize_audio(raw, work / "speech.wav", limit)
    return None


def _to_video(target: Path, work: Path, seconds: float, wanted: float) -> Path:
    """wanted > 0: kullanıcının seçtiği süre. Kaynak video daha kısaysa bu süreye kadar tekrarlanır."""
    if media.kind_of(target) == "image":
        return media.image_to_video(target, work / "base.mp4", seconds)
    loop = wanted > 0 and media.duration(target) + 0.1 < wanted
    return media.normalize_video(target, work / "base.mp4", wanted or config.MAX_SECONDS, loop=loop)


def _finish(job_id: str, result: Path, seconds: float | None = None, p: dict | None = None) -> Path:
    """Zorunlu filigran + seçilen oran/çözünürlük + çıktı klasörüne taşıma."""
    if media.kind_of(result) == "image":
        out = config.OUTPUT_DIR / f"{job_id}.png"
        return media.watermark_image(result, out)
    out = config.OUTPUT_DIR / f"{job_id}.mp4"
    p = p or {}
    vf = media.frame_filter(p.get("aspect") or "orig", p.get("resolution") or "auto")
    return media.watermark(result, out, job_id, seconds, vf)


def _video_area(p: dict) -> int:
    """Üretim çözünürlüğü: 720p ve üstü 1280x720 alanında üretilir (1080p sonra büyütülür)."""
    return 1280 * 720 if p.get("resolution") in ("720", "1080") else config.VIDEO14_AREA


def process(job_id: str) -> Path:
    job = get(job_id)
    p = job["params"]
    mode = job["mode"]
    work = config.WORK_DIR / job_id
    work.mkdir(exist_ok=True)
    seed = int(p["seed"]) if str(p.get("seed", "")).lstrip("-").isdigit() else None
    wanted = min(float(p.get("seconds") or 0), config.MAX_SECONDS)  # 0 = otomatik
    seconds = wanted or 5.0

    def stage(name: str, lo: float, hi: float):
        _update(job_id, stage=name, progress=lo)
        return lambda x: _update(job_id, progress=lo + (hi - lo) * x)

    # ---- Tarifle üretim (Türkçe tarif İngilizceye çevrilir; modeller İngilizceyi çok daha iyi anlar)
    if mode in ("t2i", "edit", "i2v", "t2v", "v2v") and p.get("prompt"):
        stage("tarif çevriliyor", 0.01, 0.03)
        en = translate.to_english(p["prompt"])
        if en != p["prompt"]:
            _update(job_id, prompt_en=en)
        p = dict(p, prompt=en)
    aspect = p.get("aspect") or "orig"
    gen_aspect = aspect if aspect != "orig" else ("1:1" if mode == "t2i" else "16:9")
    if mode == "i2v" and aspect != "orig":
        p = dict(p, target=str(media.crop_image(Path(p["target"]), work / "i2v_src.png", aspect)))
    engine = p.get("video_engine") or "wan"
    if engine == "wan14" and not generate.wan14_ready() and config.MOCK_MODE != "1":
        engine = "wan"  # büyük model indirilmemişse hafif modele düş
    if mode == "i2v" and engine == "wan14":
        out = generate.image_to_video_hq(Path(p["target"]), p["prompt"], work / "i2v.mp4", seconds, seed,
                                         stage("Wan 14B: model yükleniyor, görsel canlandırılıyor", 0.05, 0.92),
                                         area=_video_area(p))
        return _finish(job_id, out, seconds, p)
    if mode == "t2v" and engine == "wan14":
        out = generate.text_to_video_hq(p["prompt"], work / "t2v.mp4", seconds, gen_aspect, seed,
                                        stage("ilk kare çiziliyor, sonra Wan 14B ile canlandırılıyor", 0.05, 0.92),
                                        area=_video_area(p))
        return _finish(job_id, out, seconds, p)
    if mode == "t2i":
        stage("görsel üretiliyor", 0.05, 0.9)
        return _finish(job_id, generate.text_to_image(p["prompt"], work / "t2i.png", gen_aspect, seed))
    if mode == "edit":
        stage("görsel düzenleniyor", 0.05, 0.9)
        return _finish(job_id, generate.edit_image(Path(p["target"]), p["prompt"], work / "edit.png", seed))
    if mode in ("i2v", "t2v") and engine == "kling":
        image = Path(p["target"]) if mode == "i2v" else None
        out = cloud.video(p["prompt"], work / f"{mode}.mp4", seconds, gen_aspect, image,
                          stage("Kling ile video üretiliyor (genelde 1-3 dk)", 0.05, 0.92))
        return _finish(job_id, out, seconds, p)
    if mode == "i2v":
        out = generate.image_to_video(Path(p["target"]), p["prompt"], work / "i2v.mp4", seconds, seed,
                                      stage("model yükleniyor, görsel canlandırılıyor", 0.05, 0.92))
        return _finish(job_id, out, seconds, p)
    if mode == "t2v":
        out = generate.text_to_video(p["prompt"], work / "t2v.mp4", seconds, gen_aspect, seed,
                                     stage("model yükleniyor, video üretiliyor", 0.05, 0.92))
        return _finish(job_id, out, seconds, p)
    if mode == "v2v":
        stage("video tarife göre değiştiriliyor", 0.05, 0.92)
        base = media.normalize_video(Path(p["target"]), work / "base.mp4", min(seconds, generate.V2V_MAX_SECONDS))
        out = generate.video_to_video(base, p["prompt"], work / "v2v.mp4", seed=seed)
        return _finish(job_id, media.mux(out, media.extract_audio(base, work / "orig.wav"), work / "v2v_a.mp4"), p=p)

    # ---- Yüz / karakter değiştirme ve ses
    speech = _speech(p, work, stage, wanted or config.MAX_SECONDS)
    target = Path(p["target"])
    if mode == "audio" and speech is None:
        raise ValueError("Ses dosyası, kayıt ya da metin gerekli.")

    # Fotoğrafta yüz değiştirme, ses yoksa fotoğraf olarak kalır
    if mode == "faceswap" and media.kind_of(target) == "image" and speech is None:
        stage("yüz değiştiriliyor", 0.1, 0.9)
        return _finish(job_id, faceswap.run_image(target, Path(p["reference"]), work / "swap.png",
                                                  all_faces=bool(p.get("all_faces"))))

    stage("video hazırlanıyor", 0.15, 0.2)
    img_secs = wanted or (media.duration(speech) if speech else 5.0)
    base = _to_video(target, work, img_secs, wanted)
    original_audio = media.extract_audio(base, work / "orig.wav")

    video = base
    if mode == "faceswap":
        video = faceswap.run(base, Path(p["reference"]), work / "swapped.mp4",
                             stage("yüz değiştiriliyor", 0.2, 0.65), all_faces=bool(p.get("all_faces")))
    elif mode == "character":
        video = character.run(base, Path(p["reference"]), work / "character.mp4",
                              stage("karakter canlandırılıyor", 0.2, 0.65))

    if speech is not None and wanted:
        # Kullanıcı süre seçtiyse esas o: ses kısa kalırsa sonuna sessizlik eklenir
        speech = media.pad_audio(speech, work / "speech_fit.wav", wanted)
    if speech is None:
        result = media.mux(video, original_audio, work / "muxed.mp4")
    elif p.get("sync", True):
        result = lipsync.run(video, speech, work / "synced.mp4", stage("dudak senkronizasyonu", 0.65, 0.92),
                             engine=p.get("lipsync_engine") or None)
    else:
        stage("ses ekleniyor", 0.65, 0.92)
        result = media.add_audio(video, speech, work / "with_audio.mp4", "video" if wanted else p.get("fit", "video"))

    stage("filigran ekleniyor", 0.92, 1.0)
    return _finish(job_id, result, wanted or None, p)


def run_one(job_id: str):
    """Tek bir işi çalıştırır (yerel işçi ya da Modal GPU konteyneri)."""
    try:
        _update(job_id, status="running", stage="başlıyor", progress=0.0)
        out = process(job_id)
        if _remote():
            # Önce dosyayı diğer konteynerlere görünür yap, SONRA "bitti" de: aksi halde telefon
            # çıktıyı istediğinde dosya henüz görünmüyor ve video bozuk açılıyordu.
            _update(job_id, stage="çıktı kaydediliyor", progress=0.99)
            from . import remote_queue
            remote_queue.commit()
        _update(job_id, status="done", progress=1.0, stage="tamamlandı", output=str(out))
        safety.audit("job_done", job_id)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        _update(job_id, status="error", error=str(e)[:2000], stage="hata")
        safety.audit("job_error", job_id, error=str(e)[:300])
    finally:
        if config.LOW_MEMORY:
            _free_models()


def worker_loop():
    while True:
        job_id = _q.get()
        try:
            run_one(job_id)
        finally:
            _q.task_done()


def _free_models():
    import gc
    for mod in (generate, faceswap, tts):
        mod._cache.clear()
    gc.collect()
    try:
        import torch
        torch.cuda.empty_cache()
    except Exception:  # torch yoksa (MOCK) sorun değil
        pass


def start_worker():
    init_db()
    threading.Thread(target=worker_loop, daemon=True, name="gpu-worker").start()

    def janitor():
        while True:
            safety.purge_expired()
            time.sleep(1800)
    threading.Thread(target=janitor, daemon=True, name="janitor").start()
