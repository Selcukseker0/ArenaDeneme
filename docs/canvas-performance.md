# Canvas kanalı: neden yeni videolar az izleniyor?

Bu not, kanalın performans verisinin ve çizim denetimlerinin
birlikte gösterdiği şeyi yazıyor. Veriler 2027-01-01 tarihli
`shorts_engine/performance_report_canvas.json` dosyasından geliyor.

## Özet

| Bulgu | Kanıt |
|---|---|
| Kanalın fizik videoları 800–1400 izlenme alıyor | video1, video3, video5, video6, video7, video8, video10 → medyan 1140 |
| Aynı çizimin ikinci yayını 2–4 izlenme alıyor | video1/777 → 4, video3/404 → 2, video5/88 → 2, video6/512 → 2 |
| Çizimler tohumu (seed) okumuyordu | video5 ve video6 hiç `seed` kullanmıyordu; iki yayın birebir aynı video |
| Bozuk yayınlardan biri | video11: bilmecenin cevabı topun rengiyle tutmuyordu; video12: toplar yörüngeden çıkmıyordu |

Yani "yeni videolar garip ve az izlenebilir" hissinin iki ayrı
sebebi var: biri **çizimin kendisinde** (bozuk mekanizma), diğeri
**yayınlama biçiminde** (aynı videonun tekrarı).

## 1. Bozuk çizimler: video11, video12, video13, video14

Yeni kuyruk fizik/satisfying animasyondan metin ağırlıklı ve
sahte-mekanizmalı puzzle formatına kaymıştı:

- **video11 (Bilmece Topu)** — cevap metni, aktif topun rengiyle
  eşleşmiyordu. Altı turun altısında da yanlış top işaretleniyordu.
  Yayınlanan: `g7Q-cpkaH7I`, `wMfSXNTlRdA`.
- **video12 (Ters Döndürücü)** — toplar yörüngeden hiç çıkmıyordu;
  "ilk kim düşer" sorusunun cevabı yoktu. Yayınlanan:
  `ujhA_KcEI78`, `Fe3D64sAhG4`.
- **video13 (Mikro Dünya)** — hücre bölünmek yerine işaretleniyordu.
- **video14 (İpucu Makinesi)** — metin ve dial ağırlıklıydı, ipuçları
  arasında hareket yoktu.

Düzeltildi. Düzeltilmiş sürümler yeni seed'lerle kuyruğa alındı, çünkü
bozuk sürümler kanala çoktan yüklenmişti.

## 2. Aynı videonun tekrarı: dört video hiç kimseye ulaşmadı

Performans raporu, çizimleri arasında büyük bir fark gösterdi:

| Video | Çizim/tohum | İzlenme |
|---|---|---|
| 8 Halkanın Hepsi Kırılır mı? | video3 / 7 | 1126 |
| **İmkansız Halka Kaçışı (Seed #404)** | video3 / 404 | **2** |
| 16 Sarkaç Kusursuz Dalga Oluşturuyor! | video5 / 12 | 1174 |
| **Hipnotik Sarkaç Dalgası (Kulaklıkla İzle)** | video5 / 88 | **2** |
| Her Sekmede Büyüyen Top! | video6 / 33 | 1387 |
| **Top Her Çarpmada Büyürse Ne Olur?** | video6 / 512 | **2** |
| 1 Top 10.000 Topa Dönüşüyor! | video1 / 42 | 1410 |
| **Kaos Modu: 1 Top 10.000'e Çıkıyor!** | video1 / 777 | **4** |

Ölü videoların çizimi, sağlıklı kardeşleriyle **aynı kalitede**:
süre, ses sayısı, hareket miktarı, metin yoğunluğu birebir aynı.
Tek fark, ikisinin **aynı video olması**.

Çizimler kare kare karşılaştırıldığında:

| Çizim | İki tohum arasındaki fark |
|---|---|
| video5 (polyrhythm) | %100 aynı kare, 0.0 px fark |
| video6 (büyüyen top) | %100 aynı kare, 0.0 px fark |
| video3 (kaçış halkaları) | %92.7 aynı kare, 28.5 px fark |
| video2 (altın top) | %0 aynı kare, 453 px fark → 1116 izlenme |
| video4 (territory war) | %4 aynı kare, 434 px fark → 1228 izlenme |

Son iki satır önemli: aynı çizim, *farklı* tohumla gerçekten farklı bir
video verdiğinde izlenme almış. Yani ölü videoların sebebi çizimin
kalitesi değil, **kanalın kendisini tekrar etmesi**.

Sebep koda bakınca açık: `video5` ve `video6` çizimleri `seed`
parametresini **hiç okumuyordu**. Kuyruktaki iki kayıt aynı şeyi
söylüyordu, "farklı" oldukları tek yanlış bilgiydi.

## 3. Ne yapıldı

- **video5** artık tohumdan dalga hızını, sarkaç boyunu, renk başlangıcını
  ve salınım genişliğini okuyor.
- **video6** artık tohumdan başlangıç açısını, fırlatma hızını,
  yerçekimini, büyüme miktarını ve rengi okuyor.
- **video3** artık tohumdan halka sayısını, yarıçap aralığını, açıklık
  genişliğini ve renk sırasını okuyor.

Ve bunu bir **kapı** ile koruyor: `shorts_engine/canvas_qc.py` aynı
çizimin iki tohumunu kare kare karşılaştırır. İkisi %90'dan fazla
aynıysa hata verir ve video yayınlanmaz.

```
python -m shorts_engine.canvas_qc --all
```

## 4. Geriye kalan ders

Tohum, bir çizimi "ikinci bir video" yapmaz. Tohum, çizimin okuduğu bir
sayıdır. Onu okumayan çizim, kuyrukta iki kez görünür ve ikinci kez
hiçbir yere ulaşmaz.

Yeni çizimler eklerken kural: **her kuyruk kaydı kendi başına bir
video olmalı.** Aynı çizimin ikinci tohumu, ilkinden gerçekten
farklı bir şey göstermeli; kapı bunu ölçer.
