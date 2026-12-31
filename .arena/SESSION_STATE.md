# Oturum Durumu — 2026-12-31

## Yapılan İşler (bu oturum)

### 1. Quiz seslendirme çakışması düzeltildi (PR #125, merge `a1adb9f`)
- **Kök neden 1:** `schedule()` satırı geriye çekiyordu (`start = latest_end_s - duration_s`), önceki satırın bitişini yok sayıyordu. Artık cursor (imleç) her zaman üstünlükte.
- **Kök neden 2:** Edge-TTS her satırın başında/sonunda sessizlik bırakıyordu; süreler gerçek konuşmadan uzun ölçülüyordu.
- `fit_specs_to_voice()` eklendi: her kart kendine ait kelimeler okunana kadar ekranda kalır; son kart hem cevabı hem CTA'yı taşır.
- Ses tahmin edilenden uzunsa video **ölçülen sürelerle bir kez daha render** edilir (52 sn sınırı).
- QC + `auto_upload` kapısı: üst üste binen satırlar yayını engeller.

### 2. Sessizlik kırpma hatası düzeltildi (PR #126, merge `a64a34b`)
- **Kritik:** PR #125'teki `silenceremove` filtresi cümlenin **sonundaki** sessizliği ararken ilk duraklamayı bulup gerisini kesiyordu.
- Belgelenmiş hata: `4Z6PW-Xgkug` transcript'inde "Eden Hazard. Belgium, Winger. Chelsea Player of the Year 4 times" → "Eden Hazard" olarak konuşulmuştu.
- Düzeltme: ses önce ters çevrilir → baş sessizlik kırpılır → ses tek ters çevrilir (areverse hilesi). Yalnız iki uçtaki sessizlik gider.
- Yeni kalite kapısı: kelimelerinden belirgin kısa satırlar "kesildi" diye reddedilir (eşik: süre < tahmin×0,45, ≥5 kelime, tahmin >2,0 sn).
- Ses hız modeli gerçek Edge-TTS ölçüleriyle kalibre: TR `(0.9, 2.8)`, EN `(0.9, 3.6)`.

### 3. Bozuk EN videosu silindi ve yeniden yayınlandı (PR #127, merge `2dd497b`)
- `shorts_engine/delete_video.py` + `.github/workflows/delete_video.yml` (silmeden önce başlığı gösterir, ikinci onay ister).
- `4Z6PW-Xgkug` **silindi**, düzeltilmiş hali `p5q_XbpXgsI` yayınlandı (transcript tam ✓, 00:39, Public).

### 4. TR başlık A/B testi (PR #128, merge `bbef641`)
- `futbol_17_dokuz_numara.json` → **A**: "3 EFSANEVİ 9 NUMARAYI KAÇ/3 TANIYORSUN?" → `OpcAEytiL8w` (00:37)
- `futbol_18_dokuz_numara_b.json` → **B**: "3 EFSANEVİ 9 NUMARAYI - 3/3 Yapabilir misin?" → `BWzAOR1Wntk` (00:41)
- Aynı tema, aynı gün, ardışık yayın; tek fark başlık çerçevesi.
- Oyuncular: Müller, Nazário, Shearer (A) / Batistuta, Suárez, Weah (B).

## Kullanıcı Kararları
- Bozuk EN videosu (0 görüntülenme): **sil + yeniden yayınla** ✓ yapıldı.
- Eski 8 hız bozuk EN Data videosu: **olduğu gibi bırak** (silinmemeli/gizlenmemeli).
- TR başlıkları: **A/B test** ✓ yapıldı.
- TR videosu `7cDJbJxjv3I` (aynı çakışma hatası, ama 196 görüntülenme): **yerinde bırak**.

## Doğrulama
- Testler: **126 geçti, 1 skipped**. Paket doğrulama: **38 pack, 0 error, 0 warning**.
- Yerel: 38 paketin tamamı ses zamanlaması denetiminden geçti (çakışma yok, sesler video içinde).
- CI: 3 gerçek Edge-TTS yayını (TR `OpcAEytiL8w`, TR `BWzAOR1Wntk`, EN `p5q_XbpXgsI`) — hepsi çakışmasız ve transcript tam.

## Canlı Kanallar

