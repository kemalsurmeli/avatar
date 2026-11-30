"""Yayındaki siteye gerçek bir metinden-video işi gönderir ve bitene kadar durumunu yazdırır.
Kullanım: AVS_ACCESS_TOKEN=... python scripts/smoke_job.py <site-adresi> "<tarif>" [saniye]"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

base, prompt = sys.argv[1].rstrip("/"), sys.argv[2]
seconds = sys.argv[3] if len(sys.argv) > 3 else "5"
H = {"X-Access-Token": os.environ.get("AVS_ACCESS_TOKEN", "")}


def call(path, data=None):
    req = urllib.request.Request(base + path, headers=H,
                                 data=urllib.parse.urlencode(data).encode() if data else None)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


print("site:", base, "| motorlar:", call("/api/info").get("video_engines"))
def wait(job):
    t0 = time.time()
    while time.time() - t0 < 1800:
        j = call(f"/api/jobs/{job}")
        if j["status"] in ("done", "error"):
            return j
        time.sleep(10)
    sys.exit("zaman aşımı")


if prompt.startswith("is:"):  # var olan işin çıktısını indir: "is:<id>"
    job = prompt[3:]
elif prompt.startswith("dudak"):
    # Dudak senkronizasyonu denemesi: önce yüz görseli üretilir, sonra ona Türkçe ses konuşturulur.
    # "dudak:<söylenecek metin>" ya da motor seçerek "dudak-wav2lip:<metin>"
    head, _, said = prompt.partition(":")
    engine = head[6:] if head.startswith("dudak-") else ""
    print("dudak motorları:", call("/api/info").get("lipsync_engines"), flush=True)
    face = call("/api/jobs", {"mode": "t2i", "consent": "true", "aspect": "1:1",
                              "prompt": "close-up portrait photo of a smiling man looking straight at the camera, "
                                        "neutral background, natural light"})["id"]
    f = wait(face)
    print("yüz görseli:", face, f["status"], f.get("error") or "", flush=True)
    if f["status"] != "done":
        sys.exit(1)
    # Sitedeki akışın aynısı: ses dosyası yüklenir (espeak-ng ile Türkçe konuşma üretilir)
    import subprocess
    import uuid
    subprocess.run(["espeak-ng", "-v", "tr", "-s", "150", "-w", "konusma.wav", said.strip()], check=True)
    fields = {"mode": "lipsync", "consent": "true", "target_job": face, "sync": "true", "lipsync_engine": engine}
    b = uuid.uuid4().hex
    body = b"".join(f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
                    for k, v in fields.items())
    body += (f"--{b}\r\nContent-Disposition: form-data; name=\"audio\"; filename=\"konusma.wav\"\r\n"
             "Content-Type: audio/wav\r\n\r\n").encode() + open("konusma.wav", "rb").read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(base + "/api/jobs", data=body,
                                 headers={**H, "Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        job = json.loads(r.read())["id"]
else:
    job = call("/api/jobs", {"mode": "t2v", "consent": "true", "prompt": prompt, "seconds": seconds})["id"]
print("iş:", job, flush=True)
last, t0 = None, time.time()
while time.time() - t0 < 3600:
    j = call(f"/api/jobs/{job}")
    line = f"{j['status']} | {j.get('stage')} | %{round(100 * (j.get('progress') or 0))} | çeviri: {j.get('prompt_en')}"
    if line != last:
        print(f"[{int(time.time() - t0)} sn] {line}", flush=True)
        last = line
    if j["status"] in ("done", "error"):
        print("hata:" if j["status"] == "error" else "bitti:", j.get("error") or j.get("output_kind"))
        if j["status"] == "done":
            req = urllib.request.Request(f"{base}/api/jobs/{job}/result", headers=H)
            with urllib.request.urlopen(req, timeout=300) as r, open("deneme.mp4", "wb") as f:
                f.write(r.read())
        sys.exit(1 if j["status"] == "error" else 0)
    time.sleep(10)
sys.exit("zaman aşımı")
