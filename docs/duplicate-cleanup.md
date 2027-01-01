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

## Token 7 gün sonra ölüyor — kalıcı çözüm

OAuth uygulaması Google Cloud Console'da **"Testing"** yayın durumundaysa
Google, test kullanıcılarına verilen refresh token'ları **7 gün sonra** sona
eridir. Belirti şudur:

```
google.auth.exceptions.RefreshError: invalid_grant: Token has been expired or revoked.
```

Bu, ağ hatası değil ve tekrar denemekle düzelmez; token'ın yenilenmesi
gerekir. Kalıcı çözüm:

1. Google Cloud Console → **APIs & Services → OAuth consent screen**
2. **Publish app** → **In production**
3. *Ancak bundan sonra* onay verip token'ları yenile.

> **Sıra önemli.** Uygulama "Testing" durumundayken verilen onaylar 7 günlük
> token üretir; durumu "In production"a çevirdikten sonra **yeniden onay**
> almak gerekir, çünkü eski token'lar kendi sürelerini doldurur. Önce
> "Publish app", sonra onay — tersi hâlde bir hafta sonra aynı sorun tekrar
> eder.

"Testing" durumundayken token'lar 7 günde bir ölürse uygulama yalnızca kendi
kullanıcıları için çalışır. YouTube Data API `youtube.upload` ve
`youtube.force-ssl` kapsamları hassas kapsamdır; "In production"a geçtikten
sonra doğrulanmamış uygulama uyarısı çıkabilir. Bu uyarı tek kullanıcılı
kendi projede sorun değildir, ancak doğrulama istenirse kapsamları
Google Cloud Console'da tanımlamanız gerekir.

Haftalık `token_health.yml` koşusu bu yüzden var: token öldüğünde sessizce
kalmaz, rapor `shorts_engine/health_report.json` dosyasına düşer.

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

## Tarayıcıdan yetkilendirme (Python kurmadan)

Bazı durumlarda `auth_setup`'ı kendi makinenizde çalıştırmak pratik olmaz
(paket kurulumu, `client_secrets.json` bulamama...). GitHub Actions runner'ı
Google'a erişebildiği için onay adımının tamamı orada yapılabilir.

**1. Onay bağlantısını alın** (kod vermeden çalıştırın):

```bash
gh workflow run authorise_channel.yml --ref main -f channel=en-data
```

Run log'unda çıkan `https://accounts.google.com/o/oauth2/v2/auth?...` bağlantısını
açın, **@QuizENGFoot** kanalının sahibi hesapla giriş yapın ve **"Allow"**
deyin.

**2. Kodu geri verin.** Yönlendirme `http://localhost:8765` adresine olur ve
tarayıcınızda açılmaz — bu normaldir. Adres çubuğundaki bağlantıdan `code`
parametresini kopyalayın:

```
http://localhost:8765/?code=4/0AeanS0b...&scope=...
                                 ^^^^^^^^^^^ bu kısım
```

**3. Aynı workflow'u kod ile tekrar çalıştırın:**

```bash
gh workflow run authorise_channel.yml --ref main -f channel=en-data -f code="4/0AeanS0b..."
```

Workflow kodu takas eder ve kapsamları doğrular. `action` girdisi ne yapılacağını
belirler:

| `action` | Ne olur |
|---|---|
| `skip` (varsayılan) | **Sadece token yenilenir**, kanalın videolarına dokunulmaz |
| `dry-run` | Kopyalar listelenir, hiçbiri gizlenmez |
| `clean` | Kopyalar `private` yapılır, history güncellenir |

`tr-story` ve `canvas` için **`skip` kullanılır**: bu kanallarda doğrulanmış
duplicate yok, temizlik yapılmayacak. `en-data` ve `tr` için önce `dry-run`,
sonra `clean` çalıştırılır.

Her kanal **kendi onayını** alır. `include_granted_scopes` kullanılsaydı tek
onay dört kanalı birden kapsardı, ama o zaman Google eski onayı koruyordu:
iptal edilmiş bir token için geri gelen onay da iptal edilmiş oluyor ve
yenilenen token bir saat sonra ölüyordu. Artık her kanal kendi onayını
alıyor, böylece her kanalın kendi refresh token'ı oluyor.

Workflow token'ı bir artifact olarak da bırakır. `GH_PAT` secret'ı
(admin yetkili bir PAT) tanımlıysa secret'ı doğrudan günceller; değilse
artifact'taki dosyayı indirip secret'a yazabilirsiniz.

**Önerilen yol** — değeri `stdin` üzerinden gönderen komut. Böylece hiçbir
kabuk JSON'daki tırnaklara dokunmaz:

```bash
# artifact'ı indirdikten sonra
python -m shorts_engine.auth_setup --publish --channel en-data --publish-dir ~/Downloads/youtube-token-en-data
python -m shorts_engine.auth_setup --publish --channel tr --publish-dir ~/Downloads/youtube-token-tr
```

`--publish-dir` klasördeki en yeni `token*.json` dosyasını bulur; `--channel`
verildiğinde o kanalın beklediği dosya adını tercih eder, böylece klasörde
birden fazla token varsa yanlış secret'a yazılmaz.

