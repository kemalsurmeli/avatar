"""Wav2Lip ağırlıklarını indirir: wav2lip_gan.pth ve yüz bulucu s3fd.pth.
Resmi bağlantılar (SharePoint) artık çalışmadığı için Hugging Face'teki aynalar sırayla denenir;
hiçbiri yoksa Hugging Face'te "wav2lip" araması yapılıp boyutu doğru olan ilk dosya alınır.
Kullanım: python scripts/get_wav2lip.py <Wav2Lip_klasoru>"""
import os
import shutil
import sys
import urllib.request
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
from huggingface_hub import HfApi, hf_hub_download  # noqa: E402

repo = Path(sys.argv[1])
api = HfApi()
# (dosya adı, hedef, beklenen en küçük boyut MB, bilinen aynalar [(repo, yol)])
WANT = [
    ("wav2lip_gan.pth", repo / "checkpoints" / "wav2lip_gan.pth", 400, [
        ("camenduru/Wav2Lip", "checkpoints/wav2lip_gan.pth"),
        ("Nekochu/Wav2Lip", "wav2lip_gan.pth"),
        ("numz/wav2lip_studio", "Wav2lip/wav2lip_gan.pth"),
    ]),
    ("s3fd.pth", repo / "face_detection" / "detection" / "sfd" / "s3fd.pth", 80, [
        ("camenduru/Wav2Lip", "face_detection/detection/sfd/s3fd.pth"),
        ("Nekochu/Wav2Lip", "s3fd.pth"),
        ("numz/wav2lip_studio", "Wav2lip/s3fd.pth"),
    ]),
]
# s3fd, face_alignment'ın resmi yüz bulucusuyla aynı ağırlıklar
S3FD_URL = "https://www.adrianbulat.com/downloads/python-fan/s3fd-619a316812.pth"


def ok(p: Path, min_mb: int) -> bool:
    return p.exists() and p.stat().st_size > min_mb * 1e6


def fetch(repo_id: str, path: str, dst: Path) -> bool:
    try:
        f = hf_hub_download(repo_id, path, local_dir=dst.parent / ".dl")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(f, dst)
        shutil.rmtree(dst.parent / ".dl", ignore_errors=True)
        print(f"indirildi: {repo_id}/{path} -> {dst}", flush=True)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"  {repo_id}/{path}: {type(e).__name__}", flush=True)
        return False


def search(name: str):
    for m in api.list_models(search="wav2lip", limit=60):
        try:
            files = api.list_repo_files(m.id)
        except Exception:  # noqa: BLE001
            continue
        for f in files:
            if f.split("/")[-1] == name:
                yield m.id, f


failed = []
for name, dst, min_mb, mirrors in WANT:
    if ok(dst, min_mb):
        print("zaten var:", dst); continue
    done = any(fetch(r, p, dst) and ok(dst, min_mb) for r, p in mirrors)
    if not done and name == "s3fd.pth":
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            urllib.request.urlretrieve(S3FD_URL, dst)
            done = ok(dst, min_mb)
        except Exception as e:  # noqa: BLE001
            print("  s3fd adresi:", type(e).__name__)
    if not done:
        print(f"{name}: aynalar olmadı, Hugging Face'te aranıyor…", flush=True)
        for r, p in search(name):
            if fetch(r, p, dst) and ok(dst, min_mb):
                done = True; break
            dst.unlink(missing_ok=True)
    if not done:
        failed.append(name)
if failed:
    sys.exit("!! indirilemedi: " + ", ".join(failed))
print("Wav2Lip hazır.")
