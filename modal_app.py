"""avatar-ses'i Modal'da çalıştırır: kalıcı https adresi, kullanıldıkça açılan GPU.

  web       : arayüz + API, ucuz CPU konteyneri, kalıcı adres (https://<hesap>--avatar-ses-web.modal.run)
  run_job   : her iş için açılan GPU (L4 → A10 → L40S, 24 GB+) konteyneri; iş bitince kapanır (boşta ücret yok)
  run_job_big: kaliteli video (Wan 14B) için H100 → A100-80GB → L40S
  run_job_cpu: bulut API'leriyle yapılan işler (Kling), GPU açmaz
  download  : modelleri bir kez "avatar-ses-models" deposuna indirir
  purge     : 6 saatte bir süresi dolan dosyaları siler

Kurulum (bilgisayar gerekmez): README'deki "Modal ile yayınlama" adımları (GitHub Actions).
Elle:   pip install modal && modal setup
        modal secret create avatar-ses AVS_ACCESS_TOKEN=uzun-bir-sifre
        modal run modal_app.py::download      # bir kez, ~30-60 dk
        modal deploy modal_app.py
"""
import os

import modal

APP_NAME = "avatar-ses"
# Sırayla denenir: L4 boşta yoksa A10, o da yoksa L40S (hepsi 24 GB+). Tek bir GPU türü
# beklemek işi dakikalarca "sırada" bırakabiliyordu.
GPU = os.environ.get("AVS_MODAL_GPU", "L4,A10,L40S").split(",")
# Wan 14B videosu için büyük GPU: H100 en hızlısı (klip başına en ucuz), yoksa A100-80GB, o da yoksa L40S
BIG_GPU = os.environ.get("AVS_MODAL_BIG_GPU", "H100,A100-80GB,L40S").split(",")

app = modal.App(APP_NAME)
models_vol = modal.Volume.from_name("avatar-ses-models", create_if_missing=True)
data_vol = modal.Volume.from_name("avatar-ses-data", create_if_missing=True)
secret = modal.Secret.from_name("avatar-ses")

ENV = {
    "AVS_ROOT": "/app",
    "AVS_DATA_DIR": "/data",
    "AVS_MODELS_DIR": "/models",
    "AVS_THIRD_PARTY_DIR": "/models/third_party",
    "AVS_QUEUE": "modal",
    "AVS_WORK_DIR": "/tmp/avs-work",
    "AVS_MOCK": "auto",            # indirilmemiş model olursa o özellik MOCK çalışır
    "AVS_DTYPE": "bfloat16",       # L4/L40S/A100 destekler
    "AVS_T2I_MODEL": "flux",       # tarife sadık görsel (ve metinden videonun ilk karesi)
    "AVS_EDIT_MODEL": "pix2pix",
    "AVS_VIDEO_LONG_SIDE": "832",  # ~480p; 1280 = 720p (daha yavaş, daha pahalı)
    "AVS_VIDEO_STEPS": "30",
    "AVS_VIDEO_ENGINE": "wan14",   # kaliteli video: Wan2.2-I2V-A14B (run_job_big)
    "AVS_VIDEO14_AREA": str(832 * 480),
    "AVS_VIDEO14_STEPS": "40",
    "AVS_OUTPUT_TTL_HOURS": "48",
    "AVS_LIVEPORTRAIT_PYTHON": "/venvs/liveportrait/bin/python",
    "AVS_LATENTSYNC_PYTHON": "/venvs/latentsync/bin/python",
    "AVS_WAV2LIP_PYTHON": "/venvs/wav2lip/bin/python",
    "AVS_LIPSYNC_ENGINE": "latentsync",  # varsayılan: LatentSync 1.5 (en net); Wav2Lip arayüzden seçilebilir
    "COQUI_TOS_AGREED": "1",
    "HF_HUB_DISABLE_PROGRESS_BARS": "1",
    "HF_HOME": "/models/.hf",
}

