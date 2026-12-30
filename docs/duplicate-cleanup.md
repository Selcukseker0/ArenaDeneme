# Duplicate Shorts temizliği

Kanaldaki aynı videonun birden fazla kopyasını bulup `private` yapan araç:
`shorts_engine/manage_duplicates.py`.

## Nasıl çalışır

1. Kanalın kendi yüklemeleri listelenir (uploads playlist → `videos.list`).
2. Kopyalar **içerik** ile eşleştirilir, başlıkla değil:
   - Kimlik, açıklamanın ilk satırıdır (paketin CTA metni). Her paketin kendi
     CTA'sı vardır, 36 pakette de benzersizdir.
   - Süre, ikinci sinyaldir: aynı paketin iki yüklemesi aynı uzunluktadır.
     CTA çakışır ama süreler farklıysa iki farklı bölümdür, birleştirilmez.
   - Başlık yalnızca açıklaması olmayan videolar için kullanılır.
3. Hayatta kalacak kopya **en çok izlenen**dir (eşitlikte en eski yükleme).
   Zaten `private` olan bir kopya asla hayatta kalan olamaz.
4. Diğer kopyalar `private` yapılır (geri alınabilir). `--delete` kalıcı
   silme yapar.
5. Gizlenen videoların upload history kayıtları hayatta kalan videoya
   yönlendirilir; defter gizli bir videoyu göstermez.

> Başlığa göre gruplama **kullanılmaz**: erken yüklemeler jenerik başlık
> şablonu kullanıyordu ("FUTBOL #1 | 3 Zor Soru!"), bu yüzden iki farklı bölüm
> aynı başlığı taşıyor, tek bir bölüm ise iki farklı başlıkla yayınlanmıştı.

## Token gereksinimi

Araç kanalın videolarını listeleyip görünürlüğü değiştirebilmelidir; bu için
`youtube.force-ssl` kapsamı gerekir. Günlük yükleme iş akışındaki token
sadece `youtube.upload` kapsamına sahiptir ve **yükseltilemez**: bir refresh
token yalnızca kullanıcının zaten onayladığı kapsamlara genişletilebilir.

### Yeniden yetkilendirme (her kanal ayrı)

```bash
# 1. Tarayıcıda açılacak OAuth onayı (client_secrets.json gerekir)
python -m shorts_engine.auth_setup --channel en-data

# 2. Çıktıda HER İKİ kapsam da görünmeli:
#    Granted scopes: https://www.googleapis.com/auth/youtube.upload,
#                    https://www.googleapis.com/auth/youtube.force-ssl
#    ardından hazır `gh secret set` komutu yazdırılır.
```

`--channel` seçeneği doğru token dosyasını seçer ve doğru secret komutunu
yazdırır:

| `--channel` | Token dosyası | GitHub secret |
|---|---|---|
| `en-data` | `shorts_engine/token_uk.json` | `YOUTUBE_TOKEN_EN` |
| `tr` | `shorts_engine/token.json` | `YOUTUBE_TOKEN_TR` |
| `tr-story` | `shorts_engine/token_story.json` | `YOUTUBE_TOKEN_STORY` |
| `canvas` | `shorts_engine/token_canvas.json` | `YOUTUBE_TOKEN_CANVAS` |

Secret'a yazmadan önce dosyayı doğrulayabilirsiniz:

```bash
python -m shorts_engine.auth_setup --check --channel en-data
```

Çıktı `The token can list and hide existing videos.` değilse kapsam eksiktir.

Onay ekranında yalnızca "upload" izni görünüyorsa, OAuth istemcinin consent
screen yapılandırmasına (Google Cloud Console → APIs & Services → OAuth
consent screen) kapsamları ekleyin ve Google hesabınızdan bu uygulamaya
verilen erişimi iptal edip (`myaccount.google.com/permissions`) tekrar
yetkilendirin.

## Çalıştırma

```bash
# Önce önizleme (hiçbir şey değiştirmez)
gh workflow run cleanup_duplicates.yml --ref main -f channel=en-data -f dry_run=true

# Sonra gizle
gh workflow run cleanup_duplicates.yml --ref main -f channel=en-data
```

`channel` değerleri: `en-data`, `tr`, `tr-story`, `canvas`.
`delete=true` verilirse videolar kalıcı olarak silinir (varsayılan: `private`).

Sonuç `shorts_engine/duplicate_report.json` dosyasına yazılır ve workflow
tarafından `main`'e commit edilir. Kapsam hatası olursa rapor
`token_scopes` / `requested_scopes` alanlarını içerir.
