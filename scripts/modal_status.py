"""Modal'daki son işlerin durumunu yazdırır (GitHub Actions 'gunluk' işleminden çağrılır)."""
import time

import modal

d = modal.Dict.from_name("avatar-ses-jobs", create_if_missing=True)
jobs = sorted((v for _, v in d.items()), key=lambda j: j.get("created", 0), reverse=True)[:10]
now = time.time()
print(f"Son {len(jobs)} iş:")
for j in jobs:
    age = (now - j.get("created", now)) / 60
    print(f"- {j['id']} | {j['mode']} | {j['status']} | %{100 * (j.get('progress') or 0):.0f} | "
          f"{j.get('stage')} | {age:.0f} dk önce | hata: {(j.get('error') or '')[:300]}")
    cid = j.get("call_id")
    if cid and j["status"] in ("queued", "running"):
        try:
            modal.FunctionCall.from_id(cid).get(timeout=0)
            print("    GPU çağrısı bitti")
        except TimeoutError:
            print("    GPU çağrısı hâlâ çalışıyor")
        except Exception as e:  # noqa: BLE001
            print(f"    GPU çağrısı HATA ile bitti: {type(e).__name__}: {str(e)[:500]}")

for name in ("run_job", "web"):
    try:
        st = modal.Function.from_name("avatar-ses", name).get_current_stats()
        print(f"{name}: bekleyen={st.backlog} çalışan_konteyner={st.num_total_runners}")
    except Exception as e:  # noqa: BLE001
        print(f"{name}: istatistik alınamadı: {e}")
