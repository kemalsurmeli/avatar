"""Yüz değiştirme: InsightFace (buffalo_l) yüz analizi + inswapper_128 ONNX.
İsteğe bağlı GFPGAN ile yüz iyileştirme. Tamamen yerel çalışır.

NOT (lisans): inswapper_128 ve buffalo_l modelleri InsightFace tarafından
yalnızca ticari olmayan araştırma kullanımı için yayınlanmıştır.
"""
from pathlib import Path

import cv2

from .. import config
from .base import mock_overlay, use_mock

SWAPPER = config.MODELS_DIR / "inswapper_128.onnx"
INSIGHTFACE_ROOT = config.MODELS_DIR / "insightface"  # models/insightface/models/buffalo_l
GFPGAN = config.MODELS_DIR / "GFPGANv1.4.pth"

_cache: dict = {}


def _load():
    if "app" not in _cache:
        import insightface
        from insightface.app import FaceAnalysis

        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if config.DEVICE == "cuda" \
            else ["CPUExecutionProvider"]
        app = FaceAnalysis(name="buffalo_l", root=str(INSIGHTFACE_ROOT), providers=providers)
        app.prepare(ctx_id=0 if config.DEVICE == "cuda" else -1, det_size=(640, 640))
        _cache["app"] = app
        _cache["swapper"] = insightface.model_zoo.get_model(str(SWAPPER), providers=providers)
        if GFPGAN.exists():
            try:
                from gfpgan import GFPGANer
                _cache["enhancer"] = GFPGANer(model_path=str(GFPGAN), upscale=1, arch="clean",
                                              channel_multiplier=2, device=config.DEVICE)
            except Exception:  # iyileştirici opsiyonel
                _cache["enhancer"] = None
    return _cache["app"], _cache["swapper"], _cache.get("enhancer")


def _source_face(app, source_path: Path):
    img = cv2.imread(str(source_path))
    if img is None:  # kaynak video ise ilk yüz bulunan kareyi kullan
        cap = cv2.VideoCapture(str(source_path))
        for _ in range(int(config.OUTPUT_FPS * 5)):
            ok, frame = cap.read()
            if not ok:
                break
            faces = app.get(frame)
            if faces:
                cap.release()
                return max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))
        cap.release()
        raise ValueError("Referans dosyada yüz bulunamadı.")
    faces = app.get(img)
    if not faces:
        raise ValueError("Referans görselde yüz bulunamadı.")
    return max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))


def run(target_video: Path, source_face: Path, dst: Path, progress=lambda p: None,
        all_faces: bool = False, enhance: bool = True) -> Path:
    """target_video içindeki yüz(ler)i source_face'teki yüzle değiştirir. Ses eklenmez."""
    if use_mock([SWAPPER, INSIGHTFACE_ROOT / "models" / "buffalo_l"]):
        return mock_overlay(target_video, dst, "faceswap", inset=source_face)

    app, swapper, enhancer = _load()
    src = _source_face(app, source_face)
    cap = cv2.VideoCapture(str(target_video))
    fps = cap.get(cv2.CAP_PROP_FPS) or config.OUTPUT_FPS
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    out = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        faces = app.get(frame)
        if faces:
            if not all_faces:
                faces = [max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))]
            for f in faces:
                frame = swapper.get(frame, f, src, paste_back=True)
            if enhance and enhancer is not None:
                _, _, frame = enhancer.enhance(frame, has_aligned=False, only_center_face=not all_faces,
                                               paste_back=True)
        out.write(frame)
        i += 1
        if i % 10 == 0:
            progress(min(0.99, i / total))
    cap.release()
    out.release()
    return dst


def run_image(target_image: Path, source_face: Path, dst: Path, all_faces: bool = False,
              enhance: bool = True) -> Path:
    """Tek bir fotoğraftaki yüz(ler)i değiştirir; çıktı görseldir."""
    if use_mock([SWAPPER, INSIGHTFACE_ROOT / "models" / "buffalo_l"]):
        img, ref = cv2.imread(str(target_image)), cv2.imread(str(source_face))
        if ref is not None:
            s = max(1, img.shape[0] // 4)
            ref = cv2.resize(ref, (max(1, ref.shape[1] * s // ref.shape[0]), s))
            if ref.shape[1] < img.shape[1]:
                img[10:10 + s, 10:10 + ref.shape[1]] = ref
        cv2.putText(img, "MOCK: faceswap", (10, img.shape[0] - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                    (0, 255, 255), 2, cv2.LINE_AA)
        cv2.imwrite(str(dst), img)
        return dst
    app, swapper, enhancer = _load()
    src = _source_face(app, source_face)
    frame = cv2.imread(str(target_image))
    faces = app.get(frame)
    if not faces:
        raise ValueError("Hedef görselde yüz bulunamadı.")
    if not all_faces:
        faces = [max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))]
    for f in faces:
        frame = swapper.get(frame, f, src, paste_back=True)
    if enhance and enhancer is not None:
        _, _, frame = enhancer.enhance(frame, has_aligned=False, only_center_face=not all_faces, paste_back=True)
    cv2.imwrite(str(dst), frame)
    return dst
