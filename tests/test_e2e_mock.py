"""Modeller olmadan (MOCK) uçtan uca test: python -m pytest tests"""
import os
import subprocess
import tempfile
import time
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ.setdefault("AVS_DATA_DIR", str(tmp / "data"))
os.environ.setdefault("AVS_MODELS_DIR", str(tmp / "models"))
os.environ["AVS_MOCK"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from backend.app import media  # noqa: E402
from backend.app.main import app  # noqa: E402


def _fixtures():
    v, img, a = tmp / "t.mp4", tmp / "face.png", tmp / "speech.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-f", "lavfi",
                    "-i", "sine=f=300", "-t", "25", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    str(v)], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "color=c=orange:size=128x128", "-frames:v", "1",
                    str(img)], check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=f=500", "-t", "4", str(a)],
                   check=True, capture_output=True)
    return v, img, a


def _wait(c, job_id, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = c.get(f"/api/jobs/{job_id}").json()
        if j["status"] in ("done", "error"):
            return j
        time.sleep(0.5)
    raise TimeoutError(j)


def test_all_modes():
    v, img, a = _fixtures()
    with TestClient(app) as c:
        assert c.get("/").status_code == 200
        assert "tr" in c.get("/api/info").json()["languages"]

        # rıza olmadan reddedilmeli
        r = c.post("/api/jobs", data={"mode": "faceswap"},
                   files={"target": ("t.mp4", v.read_bytes()), "reference": ("f.png", img.read_bytes())})
        assert r.status_code == 400

        cases = [
            ({"mode": "faceswap", "consent": "true"},
             {"target": ("t.mp4", v.read_bytes()), "reference": ("f.png", img.read_bytes())}),
            ({"mode": "character", "consent": "true", "text": "Merhaba dünya", "language": "tr"},
             {"target": ("t.mp4", v.read_bytes()), "reference": ("f.png", img.read_bytes())}),
            ({"mode": "lipsync", "consent": "true"},
             {"target": ("f.png", img.read_bytes()), "audio": ("s.wav", a.read_bytes())}),
            ({"mode": "lipsync", "consent": "true", "text": "Hello from offline TTS", "language": "en"},
             {"target": ("t.mp4", v.read_bytes())}),
        ]
        for data, files in cases:
            r = c.post("/api/jobs", data=data, files=files)
            assert r.status_code == 200, r.text
            j = _wait(c, r.json()["id"])
            assert j["status"] == "done", j
            res = c.get(f"/api/jobs/{j['id']}/result")
            assert res.status_code == 200
            out = tmp / f"{j['id']}.mp4"
            out.write_bytes(res.content)
            d = media.duration(out)
            assert 0.5 < d <= 20.5, d
            tags = media.probe(out)["format"].get("tags", {})
            assert "AI-generated" in tags.get("comment", "")


def test_token_and_mobile_audio(monkeypatch):
    """Erişim şifresi + telefondan kaydedilmiş webm/m4a ses ile konuşturma."""
    from backend.app import config
    v, img, _ = _fixtures()
    webm, m4a = tmp / "rec.webm", tmp / "rec.m4a"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=f=400", "-t", "3", "-c:a", "libopus", str(webm)],
                   check=True, capture_output=True)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "sine=f=400", "-t", "3", "-c:a", "aac", str(m4a)],
                   check=True, capture_output=True)
    monkeypatch.setattr(config, "ACCESS_TOKEN", "gizli")
    with TestClient(app) as c:
        assert c.get("/api/info").json()["auth_required"] is True
        assert c.get("/api/auth").status_code == 401
        assert c.get("/api/auth", headers={"X-Access-Token": "yanlis"}).status_code == 401
        assert c.get("/api/auth", headers={"X-Access-Token": "gizli"}).status_code == 200
        assert c.get("/").status_code == 200  # arayüz şifresiz açılır, giriş ekranı gösterir
        assert c.get("/manifest.webmanifest").status_code == 200
        assert c.get("/sw.js").headers["content-type"].startswith("text/javascript")
        h = {"X-Access-Token": "gizli"}
        for rec in (webm, m4a):
            r = c.post("/api/jobs", headers=h, data={"mode": "lipsync", "consent": "true"},
                       files={"target": ("f.png", img.read_bytes()), "audio": (rec.name, rec.read_bytes())})
            assert r.status_code == 200, r.text
            jid = r.json()["id"]
            t0 = time.time()
            while (j := c.get(f"/api/jobs/{jid}", headers=h).json())["status"] not in ("done", "error"):
                assert time.time() - t0 < 120
                time.sleep(0.5)
            assert j["status"] == "done", j
            assert c.get(f"/api/jobs/{jid}/result").status_code == 401
            assert c.get(f"/api/jobs/{jid}/result?token=gizli").status_code == 200


