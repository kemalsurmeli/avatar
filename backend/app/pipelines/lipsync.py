"""Dudak senkronizasyonu. Dil bağımsızdır (ses dalgasından çalışır), yani her dilde çalışır.

Motorlar (AVS_LIPSYNC_ENGINE):
  latentsync  — ByteDance LatentSync 1.5 (Apache-2.0), yüksek kalite, ~8-12 GB VRAM
  musetalk    — TMElyralab MuseTalk 1.5 (MIT), gerçek zamana yakın
  wav2lip     — Wav2Lip GAN (yalnızca ticari olmayan/araştırma), en hafif
"""
import shutil
import subprocess
import sys
from pathlib import Path

from .. import config, media
from .base import mock_overlay, use_mock

ENGINES = {
    "latentsync": config.THIRD_PARTY_DIR / "LatentSync",
    "musetalk": config.THIRD_PARTY_DIR / "MuseTalk",
    "wav2lip": config.THIRD_PARTY_DIR / "Wav2Lip",
}


def _cmd(engine: str, repo: Path, video: Path, audio: Path, out: Path) -> list[str]:
    py = config.LIPSYNC_PYTHON.get(engine) or sys.executable
    if engine == "latentsync":
        return [py, "-m", "scripts.inference",
                "--unet_config_path", "configs/unet/stage2.yaml",
                "--inference_ckpt_path", "checkpoints/latentsync_unet.pt",
                # Daha yüksek guidance dudakları sese daha sıkı bağlar (1.5 → 2.0); adım sayısı netliği artırır
                "--inference_steps", config.LATENTSYNC_STEPS, "--guidance_scale", config.LATENTSYNC_GUIDANCE,
                "--video_path", str(video), "--audio_path", str(audio), "--video_out_path", str(out)]
    if engine == "wav2lip":
        # Wav2Lip ara dosyalarını çalışma klasöründeki temp/ altına yazar: iş klasöründe çalıştırılır
        return [py, str(repo / "inference.py"), "--checkpoint_path", str(repo / "checkpoints" / "wav2lip_gan.pth"),
                "--face", str(video), "--audio", str(audio), "--outfile", str(out)]
    if engine == "musetalk":
        cfg = out.parent / "musetalk.yaml"
        cfg.write_text(f"task_0:\n  video_path: \"{video}\"\n  audio_path: \"{audio}\"\n")
        return [py, "-m", "scripts.inference", "--inference_config", str(cfg),
                "--result_dir", str(out.parent / "musetalk_out"), "--version", "v15",
                "--unet_model_path", "models/musetalkV15/unet.pth",
                "--unet_config", "models/musetalkV15/musetalk.json"]
    raise ValueError(f"Bilinmeyen dudak senkronizasyonu motoru: {engine}")


def required_files(engine: str) -> list[Path]:
    repo = ENGINES[engine]
    return {
        "latentsync": [repo / "checkpoints" / "latentsync_unet.pt"],
        "wav2lip": [repo / "checkpoints" / "wav2lip_gan.pth",
                    repo / "face_detection" / "detection" / "sfd" / "s3fd.pth"],
        "musetalk": [repo / "models" / "musetalkV15" / "unet.pth"],
    }[engine]


def _link_insightface(repo: Path):
    """LatentSync yüz bulucusu checkpoints/auxiliary/models/buffalo_l ister; yüz değiştirmenin
    zaten indirdiği buffalo_l modelleri bağlanır (yoksa insightface kendisi indirmeye çalışır)."""
    dst = repo / "checkpoints" / "auxiliary" / "models" / "buffalo_l"
    src = config.MODELS_DIR / "insightface" / "models" / "buffalo_l"
    if not dst.exists() and (src / "det_10g.onnx").exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            dst.symlink_to(src, target_is_directory=True)
        except OSError:
            shutil.copytree(src, dst)


def run(video: Path, audio: Path, dst: Path, progress=lambda p: None,
        engine: str | None = None) -> Path:
    """video'daki konuşan yüzün dudaklarını audio ile eşler; çıktı ses içerir."""
    engine = engine or config.LIPSYNC_ENGINE
    repo = ENGINES[engine]
    if use_mock(required_files(engine)):
        tmp = dst.with_suffix(".mock.mp4")
        mock_overlay(video, tmp, f"lipsync/{engine}")
        return media.mux(tmp, audio, dst)

    progress(0.1)
    out = dst.parent / f"lipsync_{engine}.mp4"
    cwd = repo
    if engine == "latentsync":
        _link_insightface(repo)
    if engine == "wav2lip":
        cwd = dst.parent / "wav2lip_run"
        (cwd / "temp").mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(_cmd(engine, repo, video, audio, out), cwd=cwd, capture_output=True, text=True)
    if proc.returncode != 0 or not out.exists() and engine != "musetalk":
        err = (proc.stderr or proc.stdout)[-2000:]
        print(f"[lipsync/{engine}] çıkış={proc.returncode}\n--- stdout ---\n{proc.stdout[-4000:]}\n--- stderr ---\n{proc.stderr[-8000:]}",
              flush=True)
        if "Face not detected" in err:
            raise RuntimeError("Videoda yüz bulunamadı. Yüzün net ve kameraya dönük olduğu bir video deneyin.")
        raise RuntimeError(f"{engine} hatası:\n" + err)
    if engine == "musetalk":
        found = sorted((dst.parent / "musetalk_out").rglob("*.mp4"))
        if not found:
            raise RuntimeError("MuseTalk çıktı üretmedi.")
        out = found[-1]
    shutil.move(out, dst)
    return dst


def available() -> list[str]:
    """Modelleri kurulu motorlar (varsayılan önce). Hiçbiri kurulu değilse (MOCK) hepsi."""
    have = [e for e in ENGINES if all(f.exists() for f in required_files(e))]
    if not have or config.MOCK_MODE == "1":
        have = list(ENGINES)
    return sorted(have, key=lambda e: e != config.LIPSYNC_ENGINE)
