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