def test_prompt_generation_chain():
    """Tarifle üretim + zincirleme: metinden görsel -> düzenle -> canlandır -> yüz değiştir -> ses ekle."""
    v, img, a = _fixtures()
    with TestClient(app) as c:
        def run(data, files=None):
            r = c.post("/api/jobs", data={"consent": "true", **data}, files=files or {})
            assert r.status_code == 200, r.text
            j = _wait(c, r.json()["id"])
            assert j["status"] == "done", j
            return j

        t2i = run({"mode": "t2i", "prompt": "sahilde gün batımı", "aspect": "9:16", "seed": "7"})
        assert t2i["output_kind"] == "image"
        assert c.get(f"/api/jobs/{t2i['id']}/result").headers["content-type"] == "image/png"

        edit = run({"mode": "edit", "prompt": "gece yap", "target_job": t2i["id"]})
        assert edit["output_kind"] == "image"

        i2v = run({"mode": "i2v", "prompt": "kamera yavaşça yaklaşır", "seconds": "10", "target_job": edit["id"]})
        assert i2v["output_kind"] == "video"
        out = tmp / "i2v.mp4"; out.write_bytes(c.get(f"/api/jobs/{i2v['id']}/result").content)
        assert 9 < media.duration(out) <= 10.5

        t2v = run({"mode": "t2v", "prompt": "uzayda dans eden robot", "seconds": "20"})
        out = tmp / "t2v.mp4"; out.write_bytes(c.get(f"/api/jobs/{t2v['id']}/result").content)
        assert 19 < media.duration(out) <= 20.5

        run({"mode": "v2v", "prompt": "çizgi film stili"}, {"target": ("t.mp4", v.read_bytes())})

        # Fotoğrafta yüz değiştirme (ses yok) -> görsel kalır
        fs_img = run({"mode": "faceswap", "target_job": t2i["id"]}, {"reference": ("f.png", img.read_bytes())})
        assert fs_img["output_kind"] == "image"
        # Videoda yüz değiştirme, referans önceki çıktıdan
        fs = run({"mode": "faceswap", "target_job": i2v["id"], "reference_job": t2i["id"]})
        assert fs["output_kind"] == "video"

        # Son adım: ses ekle, senkronizasyonsuz, ses süresi esas
        added = run({"mode": "audio", "target_job": fs["id"], "sync": "false", "fit": "audio"},
                    {"audio": ("s.wav", a.read_bytes())})
        out = tmp / "added.mp4"; out.write_bytes(c.get(f"/api/jobs/{added['id']}/result").content)
        assert media.has_audio(out)
        # Son adım: dudak senkronizasyonlu, metinden ses (İspanyolca)
        synced = run({"mode": "audio", "target_job": fs["id"], "text": "Hola a todos", "language": "es"})
        out = tmp / "synced.mp4"; out.write_bytes(c.get(f"/api/jobs/{synced['id']}/result").content)
        assert media.has_audio(out)

        # Doğrulamalar
        bad = [
            ({"mode": "t2i", "prompt": ""}, {}),
            ({"mode": "i2v", "prompt": "x", "target_job": t2v["id"]}, {}),       # görsel değil video
            ({"mode": "character", "target_job": t2i["id"], "reference_job": t2i["id"]}, {}),  # sürücü video olmalı
            ({"mode": "t2i", "prompt": "naked child"}, {}),
            ({"mode": "edit", "prompt": "x", "target_job": "yok"}, {}),
        ]
        for data, files in bad:
            assert c.post("/api/jobs", data={"consent": "true", **data}, files=files).status_code == 400, data


