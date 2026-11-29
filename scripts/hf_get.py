"""Hugging Face deposundan dosya indirir (huggingface-cli / hf komut farklarından bağımsız).
Kullanım: python scripts/hf_get.py <repo_id> <hedef_klasor> [--include desen ...] [--exclude desen ...]

Düşük RAM'li konteynerler (Kaggle/Colab) için: xet parça önbelleği kapalı, eşzamanlı indirme az,
indirme sonrası dosyaların sayfa önbelleği bırakılır ve geçici önbellekler silinir."""
import argparse
import os
import shutil
import sys

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

from huggingface_hub import snapshot_download  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memtools  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("repo")
ap.add_argument("dest")
ap.add_argument("--include", nargs="*")
ap.add_argument("--exclude", nargs="*")
a = ap.parse_args()
snapshot_download(a.repo, local_dir=a.dest, allow_patterns=a.include, ignore_patterns=a.exclude, max_workers=2)
memtools.drop(a.dest)
shutil.rmtree(os.path.join(a.dest, ".cache"), ignore_errors=True)
print(f"indirildi: {a.repo} | {memtools.status()}", flush=True)
