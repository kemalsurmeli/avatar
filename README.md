# avatar-ses

Tamamen **offline** çalışan, en fazla **20 saniyelik** video üreten web sitesi:

| Mod | Ne yapar | Model (yerel, açık kaynak) |
|---|---|---|
| **Yüz değiştirme** | Hedef video/görseldeki yüzü referans görsel/videodaki yüzle değiştirir | InsightFace `buffalo_l` + `inswapper_128` (+ GFPGAN iyileştirme) |
| **Karakter (avatar) değiştirme** | Bir karakter/avatar görselini, sürücü videodaki kişinin baş hareketi ve mimikleriyle canlandırır | LivePortrait |
| **Dudak senkronizasyonu** | Videodaki/görseldeki kişiyi verilen sesle konuşturur. Her dilde çalışır (sesten çalışır, dile bağlı değildir) | LatentSync 1.5 (varsayılan), MuseTalk 1.5, Wav2Lip |
| **Metinden ses (TTS)** | 17 dilde metni seslendirir, 6+ sn referans sesle ses klonlar | Coqui XTTS-v2 |

Yüz/karakter değiştirmeye isteğe bağlı olarak yeni ses + dudak senkronizasyonu eklenebilir
(ör. Türkçe videoyu, yüzü değiştirilmiş hâliyle İngilizce konuşturmak).

## Hızlı deneme (GPU/model gerekmez — MOCK modu)

```bash
pip install -r requirements-dev.txt
AVS_MOCK=1 uvicorn backend.app.main:app --port 8000
# http://localhost:8000
python -m pytest tests   # uçtan uca test
```
MOCK modunda modeller çağrılmaz; çıktı videoya "MOCK" etiketi basılır. Akışı, arayüzü,
20 sn kırpmayı, filigranı ve ses/video birleştirmeyi denemek içindir.

## Gerçek kurulum (NVIDIA GPU)

Gereksinim: NVIDIA GPU (önerilen **≥12 GB VRAM**; LatentSync ~8–12 GB, yüz değiştirme ~2–4 GB),
Docker + NVIDIA Container Toolkit, ~25 GB disk.

```bash
bash scripts/download_models.sh      # bir kez, internet gerekir (~15 GB)
docker compose up --build            # http://localhost:8000
```
İndirme bittikten sonra internet bağlantısı gerekmez (`HF_HUB_OFFLINE=1`).
Docker kullanmadan: `pip install -r requirements.txt`, `VENVS_DIR=.venvs bash scripts/setup_envs.sh`,
ardından `AVS_LIVEPORTRAIT_PYTHON=.venvs/liveportrait/bin/python AVS_LATENTSYNC_PYTHON=.venvs/latentsync/bin/python uvicorn backend.app.main:app`.

Yaklaşık süreler (RTX 4090, 20 sn, 720p): yüz değiştirme ~1 dk, LivePortrait ~1 dk, LatentSync ~2–4 dk, XTTS ~10 sn.

## Ayarlar (ortam değişkenleri)

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `AVS_MOCK` | `auto` | `auto`: model yoksa mock, `1`: hep mock, `0`: model yoksa hata |
| `AVS_MAX_SECONDS` | `20` | Azami çıktı süresi |
| `AVS_LIPSYNC_ENGINE` | `latentsync` | `latentsync` / `musetalk` / `wav2lip` |
| `AVS_OUTPUT_TTL_HOURS` | `24` | Yüklemeler/çıktılar bu süre sonra silinir |
| `AVS_WATERMARK_TEXT` | `AI ile uretildi` | Görünür filigran metni |
| `AVS_DEVICE` | `cuda` | `cuda` / `cpu` (CPU çok yavaştır) |

## Akış

```
yükle → (ses: dosya | XTTS) → hedefi 20 sn'ye kırp/görseli videoya çevir
      → [yüz değiştirme | LivePortrait] → [dudak senkronizasyonu] → filigran → indir
```
`backend/app/jobs.py` tek GPU işçisiyle sırayla çalışır (SQLite kuyruk). Çok kullanıcı için RQ/Celery + Redis'e taşınabilir.

## Kötüye kullanım önlemleri

- **Rıza beyanı zorunlu**, sunucu tarafında doğrulanır.
- Her çıktıya **görünür filigran** ve `AI-generated` metadata eklenir; arayüzden kapatılamaz.
- **Denetim kaydı** (`data/audit.log`): girdilerin SHA-256 özeti, zaman, IP.
- Dosyalar 24 saatte silinir, herkese açık galeri yoktur, süre 20 sn ile sınırlıdır.
- Sunucu varsayılan olarak yalnızca `127.0.0.1`'e bağlanır. İnternete açmadan önce kimlik doğrulama ekleyin.

## ⚠️ Lisanslar (ticari kullanım planlıyorsanız önemli)

| Bileşen | Lisans |
|---|---|
| inswapper_128, buffalo_l (InsightFace) | **Ticari olmayan** araştırma kullanımı |
| XTTS-v2 | **Coqui Public Model License — ticari olmayan** |
| Wav2Lip | **Ticari olmayan** |
| LivePortrait (kod) | MIT (yüz algılama için InsightFace modellerini kullanır) |
| LatentSync | Apache-2.0 |
| MuseTalk | MIT |
| GFPGAN | Apache-2.0 |

Ticari bir site için: yüz değiştirmede ticari lisanslı bir swapper, TTS'de ticari kullanıma izin
veren bir model (ör. Kokoro, Apache-2.0, dil sayısı sınırlı; F5-TTS ağırlıkları ticari değildir), dudak senkronizasyonunda
LatentSync/MuseTalk tercih edilmelidir.
