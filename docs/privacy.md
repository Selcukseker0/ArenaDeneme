# Gizlilik Politikası

**Son güncelleme:** 31 Aralık 2026

## Kapsam

Bu politika, [ArenaDeneme](https://github.com/Selcukseker0/ArenaDeneme)
deposunda bulunan YouTube Shorts üretim hattını ("Uygulama") ifade eder.
Uygulama tek bir kullanıcı tarafından, yalnızca kendi YouTube kanalları
için çalıştırılır.

## Toplanan veri

Uygulama **kendi YouTube kanallarının** videolarını listeler, başlıklarını
günceller ve kopyaları gizli (`private`) yapar. Bunun dışında hiçbir
YouTube verisi toplanmaz veya işlenmez.

Uygulama, sahibinin YouTube kanalına erişmek için bir OAuth 2.0 jetonu
kullanır. Jeton şu bilgileri içerir:

- YouTube API erişim jetonu ve yenileme jetonu
- OAuth istemci kimliği ve istemci sırrı
- Onaylanmış kapsam listesi (`youtube.upload`, `youtube.force-ssl`)

## Verinin saklanması

- Jetonlar **yalnızca sahibinin bilgisayarında** (`shorts_engine/token*.json`)
  ve GitHub deposunun **şifreli repository secret'larında** tutulur.
- Jetonlar hiçbir zaman log'a yazılmaz, ekrana basılmaz veya bu depoya
  commit edilmez.
- Üretilen video dosyaları ve yükleme geçmişi yalnızca sahibinin
  bilgisayarında ve GitHub deposunda tutulur.

## Üçüncü taraflar

Uygulama, sahibinin onayı dışında hiçbir üçüncü tarafa veri göndermez.
Video üretimi için Google'ın Gemini ve YouTube API'leri ile
`edge-tts` servisi kullanılır; bu servisler kendi gizlilik
politikalarına tabidir.

## Sahibinin hakları

Sahibi, istediği anda [myaccount.google.com/permissions](https://myaccount.google.com/permissions)
adresinden uygulamaya verdiği erişimi iptal edebilir. Bu, yenileme
jetonunu anında geçersiz kılar.

## Değişiklikler

Bu politika değiştirildiğinde deponun `main` dalındaki en güncel sürümü
geçerlidir.
