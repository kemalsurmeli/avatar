# GPU imajı. Modeller imaja gömülmez; ./models ve ./third_party birim olarak bağlanır.
FROM nvidia/cuda:12.1.1-cudnn8-runtime-ubuntu22.04
ENV DEBIAN_FRONTEND=noninteractive PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get install -y --no-install-recommends \
      python3.10 python3.10-venv python3-pip ffmpeg git curl unzip fonts-dejavu-core libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip3 install --extra-index-url https://download.pytorch.org/whl/cu121 -r requirements.txt
COPY scripts/ scripts/
COPY backend/ backend/
COPY frontend/ frontend/
ENV AVS_ROOT=/app AVS_MOCK=auto \
    AVS_LIVEPORTRAIT_PYTHON=/venvs/liveportrait/bin/python \
    AVS_LATENTSYNC_PYTHON=/venvs/latentsync/bin/python
EXPOSE 8000
# Harici depoların bağımlılıkları ilk açılışta ayrı venv'lere kurulur (torch sürüm çakışmalarını önler)
CMD bash scripts/setup_envs.sh && python3 -m uvicorn backend.app.main:app --host 0.0.0.0 --port 8000