image = (
    modal.Image.from_registry("nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04", add_python="3.11")
    # clang: Modal'ın Python'u clang ile derlenmiş; insightface gibi C++ uzantıları clang++ ile derlenir
    .apt_install("ffmpeg", "git", "curl", "unzip", "build-essential", "clang", "libgl1", "libglib2.0-0",
                 "fonts-dejavu-core")
    .pip_install("uv")
    .run_commands("uv pip install --system --compile-bytecode "
                  "'fastapi>=0.110' 'uvicorn[standard]>=0.29' 'python-multipart>=0.0.9' "
                  "'opencv-python-headless>=4.9' 'insightface==0.7.3' 'onnxruntime-gpu>=1.19' "
                  "'torch>=2.4' 'torchaudio>=2.4' 'coqui-tts>=0.24' 'diffusers>=0.35' 'transformers>=4.51' "
                  "'accelerate>=1.0' sentencepiece protobuf ftfy 'imageio[ffmpeg]' huggingface_hub modal")
    # LivePortrait ve LatentSync kendi sürüm gereksinimleriyle ayrı ortamlarda (Python 3.10).
    # uv'nin kendi Python'u kullanılır: sistemdeki 3.10'da derleme için gereken Python.h yok.
    .run_commands(
        "git clone -q --depth 1 https://github.com/KwaiVGI/LivePortrait /opt/src/LivePortrait",
        "git clone -q --depth 1 https://github.com/bytedance/LatentSync /opt/src/LatentSync",
        "UV_PYTHON_PREFERENCE=only-managed uv venv -q --python 3.10 /venvs/liveportrait && "
        "VIRTUAL_ENV=/venvs/liveportrait uv pip install -q -r /opt/src/LivePortrait/requirements.txt",
        "UV_PYTHON_PREFERENCE=only-managed uv venv -q --python 3.10 /venvs/latentsync && "
        "VIRTUAL_ENV=/venvs/latentsync uv pip install -q -r /opt/src/LatentSync/requirements.txt",
    )
    .run_commands(
        # Wav2Lip eski kütüphaneler ister: librosa 0.9 (konumsal mel argümanları), numpy < 1.24 (np.int)
        "UV_PYTHON_PREFERENCE=only-managed uv venv -q --python 3.10 /venvs/wav2lip && "
        "VIRTUAL_ENV=/venvs/wav2lip uv pip install -q --index-strategy unsafe-best-match "
        "--extra-index-url https://download.pytorch.org/whl/cu121 "
        "'torch==2.4.1' 'numpy==1.23.5' 'librosa==0.9.2' 'numba==0.58.1' 'scipy<1.12' "
        "'opencv-python-headless==4.8.1.78' tqdm 'setuptools<70'",  # librosa 0.9 pkg_resources ister
        "/venvs/wav2lip/bin/python -c 'import librosa, cv2, torch, scipy, numba, tqdm'",
    )
    .env(ENV)
    .add_local_dir("backend", "/app/backend", ignore=["**/__pycache__"])
    .add_local_dir("frontend", "/app/frontend")
    .add_local_dir("scripts", "/app/scripts")
)

VOLUMES = {"/models": models_vol, "/data": data_vol}


@app.function(image=image, volumes=VOLUMES, secrets=[secret], cpu=1.0, memory=2048,
              scaledown_window=300, timeout=900)
@modal.concurrent(max_inputs=50)
@modal.asgi_app()
def web():
    import sys
    sys.path.insert(0, "/app")
    from backend.app.main import app as fastapi_app
    return fastapi_app


def _run(job_id: str, gpu: bool = True):
    import sys
    import time
    sys.path.insert(0, "/app")
    from backend.app import jobs, remote_queue
    if gpu:
        remote_queue.update(job_id, stage="GPU açıldı, dosyalar hazırlanıyor", gpu_started=time.time())
    data_vol.reload()  # web konteynerinin kaydettiği girdileri gör
    jobs.run_one(job_id)
    data_vol.commit()  # çıktıyı web konteynerine görünür yap


# memory: FLUX offload ile ~34 GB RAM ister
@app.function(image=image, volumes=VOLUMES, secrets=[secret], gpu=GPU, cpu=4.0, memory=49152,
              timeout=2 * 3600, scaledown_window=60)
def run_job(job_id: str):
    _run(job_id)


# Wan 14B: iki 14B uzman + metin kodlayıcı ~70 GB; offload ile RAM'de bekler, sırayla GPU'ya geçer
@app.function(image=image, volumes=VOLUMES, secrets=[secret], gpu=BIG_GPU, cpu=8.0, memory=98304,
              timeout=3 * 3600, scaledown_window=60)
def run_job_big(job_id: str):
    _run(job_id)


@app.function(image=image, volumes=VOLUMES, secrets=[secret], cpu=1.0, memory=2048,
              timeout=3600, scaledown_window=60)
def run_job_cpu(job_id: str):
    """Bulut API'leriyle yapılan işler (ör. Kling videosu): GPU açmaz, beklemesi yok."""
    _run(job_id, gpu=False)


@app.function(image=image, volumes=VOLUMES, cpu=2.0, memory=4096, timeout=4 * 3600)
def download(features: str = "swap,character,lipsync,tts,image,edit,video,flux,wan14,wav2lip"):
    """Modelleri kalıcı depoya indirir. Tekrar çalıştırılırsa yalnızca eksikleri indirir."""
    import subprocess
    want = set(features.split(","))
    args = ["--free"] + [f"--no-{f}" for f in
                         ("swap", "character", "lipsync", "tts", "image", "edit", "video") if f not in want]
    args += [f"--with-{f}" for f in ("flux", "wan14", "wav2lip") if f in want]
    subprocess.run(["bash", "/app/scripts/download_models.sh", *args], check=True, cwd="/app")
    models_vol.commit()
    print("Modeller hazır.")


@app.function(image=image, volumes=VOLUMES, schedule=modal.Period(hours=6), timeout=600)
def purge():
    import sys
    sys.path.insert(0, "/app")
    data_vol.reload()
    from backend.app import safety
    print("silinen:", safety.purge_expired())
    data_vol.commit()
