"""Bellek (cgroup) ölçümü ve RAM'e yazılan klasörleri tespit etme.

Kaggle/Colab konteynerlerinde bazı klasörler (ör. /tmp) diskte görünse de RAM'den yer yiyebilir;
o zaman büyük model indirmeleri konteyneri sessizce öldürür (exit 137).

  python3 scripts/memtools.py status                 # tek satır bellek durumu
  python3 scripts/memtools.py ram-backed <klasör>    # çıkış kodu 0: RAM'e yazıyor, 1: gerçek disk
  python3 scripts/memtools.py drop <klasör>          # klasördeki dosyaların sayfa önbelleğini bırak
  python3 scripts/memtools.py watch <log> [sn]       # arka planda bellek günlüğü
"""
import os
import sys
import time

GB = 1024 ** 3


def _read(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return None


def cgroup():
    """(kullanılan, sınır, {anon, file, shmem}) bayt; bilinmiyorsa None."""
    cur = _read("/sys/fs/cgroup/memory.current")
    if cur is not None:  # cgroup v2
        lim = _read("/sys/fs/cgroup/memory.max")
        stat = _read("/sys/fs/cgroup/memory.stat") or ""
    else:  # cgroup v1
        cur = _read("/sys/fs/cgroup/memory/memory.usage_in_bytes")
        lim = _read("/sys/fs/cgroup/memory/memory.limit_in_bytes")
        stat = _read("/sys/fs/cgroup/memory/memory.stat") or ""
    if cur is None:
        return None
    kv = dict(line.split()[:2] for line in stat.splitlines() if len(line.split()) >= 2)
    parts = {k: int(kv.get(k, kv.get("total_" + k, 0)) or 0) for k in ("anon", "file", "shmem")}
    if not parts["anon"]:
        parts["anon"] = int(kv.get("rss", kv.get("total_rss", 0)) or 0)
    limit = int(lim) if lim and lim.isdigit() and int(lim) < 1 << 60 else None
    return int(cur), limit, parts


def status():
    c = cgroup()
    if not c:
        return "bellek: cgroup bilgisi yok"
    cur, lim, p = c
    lim_s = f"{lim / GB:.1f}" if lim else "?"
    return (f"bellek {cur / GB:.1f}/{lim_s} GB (uygulama {p['anon'] / GB:.1f}, "
            f"dosya önbelleği {p['file'] / GB:.1f}, RAM diski {p['shmem'] / GB:.1f})")


def _drop_file(path):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd) if os.access(path, os.W_OK) else None
        os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
    except OSError:
        pass
    finally:
        os.close(fd)


def drop(root):
    """Yazılan dosyaların sayfa önbelleğini serbest bırakır (root gerekmez)."""
    if os.path.isfile(root):
        return _drop_file(root)
    for d, _, files in os.walk(root):
        for f in files:
            _drop_file(os.path.join(d, f))


def ram_backed(folder, mb=512):
    """Klasöre geçici dosya yazar; bırakılamayan (shmem) bellek artarsa klasör RAM'e yazıyordur."""
    before = cgroup()
    path = os.path.join(folder, ".avs_probe")
    try:
        with open(path, "wb") as f:
            chunk = os.urandom(1 << 20)
            for _ in range(mb):
                f.write(chunk)
            f.flush()
            os.fsync(f.fileno())
        drop(path)
        time.sleep(1)
        after = cgroup()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    if not before or not after:
        return None  # ölçülemedi
    grew_shmem = after[2]["shmem"] - before[2]["shmem"]
    grew_total = after[0] - before[0]
    return grew_shmem > mb * (1 << 20) * 0.5 or grew_total > mb * (1 << 20) * 0.8


def watch(log, every=5):
    peak = 0
    while True:
        c = cgroup()
        if c:
            peak = max(peak, c[0])
        with open(log, "a") as f:
            f.write(time.strftime("%H:%M:%S ") + status() + f" | tepe {peak / GB:.1f} GB\n")
        time.sleep(every)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "status":
        print(status())
    elif cmd == "drop":
        drop(sys.argv[2])
    elif cmd == "ram-backed":
        r = ram_backed(sys.argv[2])
        print({True: "RAM", False: "disk", None: "bilinmiyor"}[r])
        sys.exit(0 if r else 1)
    elif cmd == "watch":
        watch(sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 5)
