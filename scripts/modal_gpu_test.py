"""GPU konteyneri açılabiliyor mu? `modal run scripts/modal_gpu_test.py`"""
import time

import modal

app = modal.App("avatar-ses-gputest")


@app.function(gpu=["L4", "A10", "T4"], timeout=300)
def probe():
    import subprocess
    return subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                          capture_output=True, text=True).stdout


@app.local_entrypoint()
def main():
    t = time.time()
    print("GPU:", probe.remote().strip(), f"| açılış {time.time() - t:.0f} sn")
