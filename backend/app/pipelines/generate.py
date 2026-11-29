"""Tarifle (prompt) üretim hatları. Tümü yerel, açık ağırlıklı modellerle diffusers üzerinden çalışır.

  metinden görsel     : FLUX.1-schnell (Apache-2.0), 4 adım, ~12 GB VRAM (CPU offload ile)
  tarifle görsel düzen: Qwen-Image-Edit (Apache-2.0), ~24 GB VRAM + 64 GB RAM (offload ile)
  görselden video     : Wan2.2-TI2V-5B (Apache-2.0), 720p/24fps, ~24 GB VRAM (offload ile daha az)
  metinden video      : Wan2.2-TI2V-5B
  videoyu tarifle değiştir (deneysel): Wan2.2-TI2V-5B video-to-video

Wan tek seferde ~5 sn üretir. Daha uzun videolar (en fazla 20 sn), her parçanın son karesinden
bir sonrakini başlatarak zincirlenir. Uzadıkça tutarlılık azalabilir.
"""
import math
import subprocess
from pathlib import Path

from .. import config
from .base import use_mock

FLUX_DIR = config.MODELS_DIR / "FLUX.1-schnell"
QWEN_EDIT_DIR = config.MODELS_DIR / "Qwen-Image-Edit"
SDXL_DIR = config.MODELS_DIR / "sdxl-base-1.0"           # hafif: ~7 GB, T4'te çalışır
PIX2PIX_DIR = config.MODELS_DIR / "instruct-pix2pix"     # hafif düzenleme: ~3 GB
WAN_DIR = config.MODELS_DIR / "Wan2.2-TI2V-5B-Diffusers"

WAN_FPS = 24
WAN_SEGMENT_FRAMES = 121  # 4k+1, ~5 sn
V2V_MAX_SECONDS = 5.0     # video-to-video tek parça işler
NEGATIVE = ("blurry, low quality, distorted face, extra fingers, deformed, watermark, text, "
            "static, overexposed, jpeg artifacts")

_cache: dict = {}


def _dtype():
    import torch
    if config.DEVICE != "cuda":
        return torch.float32
    return getattr(torch, config.DTYPE)


def _place(pipe):
    if config.DEVICE == "cuda":
        pipe.enable_model_cpu_offload()  # VRAM'i düşük tutar
    return pipe


def _size(aspect: str, long_side: int) -> tuple[int, int]:
    """'16:9' | '9:16' | '1:1' | '4:3' | '3:4' -> 16'nın katı (genişlik, yükseklik)."""
    a, b = (int(x) for x in aspect.split(":"))
    if a >= b:
        w, h = long_side, long_side * b / a
    else:
        w, h = long_side * a / b, long_side
    return int(w) // 32 * 32, int(h) // 32 * 32


def _seed(seed: int | None):
    import torch
    return torch.Generator("cpu").manual_seed(seed) if seed is not None and seed >= 0 else None


# ---------------------------------------------------------------- görsel

def text_to_image(prompt: str, dst: Path, aspect: str = "1:1", seed: int | None = None) -> Path:
    w, h = _size(aspect, 1024)
    if config.T2I_MODEL == "sdxl":
        if use_mock([SDXL_DIR / "model_index.json"]):
            return _mock_image(prompt, dst, w, h)
        if "sdxl" not in _cache:
            from diffusers import StableDiffusionXLPipeline
            _cache["sdxl"] = _place(StableDiffusionXLPipeline.from_pretrained(
                SDXL_DIR, torch_dtype=_dtype(), use_safetensors=True,
                variant="fp16" if config.DTYPE == "float16" else None))
        img = _cache["sdxl"](prompt, negative_prompt=NEGATIVE, width=w, height=h, num_inference_steps=28,
                             guidance_scale=6.0, generator=_seed(seed)).images[0]
        img.save(dst)
        return dst
    if use_mock([FLUX_DIR / "model_index.json"]):
        return _mock_image(prompt, dst, w, h)
    if "flux" not in _cache:
        from diffusers import FluxPipeline
        _cache["flux"] = _place(FluxPipeline.from_pretrained(FLUX_DIR, torch_dtype=_dtype()))
    img = _cache["flux"](prompt, width=w, height=h, num_inference_steps=4, guidance_scale=0.0,
                         max_sequence_length=256, generator=_seed(seed)).images[0]
    img.save(dst)
    return dst