| Kanal | Sağlık | Kanal |
|---|---|---|
| en-data | ok | `@quizengfoot` |
| en (quiz) | ok | `@QuizENGFoot` |
| tr (quiz) | ok | `@SelcukSeker1471` |
| tr-story | ok | `@selcukseker4503` |
| canvas | ok (upload-only) | `@CanvasVideoss` |

## Bugün Yayınlananlar
| Video ID | Kanal | Süre | Not |
|---|---|---|---|
| `OpcAEytiL8w` | tr | 00:37 | A kolu (KAÇ/3) |
| `BWzAOR1Wntk` | tr | 00:41 | B kolu (3/3) |
| `p5q_XbpXgsI` | en | 00:39 | düzeltilmiş yeniden yayın |
| `3PYc_s0dbTw` | en | 00:39 | Serie A quiz |
| `6MlWAM4UGzU` | tr | 00:40 | 10 numara (eski hata içerir, bırakıldı) |
| `7cDJbJxjv3I` | tr | 00:38 | 10 numara, 196 görüntülenme, hata içerir ama bırakıldı |

## Sıradaki Adımlar
1. **A/B ölçümü**: 48–72 saat sonra `video_performance.yml --channel tr` çalıştır; `OpcAEytiL8w` (A) ve `BWzAOR1Wntk` (B) görüntülenmelerini karşılaştır.
2. TR kuyruğu boş (`futbol_19...` gerekiyor) — yeni paket üretmeden önce A/B sonucu beklenebilir.
3. EN kuyruğunda 8 paket kaldı (`en_football_13...`).
4. 8 hız bozuk EN Data videosu bilinçli olarak bırakıldı; konu profili daraltma kararı hâlâ açık.

## Önemli Dosyalar
- `shorts_engine/services/quiz_voiceover.py` — ses zamanlaması, `fit_specs_to_voice`, `voice_fits`, `truncated_lines`, `measured_durations`.
- `shorts_engine/services/tts_service.py` — `trim_silence` (areverse hilesi ile güvenli kırpma).
- `shorts_engine/orbit_quiz.py` — render + ses + ölçülen süreyle yeniden render.
- `shorts_engine/qc.py` — çakışma ve kesik satır denetimi.
- `shorts_engine/delete_video.py` — video silme aracı.
- `tests/test_voice_timing.py` — 12 ses zamanlaması testi.

---

# Oturum Durumu — 2026-12-22 (kuyruk doldurma)

## Bu oturumda yapılan iş

### 1. TR A/B ölçümü kirlenmesin diye "hold" mekanizması
- `shorts_engine/auto_upload.py` → `is_on_hold()`: `"hold": true` taşıyan paket seçimden çıkarılır, uploader onu atlar.
- `shorts_engine/release_packs.py`: karar verildiğinde bekleyiş kaldırılır ve kazanan başlık formatı hook'a yazılır.
  - `python -m shorts_engine.release_packs --winner a|b` → `3 EFSANEVİ {subject} KAÇ/3 TANIYORSUN?` / `3 EFSANEVİ {subject} - 3/3 Yapabilir misin?`
  - `python -m shorts_engine.release_packs --all` → yalnız beklemeyi kaldırır.
- **Düzeltilen hata:** `subject.lower()` Türkçe büyük/küçük harf kuralını bozuyordu ("9 NUMARAYI" → "9 numarayi"). `turkish_lower()` eklendi; çeviri `.lower()`'dan **önce** yapılıyor, yoksa "I" çoktan "i" olmuş olur.
- Test: `tests/test_hold_release.py` (14 test).

### 2. Yeni TR Quiz paketleri (3 adet, hepsi hold'lu)
| Dosya | Cevaplar | Not |
|---|---|---|
| `futbol_19_dokuz_numara_c.json` | Van Basten / Hugo Sánchez / Paolo Rossi | 9 numara teması, `hold: true` |
| `futbol_20_dokuz_numara_d.json` | George Best / Ian Rush / Les Ferdinand | `hold: true` |
| `futbol_21_dokuz_numara_e.json` | Cristiano Ronaldo / Ronaldo Nazário / Batistuta | `hold: true` |
- Üçü de `"use_winner_hook": true`, `"winner_hook_subject": "9 NUMARAYI"`.
- **Doğrulama:** 47 pack, 0 error, 0 warning.
- **Not:** A/B ölçümü bitene kadar bu paketler yayınlanmaz; ölçüm en az **2027-01-02 16:50 UTC**'den önce temizlenmez.

