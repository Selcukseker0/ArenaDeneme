# ArenaDeneme — YouTube Shorts üretim hattı

Bu depo, YouTube Data API üzerinden **Shorts** üreten ve yükleyen bir
içerik hattının kaynak kodudur. Dört ayrı kanal için video üretir, hepsini
Google hesabının sahibine ait YouTube kanallarına yükler.

## Ne üretir

| Kanal türü | İçerik | Örnek |
|---|---|---|
| Quiz | Soru-cevap formatında kısa bilgi yarışması | Futbol, coğrafya, tarih |
| Hikâye | Korku/gerilim kısa hikâyeleri | Metroda son vagon, asansör |
| Veri | Bilgi ve gizem ağırlıklı Shorts | Paradoks, bilim, tarih gizemleri |
| Canvas | ASMR ve sakinleştirici görseller | Sarkaç, dalga desenleri |

Her video; senaryo metni, kurgu/seslendirme (`edge-tts`), görseller,
ffmpeg ile render, özel kapak görseli ve YouTube'a yükleme adımlarından
geçer. Yükleme sonrası başlık, açıklama, etiketler ve kategori kanal
adına göre üretilir.

## Nasıl çalışır

- **Python** + `edge-tts` + `faster-whisper` + `ffmpeg` ile video üretimi.
- **YouTube Data API v3** ile yükleme (`videos.insert`), başlık hizalama
  (`videos.update`), kopyaları gizleme (`videos.update` → `private`).
- **GitHub Actions** iş akışları dört kanalı da elle tetiklenebilir şekilde
  çalıştırır; her iş akışı `main` dalına geçmiş ve raporlarını yazar.
- **Yerleşik güvenlik**: yükleme öncesi rezervasyon (reservation) yazılır,
  böylece aynı video iki kez yayınlanmaz. Gizlenen videolar **kalıcı olarak
  silinmez**, yalnızca `private` yapılır.

## OAuth kapsamları

Uygulama YouTube Data API için iki kapsam ister:

- `youtube.upload` — video yüklemek
- `youtube.force-ssl` — kanalın videolarını listelemek, başlığını
  düzeltmek ve kopyaları gizlemek

`youtube.force-ssl` isteği, tarayıcıda bir kez onaylanan kapsam
listesine eklenemez; bu yüzden token yenilemek gerektiğinde onay ekranı
yeniden açılır.

## Gizlilik

Bu uygulama yalnızca sahibinin kendi YouTube kanalları için çalışır.
Verilerin nasıl işlendiği: [Gizlilik Politikası](privacy.html).

## Belge

- [Yayın akışı ve zamanlama](publishing.md)
- [Aynı Shorts kopyalarını temizleme](duplicate-cleanup.md)

## Lisans

Bu depo özel kullanım içindir.