def edit_image(image: Path, prompt: str, dst: Path, seed: int | None = None) -> Path:
    """Görseli tarife göre düzenler: 'arka planı gece yap', 'kırmızı ceket giydir', 'anime stiline çevir'..."""
    if config.EDIT_MODEL == "pix2pix":
        if use_mock([PIX2PIX_DIR / "model_index.json"]):
            return _mock_image(prompt, dst, base=image)
        if "pix2pix" not in _cache:
            from diffusers import StableDiffusionInstructPix2PixPipeline
            has_fp16 = any((PIX2PIX_DIR / "unet").glob("*.fp16.safetensors"))
            _cache["pix2pix"] = _place(StableDiffusionInstructPix2PixPipeline.from_pretrained(
                PIX2PIX_DIR, torch_dtype=_dtype(), safety_checker=None, requires_safety_checker=False,
                variant="fp16" if has_fp16 else None))
        from PIL import Image
        src = Image.open(image).convert("RGB")
        src.thumbnail((768, 768))
        out = _cache["pix2pix"](prompt, image=src, num_inference_steps=30, image_guidance_scale=1.5,
                                guidance_scale=7.5, generator=_seed(seed)).images[0]
        out.save(dst)
        return dst
    if use_mock([QWEN_EDIT_DIR / "model_index.json"]):
        return _mock_image(prompt, dst, base=image)
    if "qwen_edit" not in _cache:
        from diffusers import QwenImageEditPipeline
        _cache["qwen_edit"] = _place(QwenImageEditPipeline.from_pretrained(QWEN_EDIT_DIR, torch_dtype=_dtype()))
    from PIL import Image
    src = Image.open(image).convert("RGB")
    out = _cache["qwen_edit"](image=src, prompt=prompt, negative_prompt=" ", true_cfg_scale=4.0,
                              num_inference_steps=40, generator=_seed(seed)).images[0]
    out.save(dst)
    return dst


# ---------------------------------------------------------------- video

def _wan(kind: str):
    key = f"wan_{kind}"
    if key not in _cache:
        import torch
        from diffusers import AutoencoderKLWan, WanImageToVideoPipeline, WanPipeline, WanVideoToVideoPipeline
        vae = AutoencoderKLWan.from_pretrained(WAN_DIR, subfolder="vae", torch_dtype=torch.float32)
        cls = {"t2v": WanPipeline, "i2v": WanImageToVideoPipeline, "v2v": WanVideoToVideoPipeline}[kind]
        _cache[key] = _place(cls.from_pretrained(WAN_DIR, vae=vae, torch_dtype=_dtype()))
    return _cache[key]


def _step_cb(progress, lo: float, hi: float, steps: int):
    """diffusers adım geri çağrısı: her gürültü giderme adımında ilerlemeyi bildirir."""
    def cb(pipe, step, timestep, kwargs):
        progress(lo + (hi - lo) * (step + 1) / max(steps, 1))
        return kwargs
    return cb


def _segments(seconds: float) -> int:
    seconds = min(max(seconds, 2.0), config.MAX_SECONDS)
    # Yukarı yuvarlanır; fazlası son adımda istenen süreye kırpılır
    return max(1, math.ceil(seconds / (WAN_SEGMENT_FRAMES / WAN_FPS) - 0.05))


def _concat(parts: list[Path], dst: Path) -> Path:
    lst = dst.with_suffix(".txt")
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(dst)],
                   check=True, capture_output=True)
    return dst


def _last_frame(video: Path, dst: Path) -> Path:
    subprocess.run(["ffmpeg", "-y", "-sseof", "-0.1", "-i", str(video), "-frames:v", "1", "-update", "1", str(dst)],
                   check=True, capture_output=True)
    return dst


def image_to_video(image: Path, prompt: str, dst: Path, seconds: float = 5, seed: int | None = None,
                   progress=lambda p: None) -> Path:
    """Görseli tarife göre canlandırır. 5 sn'den uzunsa parçaları son kareden devam ettirerek birleştirir."""
    if use_mock([WAN_DIR / "model_index.json"]):
        return _mock_video(image, dst, seconds)
    from diffusers.utils import export_to_video
    from PIL import Image
    progress(0.01)  # model yükleniyor
    pipe = _wan("i2v")
    n = _segments(seconds)
    parts, start = [], Image.open(image).convert("RGB")
    w, h = _size("16:9" if start.width >= start.height else "9:16", config.VIDEO_LONG_SIDE)
    for i in range(n):
        frames = pipe(image=start.resize((w, h)), prompt=prompt, negative_prompt=NEGATIVE, width=w, height=h,
                      num_frames=WAN_SEGMENT_FRAMES, guidance_scale=5.0, num_inference_steps=config.VIDEO_STEPS,
                      generator=_seed(None if seed is None else seed + i),
                      callback_on_step_end=_step_cb(progress, 0.02 + 0.97 * i / n, 0.02 + 0.97 * (i + 1) / n,
                                                    config.VIDEO_STEPS)).frames[0]
        part = dst.parent / f"seg{i}.mp4"
        export_to_video(frames, str(part), fps=WAN_FPS)
        parts.append(part)
        start = Image.open(_last_frame(part, dst.parent / f"seg{i}.png")).convert("RGB")
        progress((i + 1) / n)
    return _concat(parts, dst) if n > 1 else parts[0].rename(dst)


