"""Hugging Face deposundan dosya indirir (huggingface-cli / hf komut farklarından bağımsız).
Kullanım: python scripts/hf_get.py <repo_id> <hedef_klasor> [--include desen ...] [--exclude desen ...]"""
import argparse

from huggingface_hub import snapshot_download

ap = argparse.ArgumentParser()
ap.add_argument("repo")
ap.add_argument("dest")
ap.add_argument("--include", nargs="*")
ap.add_argument("--exclude", nargs="*")
a = ap.parse_args()
snapshot_download(a.repo, local_dir=a.dest, allow_patterns=a.include, ignore_patterns=a.exclude)
print("indirildi:", a.repo)
