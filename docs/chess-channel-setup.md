# educatorChess kanalı — kurulum

Satranç videoları artık kendi kanalında: **EducatorChess** (`@educatorChess`).

Performans incelemesi (`docs/performance-review.md` bölüm 6) bunu öneriyordu:
kanalların konu profili karışınca dağıtım bozuluyor. TR kanalında ölçüldü —
futbol → NBA/F1/film → 1–3 izlenme. Animasyon kanalının izleyicisi fizik
oyuncakları için geliyor; satranç izleyicisi farklı. İki kanal ayrı.

---

## 1. Yetkilendirme (tek seferlik, senin tarafında)

Tokenı tarayıcıda onaylaman gerekiyor — bunu benim yapamam.

```bash
python -m shorts_engine.auth_setup --channel chess --publish
```

Bu komut:

1. Tarayıcıda Google onay ekranını açar.
2. **Kanal seçicide `EducatorChess`'i seç** (şu anda varsayılan başka bir
   kanal çıkabilir — iki kanal da aynı Google hesabına bağlı).
3. Tokenı `shorts_engine/token_chess.json` dosyasına yazar.
4. **Kanal bağlamayı denetler**: token gerçekten `@educatorChess`'e mi
   bağlandı? Değilse işlemi reddeder ve ne yapılması gerektiğini yazar.
   (Bu denetim olmadan hata sessizdir: token çalışır, video başka bir
   kanala gider.)
5. `--publish` ile tokenı `YOUTUBE_TOKEN_CHESS` GitHub secret'ına yazar.

Doğrulamak istersen:

```bash
python -m shorts_engine.auth_setup --channel chess --check
```

> Not: OAuth uygulaması "testing" durumundaysa refresh token 7 günde ölür ve
> her kanal için yeniden onay gerekir. Uygulamayı "Production"a almak bu işi
> bitirir.

## 2. Program (cron-job.org)

Mevcut akış korunuyor: native GitHub `schedule:` yok, cron-job.org
`workflow_dispatch` çağırıyor. Yeni kanal için iki iş ekle:

| Saat (UTC) | Kanal |
|---|---|
| 07:00 / 13:00 | Quiz |
| 08:00 / 14:00 | Data |
| 09:00 / 15:00 | Story |
| 11:00 / 17:00 | Canvas |
| **12:00 / 18:00** | **Chess (yeni)** |

Çağrı, diğerleriyle aynı biçimde:

```
POST https://api.github.com/repos/Selcukseker0/ArenaDeneme/actions/workflows/daily_chess_shorts.yml/dispatches
```

Başlıklar: `Accept: application/vnd.github+json`,
`Authorization: Bearer <PAT>` (PAT'in `workflow` kapsamı olmalı).

## 3. Elle dene

```bash
gh workflow run daily_chess_shorts.yml
```

Sonra `gh run list --workflow daily_chess_shorts.yml` ile kontrol et.

Yayınlanan video `shorts_engine/chess_upload_history.json` dosyasına yazılır —
Canvas geçmişinden **ayrı**. İki kanalın geçmişi karışırsa aynı video iki
kez yayınlanabilir; bu yüzden ayrı tutuldu.

---

## Kuyruk

| Video | İçerik |
|---|---|
| `video18_acilis_fikirleri` | 3 açılış fikri, 3 hamle — merkezi kontrol, atları geliştir, kale kur, vezir bekle, köşeyi aç, rookları bağla |

Yirmi kayıt (seed 42, 777, 314, 55, 108, 2026, 7, 999, 31, 2718, 12, 88,
512, 1024, 29, 61, 500, 73, 11, 17) — günde iki video için on günlük
içerik. Sayfa
hangi üç fikri göstereceğini seed'den hesaplar: seed ile bir karışım
(Fisher-Yates) yapılır ve ilk üç ilke seçilir. Bu yüzden her seed farklı
bir üçlü verir ve aynı içerik iki kez yayınlanmaz.

Kuyruğun başlık ve açıklamaları içerikten üretilir —
`python canvas_shorts/make_chess_openings.py --titles` satırları doğrudan
kuyruğa konabilir. `tests/test_chess_openings.py` başlığın göstergelenen
fikirlere ait olduğunu denetler.

Pozisyonlar ve oklar `python-chess` ile doğrulanır —
`python canvas_shorts/make_chess_openings.py --check`.

### Reddedilen format

`video15/16/17` ("şah mat bul", "taş nereye vuruyor", "bu taşı tan") puzzle
formatındaydı ve reddedildi. Sayfalar geçmiş olarak duruyor ama kuyrukta
değiller: kanal yalnızca `lesson` türündeki açılış fikirlerini yayınlar
(`QUEUE_DEFAULTS["chess"]["kinds"]`). Böylece aynı format ikinci kez
kuyruğa giremez; `tests/test_chess_openings.py` bunu denetler.

### Ses

Her fikir hem ekranda yazılı hem de Türkçe sesle anlatılır. Satırlar
`chess_openings.json` içindeki `voice` alanındadır; sayfa her fikir
başında bir `speak` olayı üretir, `canvas_shorts/synth_audio.py` bu olayları
edge-tts (`tr-TR-AhmetNeural`) ile sese çevirip ses efektlerinin üstüne
koyar.

Ses servisi çalışmazsa video yine çıkar: yalnızca ses efektleri kalır.
Eksik bir ses, hiç video olmamasından iyidir.

### Yeni açılış fikri eklemek için

1. `canvas_shorts/chess_openings.json` içine ekle.
2. `python canvas_shorts/make_chess_openings.py` → `index.html` yeniden üretilir.
3. `shorts_engine/auto_canvas_upload.py` içindeki `CHESS_QUEUE`'ya yeni bir
   seed ile kaydı ekle (aynı seed'i iki kez kullanma).

`tests/test_chess_openings.py` sayfa ile verinin aynı kaldığını ve her
seed'in farklı içerik ürettiğini denetler; fikri ekleyip sayfayı unutursan
test kırmızıya döner.