def text_to_video(prompt: str, dst: Path, seconds: float = 5, aspect: str = "16:9", seed: int | None = None,
                  progress=lambda p: None) -> Path:
    if use_mock([WAN_DIR / "model_index.json"]):
        img = _mock_image(prompt, dst.with_suffix(".png"), *_size(aspect, 1280))
        return _mock_video(img, dst, seconds)
    from diffusers.utils import export_to_video
    w, h = _size(aspect, config.VIDEO_LONG_SIDE)
    n = _segments(seconds)
    progress(0.01)  # model yükleniyor
    frames = _wan("t2v")(prompt=prompt, negative_prompt=NEGATIVE, width=w, height=h,
                         num_frames=WAN_SEGMENT_FRAMES, guidance_scale=5.0, num_inference_steps=config.VIDEO_STEPS,
                         generator=_seed(seed),
                         callback_on_step_end=_step_cb(progress, 0.02, 0.02 + 0.97 / n, config.VIDEO_STEPS)).frames[0]
    first = dst.parent / "t2v_first.mp4"
    export_to_video(frames, str(first), fps=WAN_FPS)
    if _segments(seconds) == 1:
        return first.rename(dst)
    base = 0.02 + 0.97 / n
    rest = image_to_video(_last_frame(first, dst.parent / "t2v_last.png"), prompt, dst.parent / "t2v_rest.mp4",
                          seconds - WAN_SEGMENT_FRAMES / WAN_FPS, seed,
                          lambda x: progress(base + (1 - base) * x))
    return _concat([first, rest], dst)


def video_to_video(video: Path, prompt: str, dst: Path, strength: float = 0.6, seed: int | None = None) -> Path:
    """Deneysel: videonun hareketini koruyup görünümünü tarife göre değiştirir (stil, kıyafet, ortam)."""
    if use_mock([WAN_DIR / "model_index.json"]):
        from .base import mock_overlay
        return mock_overlay(video, dst, "video-edit")
    from diffusers.utils import export_to_video, load_video
    frames = load_video(str(video))[:WAN_SEGMENT_FRAMES]
    w, h = frames[0].size
    w, h = (w * 704 // max(w, h)) // 32 * 32 or 32, (h * 704 // max(w, h)) // 32 * 32 or 32
    out = _wan("v2v")(video=[f.resize((w, h)) for f in frames], prompt=prompt, negative_prompt=NEGATIVE,
                      width=w, height=h, strength=strength, guidance_scale=5.0, num_inference_steps=config.VIDEO_STEPS,
                      generator=_seed(seed)).frames[0]
    export_to_video(out, str(dst), fps=WAN_FPS)
    return dst


# ---------------------------------------------------------------- mock (modelsiz deneme)

def _mock_image(prompt: str, dst: Path, w: int = 1024, h: int = 1024, base: Path | None = None) -> Path:
    import cv2
    import numpy as np
    if base is not None and (img := cv2.imread(str(base))) is not None:
        img = cv2.applyColorMap(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), cv2.COLORMAP_OCEAN)
        h, w = img.shape[:2]
    else:
        y, x = np.mgrid[0:h, 0:w]
        seed = abs(hash(prompt)) % 255
        img = np.dstack([(x * 255 // max(w, 1) + seed) % 255, (y * 255 // max(h, 1)), np.full_like(x, 160)]).astype(np.uint8)
    words, line, lines = prompt.split(), "", []
    for wd in words:
        if len(line) + len(wd) > 28:
            lines.append(line); line = ""
        line += wd + " "
    lines.append(line)
    for i, ln in enumerate(["MOCK"] + lines[:6]):
        cv2.putText(img, ln, (20, 60 + i * 50), cv2.FONT_HERSHEY_SIMPLEX, max(0.6, w / 1100), (255, 255, 255), 2, cv2.LINE_AA)
    cv2.imwrite(str(dst), img)
    return dst


def _mock_video(image: Path, dst: Path, seconds: float) -> Path:
    seconds = min(max(seconds, 1), config.MAX_SECONDS)
    fps = config.OUTPUT_FPS
    subprocess.run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(image), "-t", f"{seconds}",
        "-vf", f"scale=1280:-2,zoompan=z='min(zoom+0.0015,1.3)':d={int(seconds * fps)}:s=1280x720:fps={fps},format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", str(dst)], check=True, capture_output=True)
    return dst
