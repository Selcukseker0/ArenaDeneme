# Performans incelemesi — 2026-12-31

Ölçüm `shorts_engine/video_performance.py` aracıyla yapıldı. Her video, kanalın
**kendi medyanına** karşı ölçülür; mutlak izlenme sayısı tek başına hiçbir şey
söylemez. Raporlar: `shorts_engine/performance_report_<kanal>.json`.

---

## 1. TR Quiz kanalı (`@SelcukSeker1471`)

16 public Short, toplam **3.487** izlenme.

| Video | Süre | İzlenme |
|---|---|---|
| 3 FUTBOL EFSANESİNİ KAÇ/3 TANIYORSUN? | 32s | **1.207** |
| 3 SÜPER GOLCÜYÜ KAÇ/3 TANIYORSUN? | 31s | **998** |
| BU 3 GEZGİN FUTBOLCUYU KAÇ/3 TANIYORSUN? | 37s | **666** |
| TÜRK YILDIZLARINI KAÇ/3 TANIYORSUN? | 31s | **349** |
| 3 UNDERRATED EFSANEYİ KAÇ/3 TANIYORSUN? | 36s | **249** |
| *sonraki 11 video* | 29–36s | **1–10 arası** |

**İlk 5 video toplam izlemenin %99,5'ini taşıyor. Kalan 11 video, 18 izlenme.**

Bu bir kalite gradyanı değil, bir **dağıtım olayı**. Çünkü:

- Aynı başlık biçimi ("KAÇ/3 TANIYORSUN?"), aynı süre, aynı kanal.
- Ünlülük ayrımı da yok: Buffon–Casillas–Čech (1 izlenme) ile
  Messi–Ronaldinho–Ronaldo (1.207 izlenme) aynı paketteki isimler.
- **Zaman ayrımı keskin.** 5 kazanan 23–25 Aralık arasında; 25 Aralık
  10:12'den sonra yüklenen her şey 1–3 izlenmede kaldı.
- 25 Aralık 09:35'te yüklenen video 998 izlenme aldı; **37 dakika sonra**
  yüklenen video 3 izlenme. Arada paket, başlık biçimi, süre ve konu aynıydı.

Yani fark, **içerikte değil, ne zaman ve nasıl dağıtıldığında**.

| | Kazananlar | Kaybedenler |
|---|---|---|
| Yükleme | elle, düzensiz saatler (15:50, 10:23, 16:10, 09:35) | `daily_shorts` cron'u, tam **07:02 / 13:02** |
| Kanal | @SelcukSeker1471 | aynı |

## 2. EN Data kanalı (`@QuizENGFoot`)

- Medyan 4 izlenme; en iyi video 1.107 (Goalkeeper edition! FOOTY #5).
- "How Long Is 1 Trillion Seconds?" 2 günlükken 1.065 izlenme — veri formatı
  da çalışabiliyor, sadece tutarlı değil.
- Aynı başlığa sahip **7 kopya** var; 6'sı zaten `private` (tekrar temizliği
  yapılmış). Tekrar içerik riski açık değil.

## 3. TR Hikâye kanalı (`@selcukseker4503`)

- Medyan 15. Kazananlar: eski "Aşırı Anlamlı Video" (220), "Ocak ayı
  transferleri" (103), "Metro son durağında" (102).
- Yeni hikâye serileri (Daire 4: 5–9 izlenme) Asansör serisinden (46–93)
  belirgin şekilde geride.

---

## Düşük izlenmeli videolar için karar

**Gizlemeyin, silmeyin.** YouTube'un kendi yönergesi: *"Don't delete videos unless
you have a very, very good reason... keep your videos public or unlist them if
you must."* Düşük izlenme tek başına gerekçe değil; silmek videonun biriktirdiği
izlenme, yorum ve arama trafiğini kalıcı olarak yok eder.

Doğru sıra:

