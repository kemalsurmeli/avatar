"""ffmpeg yardımcıları: süre ölçme, 20 sn kırpma, ses ayırma/birleştirme, filigran."""
import json
import shutil
import subprocess
from pathlib import Path

from . import config

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv", ".avi"}
AUDIO_EXT = {".wav", ".mp3", ".m4a", ".ogg", ".flac", ".aac"}


class MediaError(RuntimeError):
    pass


def run(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise MediaError(f"Komut başarısız: {' '.join(map(str, cmd[:3]))}...\n{proc.stderr[-2000:]}")
    return proc.stdout


def kind_of(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    raise MediaError(f"Desteklenmeyen dosya türü: {ext}")


def probe(path: Path) -> dict:
    out = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    return json.loads(out)


def duration(path: Path) -> float:
    info = probe(path)
    return float(info.get("format", {}).get("duration") or 0.0)


def has_audio(path: Path) -> bool:
    return any(s.get("codec_type") == "audio" for s in probe(path).get("streams", []))


def normalize_video(src: Path, dst: Path, max_seconds: float = config.MAX_SECONDS, loop: bool = False) -> Path:
    """Videoyu `max_seconds` saniyeye kırpar (loop=True ise kısa videoyu bu süreye kadar tekrarlar),
    sabit fps ve çift boyuta getirir."""
    max_seconds = min(max_seconds, config.MAX_SECONDS)
    run([
        "ffmpeg", "-y", *(["-stream_loop", "-1"] if loop else []), "-i", str(src), "-t", f"{max_seconds:.2f}",
        "-vf", f"fps={config.OUTPUT_FPS},scale='min(1280,iw)':-2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast",
        "-c:a", "aac", "-ar", "44100", str(dst),
    ])
    return dst


def image_to_video(img: Path, dst: Path, seconds: float) -> Path:
    seconds = min(max(seconds, 1.0), config.MAX_SECONDS)
    run([
        "ffmpeg", "-y", "-loop", "1", "-i", str(img), "-t", f"{seconds:.2f}",
        "-vf", f"fps={config.OUTPUT_FPS},scale='min(1280,iw)':-2,format=yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", str(dst),
    ])
    return dst


def normalize_audio(src: Path, dst: Path, max_seconds: float = config.MAX_SECONDS) -> Path:
    run(["ffmpeg", "-y", "-i", str(src), "-t", str(max_seconds), "-vn", "-ac", "1", "-ar", "16000", str(dst)])
    return dst


def extract_audio(video: Path, dst: Path) -> Path | None:
    if not has_audio(video):
        return None
    run(["ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", str(dst)])
    return dst


def mux(video: Path, audio: Path | None, dst: Path) -> Path:
    if audio is None:
        shutil.copy(video, dst)
        return dst
    run([
        "ffmpeg", "-y", "-i", str(video), "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-shortest", str(dst),
    ])
    return dst


def _drawtext_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


def watermark(src: Path, dst: Path, job_id: str, max_seconds: float | None = None) -> Path:
    """Görünür filigran + dosya metadata'sına 'AI üretimi' etiketi ekler. Kapatılamaz."""
    text = _drawtext_escape(config.WATERMARK_TEXT)
    vf = (
        f"drawtext=text='{text}':fontcolor=white@0.75:fontsize=h/24:"
        f"box=1:boxcolor=black@0.35:boxborderw=8:x=w-tw-20:y=h-th-20"
    )
    limit = min(max_seconds or config.MAX_SECONDS, config.MAX_SECONDS)
    args = ["ffmpeg", "-y", "-i", str(src), "-t", f"{limit:.2f}", "-vf", vf,
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast"]
    args += ["-c:a", "aac"] if has_audio(src) else ["-an"]
    args += [
        "-metadata", "comment=AI-generated (synthetic media) - avatar-ses",
        "-metadata", f"description=job:{job_id}",
        "-movflags", "+faststart", str(dst),
    ]
    run(args)
    return dst


def watermark_image(src: Path, dst: Path) -> Path:
    text = _drawtext_escape(config.WATERMARK_TEXT)
    run(["ffmpeg", "-y", "-i", str(src), "-vf",
         f"drawtext=text='{text}':fontcolor=white@0.75:fontsize=h/28:box=1:boxcolor=black@0.35:"
         f"boxborderw=8:x=w-tw-20:y=h-th-20", "-frames:v", "1", "-update", "1", str(dst)])
    return dst


def add_audio(video: Path, audio: Path, dst: Path, fit: str = "video") -> Path:
    """Sesi videoya ekler (dudak senkronizasyonu olmadan).
    fit='video': ses video süresine kırpılır/sessizlikle doldurulur.
    fit='audio': video, ses süresine kadar son karede bekletilir (en fazla MAX_SECONDS)."""
    if fit == "audio":
        extra = max(0.0, min(duration(audio), config.MAX_SECONDS) - duration(video))
        run(["ffmpeg", "-y", "-i", str(video), "-i", str(audio), "-filter_complex",
             f"[0:v]tpad=stop_mode=clone:stop_duration={extra:.2f}[v]", "-map", "[v]", "-map", "1:a:0",
             "-t", str(config.MAX_SECONDS), "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-preset", "veryfast", "-c:a", "aac", str(dst)])
    else:
        run(["ffmpeg", "-y", "-i", str(video), "-i", str(audio), "-filter_complex", "[1:a]apad[a]",
             "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest", str(dst)])
    return dst


def pad_audio(src: Path, dst: Path, seconds: float) -> Path:
    """Sesi sonuna sessizlik ekleyerek tam `seconds` saniyeye getirir (uzunsa kırpar)."""
    run(["ffmpeg", "-y", "-i", str(src), "-af", "apad", "-t", f"{seconds:.2f}", "-ac", "1", "-ar", "16000", str(dst)])
    return dst
