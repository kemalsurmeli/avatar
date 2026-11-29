# avatar-ses

Telefon, tablet ya da bilgisayardan kullanılan, tamamen **offline** çalışan bir görsel/video stüdyosu.
Adımlar zincirlenir: bir adımın çıktısı ("Çıktılarım") sonraki adımın girdisi olur.

**1. Oluştur (tarif ederek)**

| Adım | Model (yerel, açık ağırlık) |
|---|---|
| Metinden görsel | FLUX.1-schnell (Apache-2.0) |
| Görseli tarifle düzenle | Qwen-Image-Edit (Apache-2.0), isteğe bağlı indirme |
| Görselden video, metinden video (5–20 sn) | Wan2.2-TI2V-5B (Apache-2.0) |
| Videoyu tarifle değiştir (deneysel, ~5 sn) | Wan2.2-TI2V-5B video-to-video |

**2. Yüz / karakter değiştir**

| Adım | Model |
|---|---|
| Yüz değiştirme (fotoğraf veya video) | InsightFace `buffalo_l` + `inswapper_128` (+ GFPGAN) |
| Karakter (avatar) değiştirme | LivePortrait |

**3. Ses**: çıktıya ses dosyası, mikrofon kaydı ya da metinden ses (XTTS-v2, 17 dil, ses klonlama)
eklenir. İsterseniz dudaklar sesle senkronize edilir (LatentSync 1.5 / MuseTalk / Wav2Lip; dilden
bağımsız, her dilde çalışır). İstemezseniz ses sadece eklenir; süre farkında video ya da ses esas alınır.

Örnek akış: *metinden görsel → "arka planı gece yap" → "kameraya dönüp gülümsüyor" ile 10 sn video →
kendi yüzünüzü koyun → Türkçe ses kaydınızı ekleyip dudakları senkronize edin.*

**Çıktı süresi** her video adımında 1–20 sn arasında seçilebilir (hazır seçenekler: 5/10/15/20 sn). Yüz/karakter ve ses adımlarında "Otomatik" kaynak video ya da ses kadar sürer; seçilen süre kaynaktan uzunsa video döngüyle uzatılır, ses kısa kalırsa sonuna sessizlik eklenir. Videoyu tarifle değiştirme en fazla 5 sn işler. Üst sınır `AVS_MAX_SECONDS` ile değiştirilebilir.

Wan tek seferde ~5 sn üretir; 10–20 sn videolar her parçanın son karesinden devam edilerek birleştirilir.
Uzadıkça sahne tutarlılığı azalabilir.

## Ücretsiz deneme (Google Colab / Kaggle)

Kendi GPU'nuz yoksa ücretsiz bulut GPU'sunda deneyebilirsiniz. Kurulum tek tıkla başlar ve sonunda
telefon, tablet ya da bilgisayardan açılabilen geçici bir `https://….trycloudflare.com` adresi ve şifre verir.

