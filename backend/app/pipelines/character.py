"""Karakter (avatar) değiştirme: LivePortrait ile referans karakter görselini/videosunu,
sürücü videodaki baş hareketi ve mimiklerle canlandırır. (MIT lisanslı kod;
yüz algılama için InsightFace modelleri kullanır.)

Kurulum: scripts/download_models.sh -> third_party/LivePortrait
"""
import shutil
import subprocess
import sys
from pathlib import Path

from .. import config
from .base import mock_overlay, use_mock

LP_DIR = config.THIRD_PARTY_DIR / "LivePortrait"
LP_WEIGHTS = LP_DIR / "pretrained_weights" / "liveportrait"


def run(driving_video: Path, character: Path, dst: Path, progress=lambda p: None,
        animal: bool = False) -> Path:
    """character: avatar görseli (veya videosu). driving_video: hareketi veren kaynak video."""
    if use_mock([LP_DIR / "inference.py", LP_WEIGHTS]):
        return mock_overlay(driving_video, dst, "character", inset=character)

    out_dir = dst.parent / "lp_out"
    out_dir.mkdir(exist_ok=True)
    script = "inference_animals.py" if animal else "inference.py"
    cmd = [config.LIVEPORTRAIT_PYTHON or sys.executable, script, "-s", str(character), "-d", str(driving_video),
           "-o", str(out_dir), "--flag-crop-driving-video"]
    progress(0.1)
    proc = subprocess.run(cmd, cwd=LP_DIR, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError("LivePortrait hatası:\n" + proc.stderr[-2000:])
    # LivePortrait iki çıktı üretir: '<s>--<d>.mp4' ve yan yana '_concat.mp4'
    results = sorted(p for p in out_dir.glob("*.mp4") if not p.stem.endswith("_concat"))
    if not results:
        raise RuntimeError("LivePortrait çıktı üretmedi.")
    shutil.move(results[-1], dst)
    shutil.rmtree(out_dir, ignore_errors=True)
    return dst