### 3. EN Quiz için 6 yeni paket
`en_football_18_playmakers`, `en_football_19_expensive`, `en_football_20_ballon`,
`en_sport_11_nba2`, `en_sport_12_f1legends`, `en_mix_18_movies2`.
- EN kuyruğu 17 → **23** paket. 6 kullanılmamış paket normal scheduled akışta kullanılacak.

### 4. TR Story: 8 yeni bölüm
- `kapi_goruntusu/part1..4.json` — güvenlik kamerası serisi (4 bölüm).
- `standalone/eski_telefon.json` — çekmecedeki eski telefon çaldı.
- `standalone/otel_odasi.json` — otelde oda benim adıma.
- `standalone/eski_arkadas.json` — eski arkadaş hatırlatmadığı bir geceden bahsetti.
- `standalone/eski_gunluk.json` — ikinci el masanın çekmecesinde günlük.
- **`SERIES_ORDER` düzeltildi:** `kapi_goruntusu` eklenmeden seri hiç seçilmiyordu.
- **Semantik benzersizlik:** `kilit_icin_ses` (kilit kodu) `daire4` kilit/anahtar temasıyla, `eski_kisi` (numara) `ters_kapi` ile örtüştüğü için ikisi de değiştirildi.
- **Türkçe karakter düzeltmesi:** yeni dosyalarda ASCII kalmış "kapiyi ac / once / yil" gibi yazımlar düzeltildi.
- **Doğrulama:** 29 episode'ın tamamı render oldu (1080x1920, ses var, 18–27 sn); kare görüntüsünde Türkçe karakterler doğru.

