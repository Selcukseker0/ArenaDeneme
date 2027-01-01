# Yayın akışı

Her kanal, kendi saatinde YouTube'a video yükleyen bir GitHub Actions
işidir. Zamanlama repoda durur; dış bir servise bağlı değildir.

## Saatler

| Kanal | İş | Saatler (Türkiye) | UTC |
|---|---|---|---|
| Orbit Quiz | `daily_shorts.yml` | 10:00, 16:00 | 07:00, 13:00 |
| EN Data | `daily_data_shorts.yml` | 11:00, 17:00 | 08:00, 14:00 |
| TR Story | `daily_chat_stories.yml` | 12:00, 18:00 | 09:00, 15:00 |
| Canvas | `daily_canvas_shorts.yml` | 14:00, 20:00 | 11:00, 17:00 |
| Chess | `daily_chess_shorts.yml` | 15:00, 21:00 | 12:00, 18:00 |
| Token sağlığı | `token_health.yml` | Pazartesi 11:00 | 08:00 |

Zamanlama `schedule:` bloğunda yazılıdır; her iş aynı zamanda elle
de başlatılabilir (`workflow_dispatch`).

Bir kanalın iki işi aynı anda çalışmaz: her iş kendi `concurrency`
grubundadır. Zamanlayıcının başlattığı bir iş, hâlâ süren işin yerine
geçer; elle başlatılan bir iş hiçbir zaman iptal edilmez.

## Aynı videonun iki kez yüklenmemesi

Bir kanalın iki işi aynı anda başlarsa ikisi de aynı konuyu seçebilir.
Bunu üç önlem engeller:

1. **`concurrency`** — aynı kanalın iki işi aynı anda çalışmaz.
2. **Push birleştirme** (`scripts/push_history.py`) — iki iş aynı anda
   gecmisi guncelleyerse kayitlar birlestirilir, hicbiri kaybolmaz.
   Gecmis dosyasi eklenmeden once, dala ait kayitlar okunur.
3. **Uzak gecmis okunur** — yukleyici, secimden once branch'teki
   gecmisi de okur. Baska bir isin ayirdigi kayit gorulur, boylece ayni
   konu secilmez.

## Yayin gecmisi

Her kanalin gecmisi `shorts_engine/` altindadir:

| Kanal | Dosya |
|---|---|
| Orbit Quiz | `upload_history.json` |
| EN Data | `data_upload_history.json` |
| TR Story | `chat_upload_history.json` |
| Canvas | `canvas_upload_history.json` |
| Chess | `chess_upload_history.json` |

Kayitlar once `planned` (rezervasyon) olarak yazilir, yukleme bitince
video kimligiyle `uploaded` olur. Bir yukleme basarisiz olursa
rezervasyon kaldirilir, boylece konu daha sonra yeniden denenebilir.

## Token yenileme

Bir kanalin OAuth token'i iptal edildiyse (`invalid_grant`) yukleme
basarisiz olur. `authorise_channel.yml` is akisi bunu cozer:

1. Is, `channel` ve `code` olmadan calistirilir; onay adresi
   `authorise_url_<kanal>.txt` dosyasina yazilir.
2. Adres acilir, kanal secilir, onaylanir; adres cubugundaki `code`
   degeri alinir.
3. Is, `code` ile yeniden calistirilir; token yenilenir ve secret'a
   yazilir.