1. **Impression** → gösterildi mi? (Feed'de görünme sayısı)
2. **Swipe-away** → gösterildikten sonra kaç kişi kaydırdı? (İlk kare)
3. **Retention** → izleyenler ne kadar kaldı? (Ortası mı sıkıyor?)

Bunların üçü de YouTube Studio'da, API'de yok. `videos.list` sadece
`viewCount`/`likeCount`/`commentCount` verir — retention eğrisi için Studio
gerekir. Yani "neden düşük" sorusunun cevabı API'de değil, Studio'da.

API'den çözülebilecek kısım şu: **kanalın medyanına göre sıralama** ve
`unseen` / `under-performer` ayrımı. Bunu araç yapıyor.

**Gizleme sadece şu durumlarda:** içerik yanlış/eskimiş, kanalı temsil etmeyen
eski format, ya da birebir kopya. O zaman `unlisted` (silmek değil) — `set_visibility.py`
aracı bunu yapıyor.

## Düşük izlemeyi düzeltme reçetesi

| Belirti | Sebep | Yapılacak |
|---|---|---|
| Feed'de hiç görünmüyor | Konu/kanal uyumu yok | Yeni konu değil, yeni bir açı dene |
| Görünüyor, kaydırılıyor | İlk kare zayıf | İlk 1–2 saniyede sonucu göster |
| İzleniyor, ortada bırakılıyor | Orta yavaşlıyor | Bir adımı çıkar, görsel değişim ekle |
| İzleniyor, beğenilmiyor | Vaat verilmemiş | Vaadi ilk karede ver, sonunda teslim et |

Tek seferde **bir** şeyi değiştirin. Beş video üstünde bir değişkeni test edin,
tek videoyu değil.

---

## 5. Shorts algoritması için içerik hazırlığı

YouTube'un 2026'da açıklanan sinyalleri:

- **31 Mart 2025'ten beri** bir Short her başladığında veya döngüye girdiğinde
  izlenme sayılır, minimum izleme süresi yok. Para kazanan ölçüt artık
  **engaged views** (ilk saniyeleri geçenler). Ham izlenme tek başına anlamlı değil.
- **24 Ağustos 2026**: aynı ilk-kare sayımı tüm formatlara yayıldı.
- Shorts ortalama izleme süresi 2026'da **~16 saniyeye** düştü (2025: 0,79 dk).
  Uzun içerik kazandırmıyor.
- **1 Ekim 2026**: YouTube özgün içeriği öne çıkaracağını açıkladı. Şablonla
  toplu üretilen, yeniden yüklenen içerik dağıtım kaybediyor.
- Uzunluk bir tercih değil, sonuç: 30–40 saniye, %70+ ortalamalama izlenme.

**Şu an için kanıtlanmış reçete (TR kanalından):**

1. Konu tek: **futbol**. NBA, F1, film, ülke, teknoloji paketleri 1–3 izlenme
   aldı. Kanalın konu profili bulanıklaştıkça eşleştirme bozuluyor.
2. Biçim: "3 tane sor, **kaç/3** yaparsın" — açık döngü, kendini puanlama,
   yorum daveti. 30–37 saniye.
3. CTA: "3'te kaç yaptın? Yoruma yaz!" — yorum, etkileşim sinyalidir.

## 6. Satranç ve bulmaca içeriği — sıfır bütçeyle

**Önce bir düzeltme.** Shorts algoritmasının "çocuk içeriğini" tercih ettiği
doğru değil. YouTube'un kendi ifadesi: *"Our system has no opinion about what type
of Shorts you make."* Çocuk/bulmaca içeriğinin öne çıkmasının sebebi algoritmanın
çocuğu sevmesi değil, **biçimin** işe yaraması: anında anlaşılır, açık döngü,
tekrar oynanabilir, cevabın açıklanması tatmin edici. Bizim quiz formatımız
zaten bu. Yani "çocuk tarzı" olmak değil, **bulmaca mekaniği** kazanıyor.

**Ancak kritik bir tuzak var — "Made for Kids".** Çocuk içeriği işaretlenirse
YouTube otomatik olarak şunları kapatır:

- Yorumlar (açılamaz, bizim ana etkileşim kanalımız bu)
- Bildirim zili, end screens, kartlar
- Kişiselleştirilmiş reklamlar (reklam başına gelir düşer)
- Oynatma listelerine kaydetme
- Miniplayer, YouTube Music'te beğeni/beğenmeme

Araştırmaya göre MFK kanalları bu politika sonrası ortalama **%20 daha az
izlenme** aldı ve içerik üretimini %18 azalttı. **Karma kitle içeriği bile
çocuk yönlü sayılır.** Bizim quizlarımızın "3'te kaç yaptın? Yoruma yaz!"
çağrısı yorum kazandırmak üzerine kurulu — bu yüzden kanallar **"Made for
Kids" olarak işaretlenmemeli**. İşaretleme yapılırsa kaybedeceğimiz şey
izlenmeden çok etkileşim ve geri dönüş.

**Sıfır bütçeyle satranç tahtası animasyonu — mevcut yığınla yapılabilir:**

| Katman | Araç | Maliyet |
|---|---|---|
| Tahta çizimi | `shorts_engine/graphics.py` (Pillow) | 0 |
| Kare üretimi → video | ffmpeg (`imageio-ffmpeg` ile geliyor) | 0 |
| Hile hesabı / FEN | `python-chess` (MIT) | 0 |
| Motor analizi | Stockfish (GPL) | 0 |
| Türkçe seslendirme | `edge-tts` (zaten kullanılıyor) | 0 |
| Dikey video kurgusu | `chat_story.py` / `orbit_quiz.py` kalıpları | 0 |

`canvas_shorts/render.js` (Puppeteer) zaten tarayıcı tabanlı animasyon yapıyor;
aynı yaklaşım tahta için de geçerli.

**Öneri:** Satranç **ayrı bir kanal** olsun. Kanalların konu profili karışınca
dağıtım bozuluyor — bunu TR kanalında ölçtük (futbol → NBA/F1/film → 1–3
izlenme). Kanalla birlikte yeni kanal eklemek kullanıcı onayı gerektirir.

## 7. Maliyet denetimi

| Kalem | Durum |
|---|---|
| YouTube Data API v3 | **Fiyat yok.** Kota: günde 100 `videos.insert`, 100 `search.list`, 10.000 birim. Kota satın alınamaz, aşım hata verir, fatura değil. |
| GitHub Actions | Repo **public** → standart runner'lar **sınırsız ücretsiz**. |
| Gemini API | `gemini-3.5-flash-lite` **ücretsiz katmanda**. Faturalandırma ancak billing hesabı bağlanırsa başlar — **bağlamayın**. |
| Pollinations | Anahtarsız klasik uç nokta ücretsiz. Anahtarlı mod "pollen" harcar (1 pollen = 1 $), quest ödülleriyle kazanılabilir. |
| edge-tts, faster-whisper, Pillow, ffmpeg | Tamamen yerel, ücretsiz. |
| Telegram bot token | Ücretsiz. |

**Gerçek risk faturada değil, iki yerde:**

1. **OAuth uygulaması "testing" durumundaysa** refresh token 7 günde ölür ve
   her kanal için yeniden onay gerekir. `token_health.yml` içindeki haftalık
   cron bunun için eklenmişti; kullanıcı kısıtı gereği kaldırıldı, artık
   elle çalıştırılıyor. Uygulamayı "Production"a almak bu işi bitirir.
2. **Şablon/tekrar içerik politikası.** 1 Ekim 2026 sonrası toplu şablon
   üretimi dağıtım kaybediyor. Quiz şablonumuz bu sınırın dibinde; her pakette
   gerçekten farklı hikâye/oyuncu/soru olması gerekiyor.

Ayrıca: YouTube Partner Program geliri **engaged views** üzerinden hesaplanır
(1.000 abone + 90 günde 10 milyon Short izlenmesi). "Made for Kids" işaretli
içerikteki izlenmeler sayılmaz.
