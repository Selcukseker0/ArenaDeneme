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
| `video15_satranc_mate` | 3 mat sorusu — arka sıra, vezir desteği, boğma matı |
| `video16_satranc_findthesquare` | 3 saldırı karesi sorusu |
| `video17_satranc_guessthepiece` | 3 taş tanıma sorusu |

Her biri iki seed ile kuyrukta (6 kayıt). Pozisyonlar `python-chess` ile
doğrulanır — `canvas_shorts/make_chess_short.py --check`.

Yeni bulmaca eklemek için:

1. `canvas_shorts/chess_puzzles.json` içine ekle.
2. `python -m canvas_shorts/make_chess_short.py` → `index.html` yeniden üretilir.
3. `shorts_engine/auto_canvas_upload.py` içindeki `CHESS_QUEUE`'ya kaydı ekle.

`tests/test_chess_puzzles.py` sayfa ile verinin aynı kaldığını denetler;
bulmaca ekleyip sayfayı unutursan test kırmızıya döner.
