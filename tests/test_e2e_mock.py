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