Elle yapmak isterseniz:

```bash
gh secret set YOUTUBE_TOKEN_EN --body "$(cat ~/Downloads/youtube-token-en-data/token_uk.json)"
```

PowerShell kullanıyorsanız:

```powershell
gh secret set YOUTUBE_TOKEN_EN --body (Get-Content -Raw "$HOME/Downloads/youtube-token-en-data/token_uk.json")
```

> **Dikkat:** `gh secret set --body` değeri kabuğa gösterir; PowerShell'de
> JSON'daki tırnaklar bozulup secret'a geçersiz metin olarak yazılabilir.
> Bozuk bir secret cleanup raporunda "not valid JSON" hatası olarak görünür
> ve `token_value_shape` alanı değerin neden bozulduğunu (kesildi mi, tırnak
> kaçmış mı) credential'i göstermeden anlatır. `--publish` bu tuzağı ortadan
> kaldırır.

`gh` kurulu ya da oturum açık değilse GitHub web arayüzünü kullanın:
**Settings → Secrets and variables → Actions → New repository secret**,
adı `YOUTUBE_TOKEN_EN`, değer ise token dosyasının içeriği. Değeri elle
yapıştırmak için dosyayı düz metin olarak yazdırın:

```bash
python -m shorts_engine.auth_setup --print-secret --token-path shorts_engine/token_uk.json
```

(Parmak izi `stderr` üzerinden yazdırılır; yapıştırılacak JSON `stdout` üzerindedir.
Böylece ekranda "doğru dosya mı?" sorusunu da cevaplayabilirsiniz.)

GitHub secrets API'si bir uygulama entegrasyonuna (`GH_TOKEN`) izin vermez;
secret'ı yazmak için kendi hesabınızla giriş yapmanız gerekir. Aynı sebepten
`gh secret set` çalışmıyorsa web arayüzü tek yoldur.

Onay ekranı `youtube.force-ssl` seçeneğini göstermiyorsa, OAuth istemcinin
consent screen yapılandırmasında kapsamları güncelleyin (aşağıya bakın).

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

## Başlık hizalama

Eski yüklemeler başlık olarak seri sayısını taşıyordu (`FUTBOL #1`). Bu bir
arşiv kaydı gibi görünüyor ve iki farklı pack aynı başlığı taşıyabildiği için
kanalda "FUTBOL #2" gibi tekrar eden başlıklar oluştu. Güncel yükleme yolu
seriyi bilerek başlıktan çıkarıyor ve başlığı hook'tan üretiyor.

`shorts_engine/fix_titles.py` yüklenen videoların başlıklarını pack'lerin
üreteceği başlıkla hizalar:

- **Yalnızca başlık değişir.** Açıklama, etiketler ve diğer snippet alanları
  API'den okunup aynen geri gönderilir; görünürlük hiç değişmez.
- API'nin kuralı: `videos.update` bir `part` içindeki alanları **tam** değiştirir.
  Atlanan `description`/`tags` **silinir**, `defaultAudioLanguage` "en-US"a
  düşer. Bu yüzden yazılabilir alanların hepsi (`title`, `description`, `tags`,
  `categoryId`, `defaultLanguage`, `defaultAudioLanguage`) geri gönderilir;
  `Output only.` olanlar (`liveBroadcastContent`, `thumbnails`, `channelTitle`,
  `localized`, `publishedAt`, `channelId`) hiç gönderilmez — API onları
  reddeder. `title` ve `categoryId` güncellemede zorunludur.
- Başlık, yükleyicinin kullandığı `_default_upload_metadata` ile üretilir:
  düzeltilmiş video, aynı pack'in yeni yüklemesiyle birebir aynı görünür.
- Sadece history'de kayıtlı videolar ele alınır.

Önce önizleme:

```bash
gh workflow run fix_titles.yml --ref main -f channel=tr
```

Rapor `shorts_engine/title_report.json` dosyasına yazılır. Onayladıktan sonra
uygula:

```bash
gh workflow run fix_titles.yml --ref main -f channel=tr -f apply=true
```

## Token sağlığı

Dört kanalın token'ı da zamanla ölür: Google refresh token'larını bir süre
sonra geçersiz kılar, ve aynı hesabı kullanan kanallardan biri yeniden
onaylandığında diğerlerinin token'ı da düşebil. Belirti, yükleme hâlinde
uzun bir traceback olur.

Durumu tek bakışta görmek için:

```bash
gh workflow run token_health.yml --ref main
```

Rapor `shorts_engine/health_report.json` dosyasına yazılır. Her kanal üç
durumdan birinde olur:

| Durum | Anlamı | Çözüm |
|---|---|---|
| `ok` | Token yenileniyor ve gerekli kapsamlar var | — |
| `scope-limited` | Token çalışıyor ama `youtube.force-ssl` yok | `auth_setup --channel <x>` ile yeniden onayla |
| `revoked` | Refresh token ölmüş (`invalid_grant`) | `auth_setup --channel <x>` + `--publish` |

Token geçersizse yükleme `TokenRevokedError` fırlatır ve hangi adımın
izlenmesi gerektiğini yazar.