def test_output_duration():
    """Kullanıcının seçtiği çıktı süresi her video adımında uygulanır."""
    v, img, a = _fixtures()  # v: 25 sn, a: 4 sn
    short = tmp / "short.mp4"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-t", "4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(short)], check=True, capture_output=True)
    with TestClient(app) as c:
        def dur(data, files=None):
            r = c.post("/api/jobs", data={"consent": "true", **data}, files=files or {})
            assert r.status_code == 200, r.text
            j = _wait(c, r.json()["id"])
            assert j["status"] == "done", j
            out = tmp / f"d_{j['id']}.mp4"
            out.write_bytes(c.get(f"/api/jobs/{j['id']}/result").content)
            return media.duration(out)

        ref = {"reference": ("f.png", img.read_bytes())}
        assert abs(dur({"mode": "faceswap", "seconds": "12"}, {"target": ("t.mp4", v.read_bytes()), **ref}) - 12) < 0.3
        assert abs(dur({"mode": "faceswap"}, {"target": ("t.mp4", v.read_bytes()), **ref}) - 20) < 0.3   # otomatik: 20 sn sınırı
        assert abs(dur({"mode": "character", "seconds": "15"}, {"target": ("s.mp4", short.read_bytes()), **ref}) - 15) < 0.3  # döngüyle uzatma
        assert abs(dur({"mode": "audio", "seconds": "8", "sync": "false", "fit": "audio"},
                       {"target": ("f.png", img.read_bytes()), "audio": ("a.wav", a.read_bytes())}) - 8) < 0.3
        assert abs(dur({"mode": "audio"}, {"target": ("f.png", img.read_bytes()), "audio": ("a.wav", a.read_bytes())}) - 4) < 0.3
        assert abs(dur({"mode": "t2v", "prompt": "deniz", "seconds": "7"}) - 7) < 0.3
        assert abs(dur({"mode": "i2v", "prompt": "yaklaş", "seconds": "13"}, {"target": ("f.png", img.read_bytes())}) - 13) < 0.3
        assert dur({"mode": "v2v", "prompt": "stil", "seconds": "15"}, {"target": ("t.mp4", v.read_bytes())}) <= 5.3
        assert abs(dur({"mode": "t2v", "prompt": "deniz", "seconds": "60"}) - 20) < 0.3   # üst sınır


def test_modal_queue_mode(monkeypatch):
    """AVS_QUEUE=modal: iş durumu paylaşılan depoda, her iş ayrı 'GPU' çağrısında (burada sahte)."""
    import threading
    from backend.app import config, jobs, remote_queue
    v, img, a = _fixtures()
    fake_store, spawned = {}, []
    monkeypatch.setattr(config, "QUEUE", "modal")
    monkeypatch.setattr(remote_queue, "put", lambda job: fake_store.__setitem__(job["id"], dict(job)))
    monkeypatch.setattr(remote_queue, "get", lambda jid: dict(fake_store[jid]) if jid in fake_store else None)
    events = []
    monkeypatch.setattr(remote_queue, "commit", lambda: events.append("commit"))
    monkeypatch.setattr(remote_queue, "reload", lambda: None)
    monkeypatch.setattr(remote_queue, "store", lambda: fake_store)

    def update(jid, **kw):
        if kw.get("status") == "done":
            events.append("done")
        fake_store[jid].update(kw)
    monkeypatch.setattr(remote_queue, "update", update)

    def spawn(jid, kind="gpu"):
        spawned.append(jid)
        threading.Thread(target=jobs.run_one, args=(jid,)).start()
    monkeypatch.setattr(remote_queue, "spawn", spawn)

    with TestClient(app) as c:
        r = c.post("/api/jobs", data={"consent": "true", "mode": "faceswap", "seconds": "6"},
                   files={"target": ("t.mp4", v.read_bytes()), "reference": ("f.png", img.read_bytes())})
        assert r.status_code == 200, r.text
        j = _wait(c, r.json()["id"])
        assert j["status"] == "done", j
        assert spawned == [j["id"]]
        # dosya önce kaydedilir (commit), sonra "bitti" denir: telefon bozuk video görmesin
        assert events[-2:] == ["commit", "done"], events
        listed = c.get("/api/jobs").json()
        assert listed[0]["id"] == j["id"] and listed[0]["kind"] == "video"
        # zincirleme: önceki çıktıyı kullan
        r = c.post("/api/jobs", data={"consent": "true", "mode": "audio", "target_job": j["id"], "sync": "false"},
                   files={"audio": ("a.wav", a.read_bytes())})
        assert r.status_code == 200, r.text
        assert _wait(c, r.json()["id"])["status"] == "done"
        assert c.get(f"/api/jobs/{r.json()['id']}/result").status_code == 200