Token'i yazmak icin repository secret'larini yazabilen bir token
gerekir (`GH_PAT` secret'i). Yoksa yenilenen token isin artifact'i
olarak birakilir; bir sonraki calistirmada artifact'tan alinip
secret'a yazilir.

Her kanal kendi onayini alir: `include_granted_scopes` kullanilmaz,
cunku eski onayi genisletmek iptal edilmis bir tokeni geri getirir.

Tokenin sagligi `token_health.yml` ile haftada bir denetlenir; sonuc
`shorts_engine/health_report.json` dosyasina yazilir.

## Olum token'i kurtarma

Token'in secret'ta durmasi tek yeter degil: Google onu her an iptal
edebilir. Bu yuzden yukleme isi token'i once kontrol eder:

1. Secret'taki token yazilir ve canli olarak denenir.
2. Token canli degilse, en son yetkilendisme run'inin artifact'ındaki
   yenilenen token kullanilir.

Boylece bir kanalin token'i iptal edilse bile kanal yayina devam
eder. Token'in hangi kaynaktan gelidigi `shorts_engine/channel_token_sources.json`
dosyasinda ve token raporunda gorunur.

Yenilenen token artifact'i 90 gun yasar: `authorise_channel.yml` her
calistiginda artifact'i yeniden yukler ve eskisini siler. Boylece her
kanalin tek bir uzun omurlu token artifact'i olur.

## Tekrarlanan videolar

Ayni icerik iki kez yuklendiyse `cleanup_duplicates.yml` toplulugu
toplar. Her topluluktan **en cok izlenen** kopya public kalir, digerleri
`private` yapilir (geri alinabilir). Ayrica `duplicate_report.json`
dosyasina ne yapildigi yazilir.

## Yayinlanan video herkese acik mi

Yukleme yalnizca bir video kimligi verir. Video gercekten kanala
ulasti mi, gercekten public mi ve basligi dogru mu, bunu YouTube'a
izleyici gibi sorarak ogrenmek gerekir.

API bunu cevaplayabilir, ama icerik listelemek `manage` kapsami ister.
Canvas ve Chess kanallari bilerek yalnizca `upload` kapsamiyla calisir:
sadece yukleyen bir kanalin daha fazla kapsam istemesi calisan bir
token'i bozmus demektir. Bu yuzden dogrulama YouTube'un herkese acik
tarafina sorulur — `https://www.youtube.com/oembed` — token ve kapsam
istedigini hicbiri yok.

`scripts/check_published_video.py` kanalin yukleme gecmisindeki en son
`video_id`yi okur ve o videoyu kontrol eder. Bes kanalin isleri de
yuklemeden sonra bu adimi calistirir. Elle calistirmak icin:

```
python scripts/check_published_video.py --history shorts_engine/canvas_upload_history.json
```

`video_performance.yml` ise kanalin tum videolarini medyana karsilastirir;
bu icin `manage` kapsami gerekir, bu yuzden Canvas ve Chess'te
calismaz. Bu bir bozuk token degildir: arac kanala hic verilmemis bir
kapsami istiyor. Hata mesaji bunu acikca soyler.

## Canvas kalite kapisi

Canvas kanalindaki her video bir sayfa JavaScript'tir: cizim kod ile
yapilir. Bu hem kanalin iyi olmasini saglar, hem de bir hatayi gormeyi
zorlastirir. Bir bulmacanin cevabi topun rengiyle eslesmiyorsa, ya da
bir "bolunen" hucre gercekten bolunmuyorsa, kaynak kodda bir sey
gunlugu anlatmaz; video yayindan sonra da geri alinamaz.

Bu yuzden her cizim, render'dan **once** calistirilir ve ne yaptigi
okunur. Denetleyici `shorts_engine/canvas_qc.py`, calistirma araci
`canvas_shorts/audit.js` (Node). Denetlenenler:

| Kontrol | Kural |
|---|---|
| Sure | 20–45 saniye |
| Hareket | En az 200 px/s gorsel hareket, en az 2 hareketli sekil/s |
| Ses | En az bir ses olayi; 0.10 s'den uzun sesler ustu uste binemez (`tick` serbest) |
| Metin yogunlugu | Yazilar resmin %18'inden fazla kaplayamaz, ayni anda 150 karakteri gecemez |
| Metin konumu | Her satir 720x1280 icinde olmali |
| Cevap–renk | Cevap metni, sozlesme renginde ve ayni renk bir sekil ekranda olmali |
| Kopya | Ayni cizimin iki tohumu %90'dan fazla ayni kare vermemeli |
| Hikaye | Cizim kodunda sahne listesi veya karakter cizen fonksiyon olmamali |

Kopya kurali, kanalin en cok izlenmeyen videolarini aciklar: dort video
2–4 izlenme aldi, cizimleri ise ayni kardeşleriyle birebir ayniydi.
Cizimler tohumu okumuyordu, yani kanal ayni videoyu iki kez
yayinliyordu. Ayintili analiz `docs/canvas-performance.md` dosyasinda.

Yorumlar kodun disinda tutulur: bir cizimde "caption" kelimesi yalnizca
bir yorumda gecse, cizim yine de animasyondur. Yalnizca kod okunur.

Kapidan gecemeyen cizim yayinlanmaz. Ancak kanal sessiz kalmaz: siradaki
cizim denetlenir ve kuyruktaki hicbir cizim gecemiyorsa ancak o zaman
run basarisiz sayilir. Ayni denetim `daily_canvas_shorts.yml` icinde
ayri bir adim olarak da calisir, boylece hata yuklenmeden once gorulur.

Denetimi elle calistirmak icin:

```
python -m shorts_engine.canvas_qc --all
```

## Canvas'ta eski fizik duyusuna donus

Kanalin yeni cizimleri metin agirlikli bulmacalara kaymisti ve
izlenebilirligi dustu. Eski, memnun edici fizik duyusu geri getirildi:

- `video19_birlesen_toplar` — kucuk toplar birbirine degince birlese
  birlese tek dev bir top kalir.
- `video20_carpisma_zinciri` — bir top birakiliyor, sirayla dokuz topu
  deviriyor.
- `video21_akis_havuzu` — borudan akan su kabi dolduruyor ve tasiriyor.

Bunlarin hepsi gercek fiziği hesaplar (yercekimi, carpisma, birlestirme)
ve kendi sesleri vardir. Yayinlanmis, bozuk surumleri olan `video11` ve
`video12` cizimleri de duzeltildi; duzeltilmis surumler yeni seed'lerle
kuyruga alindi, boylece ayni cizim yeniden yayinlanir.
