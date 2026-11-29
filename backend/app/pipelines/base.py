import shutil
from pathlib import Path

import cv2

from .. import config


class PipelineUnavailable(RuntimeError):
    """Model ya da bağımlılık kurulu değil."""


def use_mock(required: list[Path]) -> bool:
    if config.MOCK_MODE == "1":
        return True
    missing = [p for p in required if not p.exists()]
    if not missing:
        return False
    if config.MOCK_MODE == "auto":
        return True
    raise PipelineUnavailable(
        "Eksik model/kaynak: " + ", ".join(str(p) for p in missing)
        + " — scripts/download_models.sh çalıştırın."
    )


def mock_overlay(src_video: Path, dst: Path, label: str, inset: Path | None = None) -> Path:
    """Model yokken: videoyu 'MOCK' etiketi ve (varsa) referans küçük resmiyle kopyalar."""
    cap = cv2.VideoCapture(str(src_video))
    fps = cap.get(cv2.CAP_PROP_FPS) or config.OUTPUT_FPS
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    thumb = None
    if inset is not None and inset.exists():
        img = cv2.imread(str(inset))
        if img is not None:
            s = max(1, h // 4)
            thumb = cv2.resize(img, (int(img.shape[1] * s / img.shape[0]) or 1, s))
    tmp = dst.with_suffix(".noaudio.mp4")
    out = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if thumb is not None and thumb.shape[1] < w:
            frame[10:10 + thumb.shape[0], 10:10 + thumb.shape[1]] = thumb
        cv2.putText(frame, f"MOCK: {label}", (10, h - 20), cv2.FONT_HERSHEY_SIMPLEX,
                    max(0.5, h / 600), (0, 255, 255), 2, cv2.LINE_AA)
        out.write(frame)
    cap.release()
    out.release()
    shutil.move(tmp, dst)
    return dst
