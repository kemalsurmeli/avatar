"""Modal üzerinde iş kuyruğu (AVS_QUEUE=modal).

Web arayüzü ucuz bir CPU konteynerinde çalışır; her iş, yalnızca iş süresince açılan bir GPU
konteynerine (`run_job`) gönderilir. İş durumu paylaşılan bir modal.Dict'te, dosyalar paylaşılan
bir modal.Volume'da (`/data`) tutulur. Telefon ekranı kapansa bile iş GPU'da sürer.
"""
import time

APP_NAME = "avatar-ses"
DICT_NAME = "avatar-ses-jobs"
DATA_VOLUME = "avatar-ses-data"

_state: dict = {}


def _modal():
    import modal
    return modal


def store():
    if "dict" not in _state:
        _state["dict"] = _modal().Dict.from_name(DICT_NAME, create_if_missing=True)
    return _state["dict"]


def data_volume():
    if "vol" not in _state:
        _state["vol"] = _modal().Volume.from_name(DATA_VOLUME, create_if_missing=True)
    return _state["vol"]


def commit():
    """Bu konteynerde yazılan dosyaları diğer konteynerlere görünür yap."""
    try:
        data_volume().commit()
    except Exception as e:  # noqa: BLE001  (yerel denemede Modal yoksa)
        print("volume commit atlandı:", e)


def reload():
    """Diğer konteynerlerin yazdığı dosyaları gör."""
    try:
        data_volume().reload()
    except Exception as e:  # noqa: BLE001
        print("volume reload atlandı:", e)


def put(job: dict):
    store()[job["id"]] = job


def get(job_id: str) -> dict | None:
    return store().get(job_id)


def update(job_id: str, **kw):
    job = get(job_id)
    if job is None:
        return
    job.update(kw, updated=time.time())
    put(job)


FUNCTIONS = {"gpu": "run_job", "big": "run_job_big", "cpu": "run_job_cpu"}


def spawn(job_id: str, kind: str = "gpu"):
    fn = _modal().Function.from_name(APP_NAME, FUNCTIONS[kind])
    call = fn.spawn(job_id)
    update(job_id, call_id=call.object_id)


def check_call(job: dict) -> dict:
    """GPU çağrısı hata ile bittiyse ya da iş takılı kaldıysa durumu düzeltir."""
    if job.get("status") not in ("queued", "running") or not job.get("call_id"):
        return job
    try:
        _modal().FunctionCall.from_id(job["call_id"]).get(timeout=0)
        if job["status"] in ("queued", "running"):  # çağrı bitti ama durum güncellenmedi
            update(job["id"], status="error", stage="hata",
                   error="GPU işi beklenmedik şekilde bitti. Lütfen tekrar deneyin.")
    except TimeoutError:
        return job  # hâlâ sırada ya da çalışıyor
    except Exception as e:  # noqa: BLE001
        update(job["id"], status="error", stage="hata", error=f"GPU işi başarısız: {str(e)[:500]}")
    return get(job["id"]) or job