def test_modal_failed_gpu_call_surfaces_error(monkeypatch):
    """GPU çağrısı çökerse iş 'sırada' takılı kalmaz, hata olarak görünür."""
    import types
    from backend.app import remote_queue
    store = {"j1": {"id": "j1", "status": "queued", "call_id": "fc-1", "stage": "x"},
             "j2": {"id": "j2", "status": "queued", "call_id": "fc-2", "stage": "x"}}
    monkeypatch.setattr(remote_queue, "get", lambda jid: dict(store[jid]))
    monkeypatch.setattr(remote_queue, "put", lambda job: store.__setitem__(job["id"], job))

    class Call:
        def __init__(self, cid): self.cid = cid
        def get(self, timeout=0):
            if self.cid == "fc-1":
                raise RuntimeError("CUDA out of memory")
            raise TimeoutError()
    fake = types.SimpleNamespace(FunctionCall=types.SimpleNamespace(from_id=Call))
    monkeypatch.setattr(remote_queue, "_modal", lambda: fake)
    j1 = remote_queue.check_call(remote_queue.get("j1"))
    assert j1["status"] == "error" and "CUDA out of memory" in j1["error"]
    assert remote_queue.check_call(remote_queue.get("j2"))["status"] == "queued"


def test_kling_cloud_video(monkeypatch):
    """Kling (fal.ai) yolu: 12 sn istek -> 10+5 sn parça, son kareden devam, birleştirme, 12 sn'ye kırpma."""
    from backend.app import config
    from backend.app.pipelines import cloud
    v, img, _ = _fixtures()
    calls = []

    def fake_run(model, args, progress, lo, hi, limit=1200):
        calls.append((model, args["duration"], "image_url" in args))
        progress(hi)
        return {"video": {"url": f"fake://{len(calls)}"}}

    def fake_download(url, dst):
        n = 10 if calls[-1][1] == "10" else 5
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=24", "-t", str(n),
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(dst)], check=True, capture_output=True)
        return dst

    monkeypatch.setattr(config, "FAL_KEY", "test")
    monkeypatch.setattr(cloud, "_run", fake_run)
    monkeypatch.setattr(cloud, "_download", fake_download)
    with TestClient(app) as c:
        info = c.get("/api/info").json()
        assert info["video_engines"] == ["kling", "wan14", "wan"]
        r = c.post("/api/jobs", data={"mode": "t2v", "consent": "true", "prompt": "sahilde koşan köpek",
                                      "seconds": "12", "video_engine": "kling"})
        j = _wait(c, r.json()["id"])
        assert j["status"] == "done", j
        assert [x[1:] for x in calls] == [("10", False), ("5", True)]
        out = tmp / "kling.mp4"
        out.write_bytes(c.get(f"/api/jobs/{j['id']}/result").content)
        assert abs(media.duration(out) - 12) < 0.5
        calls.clear()
        with open(img, "rb") as f:
            r = c.post("/api/jobs", data={"mode": "i2v", "consent": "true", "prompt": "gülümsesin",
                                          "seconds": "5", "video_engine": "kling"}, files={"target": ("a.png", f)})
        j = _wait(c, r.json()["id"])
        assert j["status"] == "done", j
        assert calls == [(config.FAL_I2V_MODEL, "5", True)]
    monkeypatch.setattr(config, "FAL_KEY", "")
    with TestClient(app) as c:
        r = c.post("/api/jobs", data={"mode": "t2v", "consent": "true", "prompt": "x", "video_engine": "kling"})
        assert r.status_code == 400