### 5. Canvas: 4 yeni animasyon
`video11_bilmece_topu`, `video12_ters_dondurucu`, `video13_mikro_dunya`, `video14_ipucu_makinesi`.
- Queue 16 → **24** kayıt; her animasyon için iki seed.
- **Düzeltme:** `video13`'te "HANGİ HÜCRE BÖLÜNECEK?" çerçeveden taşıyordu. `drawFit()` eklendi (font küçülür, konum kırpılır, arkasına koyu zemin gelir); alt metinler de aynı muameleyi aldı.
- `canvas_shorts/render.js` artık standart `PUPPETEER_EXECUTABLE_PATH` değişkenini destekliyor (CI'da değişmez, yerelde başka bir tarayıcı kullanılabilir).

### 6. EN Data: 7 yeni konu
| Klasör | Yeni soru | Ana rakam |
|---|---|---|
| `data_shorts_neurons` | How Many Neurons Are in Your Brain? | 86 milyar |
| `data_shorts_hairs` | How Many Hairs Do You Lose Every Day? | 100.000 / 50–100 gün |
| `data_shorts_words` | How Many Words Do You Speak Every Day? | 16.000 gün |
| `data_shorts_birds` | How Many Bird Species Are There? | 9.700 tür |
| `data_shorts_bloodcells` | How Many Blood Cells Do You Replace Every Second? | 2 milyon/sn |
| `data_shorts_trees` | How Many Trees Have We Cut Down? | 3,04 trilyon, %46 kayıp |
| `data_shorts_sand` | How Long to Count Every Grain of Sand? | 237 milyar yıl |
- **Sorular yeniden yazıldı:** "Dünyada kaç X var?" kalıbı `ants` videosuyla örtüşüyordu; artık yedi sorunun da biçimi farklı.
- **Yanlış veri düzeltildi:** kum spec'indeki "yıldızlar kumdan 26 kat fazla" iddiası kaynaklarda desteklenmiyor (modeller 20:1 ile 10.000:1 arasında) → sahne çıkarıldı.
- **Süre kapısı:** iki caption 5 saniyeye sığmıyordu (`birds` sahne 5, `sand` sahne 4) → yeniden yazıldı.
- **Doğrulama:** 7 klasörün tamamı render oldu; `data.json` ↔ `index.html` eşleşiyor; spec kontrolü "sound".

## Otomatik yayınlama — değişiklik yok
- Native GitHub `schedule:` **eklenmedi**. Mevcut cron-job.org → `workflow_dispatch` akışı aynen korundu.
- Program: Quiz 07:00/13:00, Data 08:00/14:00, Story 09:00/15:00, Canvas 11:00/17:00 UTC.
- Rutin işler elle tek tek tetiklenmedi.

## Doğrulama
- Testler: **142 geçti, 1 skipped** (128 → 142; 14 yeni hold/release testi).
- Quiz validator: **47 pack, 0 error, 0 warning**.
- Render: 8 TR Story + 4 Canvas + 7 EN Data yerelde üretildi ve görsel olarak kontrol edildi.
- Edge-TTS yerelde çalışmıyor (`speech.platform.bing.com` ağ kısıtı) → EN Data voiceover CI'da üretilecek.

## Sıradaki adımlar
1. **TR upload'larını tut.** A/B ölçümü bitene kadar TR Quiz paketi yayınlama; ölçüm en az 2027-01-02 16:50 UTC'den sonra değerlendirilsin.
2. A/B sonucu netleşince `python -m shorts_engine.release_packs --winner a|b` çalıştır → bekleyen 3 TR paketi kazanan formatla yayına girer.
3. TR Story kuyruğu 8 bölüm hazır; cron-job.org 09:00/15:00 akışı bunları sırayla alacak.
4. Canvas kuyruğu 24 kayıt; yeni 4 animasyon 11:00/17:00'de sıraya girecek.
5. EN Data kuyruğu 19 kayıt; 7 yeni konu voiceover sonrası yayınlanacak.

---

# Oturum Durumu — Canvas kanalı içerik denetimi

## Kullanıcı bildirimi
"Canvas kanalında animasyon videosu değil hikaye var."

## Bulgular — bu oturumun değişikliği DEĞİL, önceden gelen bir içerik
- Kanalda görülen video `GTgQSi_UUAw` = **"Mühendis 50.000$ İstifa Etti!"** (`video9_vector_story`).
  Teknik olarak bir canvas animasyonu (`<canvas>` + `__stepFrame`), ama **narratif**:
  karakter, pozlar (walk/coin/clock/plead) ve hikâye anlatımı.
- **Zaman çizelgesi:**
  - `d4d2c9c` — `video9_vector_story` prototipi eklendi.
  - `bda116a` — kuyruğa girdi.
  - `2026-12-31 17:01 UTC` — run `53004442547` (cron-job.org'un 17:00 dispatch'i) ile yayınlandı.
  - `20:14 UTC` — bu oturumun PR #130 merge'i. **Yayın merge'den 3 saat önce olmuştu.**
- `git show a58759f -- shorts_engine/auto_canvas_upload.py` diff'i sadece **8 kaydın sona eklenmesi**;
  mevcut hiçbir kayıt taşınmadı, silinmedi, sırası değişmedi.

## Yapılan düzeltme
1. `video9_vector_story` Canvas kuyruğundan **çıkarıldı** (artık yeni seed'le tekrar yayınlanmaz).
2. Her kuyruk kaydına açık bir **`kind`** alanı eklendi: `simulation` (11), `puzzle` (9), `battle` (3).
3. `ALLOWED_KINDS = {"simulation", "puzzle", "battle"}` ve `is_canvas_kind()` eklendi.
   `pick_next()` yanlış türlü bir kaydı **atlar** (hata günlüğü yazar, kuyruğu durdurmaz).
4. `canvas_shorts/video9_vector_story/index.html` başına "bu prototip yayınlanmaz" notu eklendi.
5. Test: `tests/test_canvas_channel.py` (8 test).

## Kuyruk durumu (düzeltme sonrası)
- Canvas: 23 kayıt, 16 yayınlanmış, **8 kalan**, sıradaki `video11_bilmece_topu` (kind=puzzle).
- Diğer kanallar etkilenmedi: EN Quiz `en_football_14_worldcup`, Story `eski_arkadas`,
  Data `data_shorts_neurons`, TR Quiz boş (hold'lu, A/B ölçümü bekleniyor).
- Testler: **150 geçti, 1 skipped**.

## Karar bekleyen
Yayınlanmış `GTgQSi_UUAw` (34 görüntülenme) için bir şey yapılmadı. Kullanıcının
kendi kuralı gereği eski içerikleri olduğu gibi bırakmak tercih edildi; silme
geri alınamaz. İstenirse `shorts_engine/delete_video.py` ile silinebilir.

---

# Oturum Durumu — tüm kanalların denetimi (2026-12-31)

## Kullanıcı sorusu
"Şimdi sıradaki videolarda da anlamsız kanalla uyumsuz videolar olacak mı?"

## Kanal envanteri (doğrulandı)
| Kanal | Yükleyen | İçerik | Durum |
|---|---|---|---|
| @SelcukSeker1471 | TR Quiz | futbol quizi | ✓ |
| @selcukseker4503 | TR Story | chat hikâyesi | ✓ |
| @CanvasVideoss | Canvas | animasyon | ✓ |
| @QuizENGFoot | EN Quiz + EN Data | futbol quizi + genel bilim | kullanıcı onayı: karışık olabilir |

**Bulgu:** `daily_shorts.yml` (EN Quiz) ve `daily_data_shorts.yml` (EN Data) aynı
`YOUTUBE_TOKEN_EN` secret'ını kullanıyor → `@QuizENGFoot`. Kullanıcı bu kanalın
karışık kalmasına itiraz etmedi ("karışık olabilir, sorun yok").

## Kuyruk denetimi (sıradaki videolar)
- **Canvas: 23 kayıt, 16 yayınlanmış, 8 kalan** — hepsi temiz:
  - 23/23 `kind` beyanı var (`simulation` 11, `puzzle` 9, `battle` 3).
  - 23/23 çizimde narratif işaret YOK (`SCENES`/`drawCharacter`/`caption`).
  - Sıradaki: `video11_bilmece_topu` (kind=puzzle).
- **TR Quiz: 3 kalan** — `futbol_19/20/21_dokuz_numara_{c,d,e}`, hepsi `hold=True`
  (A/B ölçümü bekliyor, `release_packs.py` çalıştırılmadı).
- **EN Quiz: 12 kalan** — hepsi quiz formatında (3 soru/paket).
- **TR Story: 8 kalan** — hepsi chat formatında (`contact_name`, `messages`).
- **EN Data: 7 kalan** — `neurons`, `hairs`, `words`, ... (karışık kanal onaylı).

## Ek güvenlik katmanı — içerik denetimi
PR #131'deki `kind` kapısı **elle yazılmış etikete** güveniyordu; yanlış
etiketlenmiş bir hikâye sessizce yayınlanabilirdi. İkinci kapı eklendi:
- `NARRATIVE_TOKENS` = `SCENES, drawCharacter, drawPerson, caption, subtitle,
  narrator, dialogue` — yalnızca narratif çizimlerde bulunur.
- `narrative_tokens_found(folder)` → klasörün `index.html`'ini okur.
- `is_animation(item)` → **iki kapı da açılmalı**: `kind` izinli + çizim narratif değil.
- `pick_next()` yanlış etiketli hikâyeyi "declared 'simulation' but its drawing
  is a narrated piece (SCENES, drawCharacter, caption)" mesajıyla atlar.
- Testler: `tests/test_canvas_channel.py` 14 test (8 → 14).

## Test sonucu
**156 geçti, 1 skipped** (önceki: 150).

---

# Oturum Durumu — satranç içeriği (2026-12-31)

## Kullanıcı sorusu
"Bu satranç içeriği dedim ya, ona ne oldu?"

## Bulgu
`docs/performance-review.md` bölüm 6'da satranç içeriği **önerilmiş, hiç
uygulanmamıştı**. Öneri "ayrı kanal olsun" diyordu; yeni kanal kullanıcı
onayı gerektirdiği için içerik kanal bağımsız üretildi.

## Üretilen içerik (TR, "3 soru / kaç/3" biçimi)
- `video15_satranc_mate` — 3 mat sorusu (arka sıra, vezir desteği, boğma matı)
- `video16_satranc_findthesquare` — 3 saldırı karesi sorusu
- `video17_satranc_guessthepiece` — 3 taş tanıma sorusu

Kuyruk: 29 kayıt, 16 yayınlanmış, **14 kalan**, sıradaki `video11_bilmece_topu`.
Satranç girdileri `kind=puzzle` → iki kapıdan da geçiyor.

## Doğrulama
`python-chess` (MIT) her pozisyonu denetler: doğru cevap gerçekten mat mı,
yanlış seçenekler mat değil mi, saldırı kareleri gerçek mi.
**Doğrulayıcı iki hatamı yakaladı:** `Qg7#` aslında mat değil (kral g8'i
alabiliyor) ve vezirin a1 çaprazı ters yazılmıştı (b2-c3-d4, yukarı).

## Araçlar
- `canvas_shorts/chess_puzzles.json` — bulmaca seti
- `canvas_shorts/make_chess_short.py` — doğrular + `index.html` üretir
- `canvas_shorts/check_render.js` — tarayıcı olmadan runtime hatası arar
- `canvas_shorts/render_frames.js` — **gerçek** çizim (Chrome'suz) + yerleşim kontrolü
- `.github/workflows/render_canvas_preview.yml` — CI'da render (artifact indirilemiyor)

## Gerçek çizimle bulunan iki hata
`render_frames.js` (@napi-rs/canvas) kareleri PNG olarak verdi:
1. **Prompt ortalanmıyordu** — `drawBoard` koordinat yazarken `textAlign='left'`
   yapıyor ve bu prompt'a taşınıyordu; metin 360px'ten başlıyordu.
   Otomatik küçültme (`fitFont`) eklendi, `textAlign` açıkça ayarlandı.
2. **Dört seçenekli taş videosunda çakışma** — D seçeneği ile açıklama üst
   üste biniyordu. Seçenek aralığı 44px'e çekildi.

Yerleşim kontrolü artık pikselden ölçüyor: başlıklar ortalanmalı ve
çerçeveye taşmamalı. Hata geri getirildiğinde yakalandığı doğrulandı.

## Test sonucu
**171 geçti, 1 skipped** (önceki 170 → 156 → 150).

## Kanal kararı — açık
Satranç şu an Canvas kanalında (`@CanvasVideoss`). Performans incelemesi
"ayrı kanal" öneriyordu; içerik hazır, taşımak tek satır. Ayrı kanal için:
yeni YouTube kanalı + `YOUTUBE_TOKEN_CHESS` secret'ı +
`authorise_channel.py`'ye giriş + workflow.

---

# Oturum Durumu — educatorChess kanalı (2026-12-31)

## Kullanıcı
"educatorChess diye kanal açtım, onamı atak animasyonum" → **evet**, oraya
gidiyor. Performans incelemesi bölüm 6 zaten ayrı kanal öneriyordu; kanal
açıldığı için o öneri artık uygulanabilir.

## Yapılan
Satranç videoları Canvas kuyruğundan **ayrıldı**:
- `shorts_engine/auto_canvas_upload.py`:
  - `CANVAS_QUEUE` (animasyon kanalı) — satranç girdileri çıkarıldı, 23 kayıt
  - `CHESS_QUEUE` (yeni) — 6 kayıt
  - `QUEUE_DEFAULTS`: kanal → kuyruk, geçmiş dosyası, token, etiket, bildirim
  - `--queue {canvas,chess}` argümanı
- `shorts_engine/channels.json`: `chess` → handle `educatorChess`,
  title `EducatorChess`, scopes `["upload"]`
- `shorts_engine/auth_setup.py`, `authorise_channel.py`,
  `scripts/check_tokens.py`: `chess` kanalı eklendi
- `shorts_engine/chess_upload_history.json`: yeni, boş
- Workflow'lar: `daily_chess_shorts.yml` (yeni); `authorise_channel`,
  `cleanup_duplicates`, `delete_video`, `fix_titles`, `set_visibility`,
  `token_health`, `video_performance` → `chess` eklendi
- `refresh_thumbnails.yml` **eklenmedi**: canvas renderer'ı yok (Canvas kanalı
  da listede değil), tutarlılık için aynı durumda bırakıldı.
- `docs/chess-channel-setup.md`: kullanıcı için kurulum adımları
- `tests/test_chess_channel.py`: 23 test (kanal zincirinin tamamı)

## Kanal doğrulaması
`https://www.youtube.com/@educatorChess` → **EducatorChess**, "This channel
doesn't have any content" (yeni, boş). Handle `@educatorChess` registry'de.
Bağlama denetimi (`check_channel_binding`) büyük/küçük harf duyarsız
karşılaştırıyor ve yanlış kanal seçilirse yayınlamadan reddediyor.

## Kullanıcının yapması gereken (tek adım)
```bash
python -m shorts_engine.auth_setup --channel chess --publish
```
Tarayıcıda **EducatorChess**'i seç → token yazılır, kanal bağlaması
denetlenir, `YOUTUBE_TOKEN_CHESS` secret'ına publish edilir.

Ardından cron-job.org'a 12:00/18:00 UTC için iki iş:
`POST .../actions/workflows/daily_chess_shorts.yml/dispatches`

## Test sonucu
**195 geçti, 1 skipped** (önceki 171 → 156 → 150).