| | Colab (T4) | Kaggle (T4 / P100) |
|---|---|---|
| Aç | [![Colab'da aç](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/kemalsurmeli/avatar/blob/main/notebooks/colab.ipynb) | [![Kaggle'da aç](https://kaggle.com/static/images/open-in-kaggle.svg)](https://kaggle.com/kernels/welcome?src=https://github.com/kemalsurmeli/avatar/blob/main/notebooks/kaggle.ipynb) |
| Yüz/karakter değiştirme, ses, dudak senkronizasyonu | ✓ | ✓ |
| Metinden görsel (SDXL), görsel düzenleme (InstructPix2Pix) | ✓ | ✓ |
| Görselden/metinden video (Wan2.2, 480p) | ✗ (RAM yetmez) | ✓ (yavaş) |
| İlk kurulum | 15–25 dk | 25–40 dk |

1. Colab: **Çalışma zamanı → Çalışma zamanı türünü değiştir → T4 GPU**. Kaggle: **Accelerator: GPU**, **Internet: On** (telefon doğrulaması gerekir).
2. **Tümünü çalıştır** (Run all).
3. En alttaki adresi telefonda açın, şifreyi girin.

Not defteri açık kaldığı sürece site çalışır; kapatınca adres ve dosyalar silinir. Ücretsiz sürüm,
güçlü GPU kurulumuna göre daha hafif modeller (SDXL, InstructPix2Pix, 480p video) kullanır.
Ayrıntı: `scripts/cloud_start.sh`.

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

Gereksinim: NVIDIA GPU, Docker + NVIDIA Container Toolkit.

| Kullanım | VRAM | Disk |
|---|---|---|
| Yüz/karakter değiştirme + ses | ≥12 GB | ~25 GB |
| + metinden görsel ve video (FLUX, Wan2.2-5B, CPU offload ile) | ≥24 GB önerilir, 16 GB'ta yavaş çalışır; 32 GB+ RAM | ~90 GB |
| + tarifle görsel düzenleme (Qwen-Image-Edit) | ≥24 GB + 64 GB RAM | ~150 GB |

```bash
bash scripts/download_models.sh      # bir kez, internet gerekir; düzenleme için --with-image-edit
echo 'AVS_ACCESS_TOKEN=uzun-bir-sifre' > .env
docker compose up --build            # https://localhost:8443
```
İndirme bittikten sonra internet bağlantısı gerekmez (`HF_HUB_OFFLINE=1`).
Docker kullanmadan: `pip install -r requirements.txt`, `VENVS_DIR=.venvs bash scripts/setup_envs.sh`,
ardından `AVS_LIVEPORTRAIT_PYTHON=.venvs/liveportrait/bin/python AVS_LATENTSYNC_PYTHON=.venvs/latentsync/bin/python uvicorn backend.app.main:app`.

Yaklaşık süreler (RTX 4090, tahmini): metinden görsel ~5 sn, 5 sn'lik Wan videosu ~5–9 dk (20 sn ≈ 20–35 dk),
yüz değiştirme (20 sn) ~1 dk, LivePortrait ~1 dk, LatentSync ~2–4 dk, XTTS ~10 sn.

## Telefon ve tabletten kullanım

İşlem GPU'lu bilgisayarda yapılır, telefon/tablet sadece tarayıcıdan bağlanır (aynı Wi-Fi ağında).

1. `.env` dosyasına bir şifre yazın: `AVS_ACCESS_TOKEN=uzun-bir-sifre`
2. `docker compose up --build`
3. Telefonda `https://<bilgisayarın-yerel-IP'si>:8443` adresini açın (ör. `https://192.168.1.20:8443`).
   Sertifika yerel üretildiği için ilk girişte tarayıcı uyarı verir: "Gelişmiş → Devam et" deyin.
4. Şifreyi girin. Tarayıcı menüsünden **Ana ekrana ekle** ile uygulama gibi açılır.

Mobilde: doğrudan kamerayla video/fotoğraf çekme, galeriden seçme, mikrofonla ses kaydetme,
yükleme ilerlemesi, ekran kapansa da işin sunucuda sürmesi ve geri dönünce sonucun gösterilmesi,
sonucu paylaş menüsüyle (WhatsApp vb.) gönderme desteklenir. Mikrofon kaydı ve ana ekrana ekleme
HTTPS gerektirir; bu yüzden 8443 portu kullanılır.

## Ayarlar (ortam değişkenleri)

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `AVS_MOCK` | `auto` | `auto`: model yoksa mock, `1`: hep mock, `0`: model yoksa hata |
| `AVS_MAX_SECONDS` | `20` | Azami çıktı süresi |
| `AVS_LIPSYNC_ENGINE` | `latentsync` | `latentsync` / `musetalk` / `wav2lip` |
| `AVS_OUTPUT_TTL_HOURS` | `24` | Yüklemeler/çıktılar bu süre sonra silinir |
| `AVS_WATERMARK_TEXT` | `AI ile uretildi` | Görünür filigran metni |
| `AVS_ACCESS_TOKEN` | (boş) | Ayarlıysa tüm API uçları şifre ister. Yerel ağa açarken zorunlu |
| `AVS_DTYPE` | `bfloat16` | T4/P100 için `float16` |
| `AVS_T2I_MODEL` | `flux` | `flux` / `sdxl` (hafif) |
| `AVS_EDIT_MODEL` | `qwen` | `qwen` / `pix2pix` (hafif) |
| `AVS_VIDEO_LONG_SIDE` | `1280` | Video uzun kenarı; `832` ≈ 480p |
| `AVS_VIDEO_STEPS` | `40` | Video adım sayısı (az = hızlı, düşük kalite) |
| `AVS_LOW_MEMORY` | `0` | `1`: her işten sonra modelleri bellekten boşalt |
| `AVS_DEVICE` | `cuda` | `cuda` / `cpu` (CPU çok yavaştır) |

## Akış

```
Oluştur:   tarif → [FLUX | Qwen-Image-Edit | Wan2.2] → görsel/video ─┐
Değiştir:  girdi (yükleme veya önceki çıktı) → [inswapper | LivePortrait] ─┤→ filigran → Çıktılarım
Ses:       girdi → (ses: dosya | kayıt | XTTS) → [dudak senkronizasyonu | sadece ekle] ─┘
```
API'de `target_job` / `reference_job` alanları önceki bir işin çıktısını girdi olarak kullanır.
`backend/app/jobs.py` tek GPU işçisiyle sırayla çalışır (SQLite kuyruk). Çok kullanıcı için RQ/Celery + Redis'e taşınabilir.

## Kötüye kullanım önlemleri

- **Rıza beyanı zorunlu**, sunucu tarafında doğrulanır.
- Tariflerde reşit olmayanları cinselleştiren ifadeler reddedilir (basit ön filtre; tam koruma değildir).
- Her çıktıya **görünür filigran** ve `AI-generated` metadata eklenir; arayüzden kapatılamaz.
- **Denetim kaydı** (`data/audit.log`): girdilerin SHA-256 özeti, zaman, IP.
- Dosyalar 24 saatte silinir, herkese açık galeri yoktur, süre 20 sn ile sınırlıdır.
- Uygulama portu yalnızca `127.0.0.1`'e bağlanır; ağdan erişim sadece şifreli (`AVS_ACCESS_TOKEN`) HTTPS üzerinden olur.
- Yerel ağ için tasarlandı. İnternete açacaksanız kullanıcı hesapları ve hız sınırı ekleyin.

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
| SDXL base 1.0 | CreativeML Open RAIL++-M (ticari kullanıma izin verir, kullanım kısıtlarıyla) |
| InstructPix2Pix | MIT (kod); SD 1.5 tabanlı ağırlıklar CreativeML OpenRAIL-M |
| FLUX.1-schnell | Apache-2.0 |
| Qwen-Image-Edit | Apache-2.0 |
| Wan2.2-TI2V-5B | Apache-2.0 |

Ticari bir site için: yüz değiştirmede ticari lisanslı bir swapper, TTS'de ticari kullanıma izin
veren bir model (ör. Kokoro, Apache-2.0, dil sayısı sınırlı; F5-TTS ağırlıkları ticari değildir), dudak senkronizasyonunda
LatentSync/MuseTalk tercih edilmelidir.