def test_wan14_default_and_translation(monkeypatch):
    """Varsayılan video motoru Wan 14B; Modal'da büyük GPU'ya gider; Türkçe tarif çeviriye girer."""
    from backend.app import config, jobs, remote_queue
    from backend.app.pipelines import translate
    assert translate.looks_english("a woman walking on the beach at sunset")
    assert not translate.looks_english("gün batımında sahilde yürüyen kadın")
    seen = []
    monkeypatch.setattr(translate, "to_english", lambda t: seen.append(t) or "a dog running on the beach")
    with TestClient(app) as c:
        info = c.get("/api/info").json()
        assert info["default_video_engine"] == "wan14"
        r = c.post("/api/jobs", data={"mode": "t2v", "consent": "true", "prompt": "sahilde koşan köpek", "seconds": "7"})
        j = _wait(c, r.json()["id"])
        assert j["status"] == "done", j
        assert j["prompt_en"] == "a dog running on the beach" and seen == ["sahilde koşan köpek"]
        out = tmp / "w14.mp4"
        out.write_bytes(c.get(f"/api/jobs/{j['id']}/result").content)
        assert abs(media.duration(out) - 7) < 0.3
    assert jobs.worker_kind("i2v", {"video_engine": "wan14"}) == "big"
    assert jobs.worker_kind("t2v", {"video_engine": "kling"}) == "cpu"
    assert jobs.worker_kind("faceswap", {"video_engine": "wan14"}) == "gpu"
    assert set(remote_queue.FUNCTIONS.values()) == {"run_job", "run_job_big", "run_job_cpu"}


def test_output_aspect_and_resolution():
    """Çıktı oranı (ortadan kırpma) ve çözünürlük (kısa kenar) seçilebilir; Orijinal kaynağı korur."""
    v, img, a = _fixtures()  # v: 320x240

    def size(path):
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                              "stream=width,height", "-of", "csv=p=0", str(path)], capture_output=True, text=True)
        return tuple(int(x) for x in out.stdout.strip().split(","))

    with TestClient(app) as c:
        def run(data, files=None):
            r = c.post("/api/jobs", data={"consent": "true", **data}, files=files or {})
            assert r.status_code == 200, r.text
            j = _wait(c, r.json()["id"])
            assert j["status"] == "done", j
            out = tmp / f"r_{j['id']}.mp4"
            out.write_bytes(c.get(f"/api/jobs/{j['id']}/result").content)
            return size(out)

        ref = {"reference": ("f.png", img.read_bytes())}
        tgt = {"target": ("t.mp4", v.read_bytes())}
        assert run({"mode": "faceswap", "seconds": "2"}, {**tgt, **ref}) == (320, 240)           # orijinal
        assert run({"mode": "faceswap", "seconds": "2", "aspect": "9:16", "resolution": "720"}, {**tgt, **ref}) == (720, 1280)
        assert run({"mode": "faceswap", "seconds": "2", "aspect": "4:5", "resolution": "480"}, {**tgt, **ref}) == (480, 600)
        assert run({"mode": "t2v", "prompt": "deniz", "seconds": "2", "aspect": "1:1", "resolution": "480"}) == (480, 480)
        w, h = run({"mode": "i2v", "prompt": "yaklaş", "seconds": "2", "aspect": "16:9", "resolution": "720"},
                   {"target": ("f.png", img.read_bytes())})
        assert (w, h) == (1280, 720)
        assert c.post("/api/jobs", data={"consent": "true", "mode": "t2v", "prompt": "x", "resolution": "4k"}).status_code == 400
