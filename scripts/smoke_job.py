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
if prompt.startswith("is:"):  # var olan işin çıktısını indir: "is:<id>"
    job = prompt[3:]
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
