# Kanal önizlemeleri ve izlenmeyen videolar

## Sıradaki videoyu yayınlanmadan önce izlemek

Her kanalın sıradaki videosu, yayınlanmadan önce çizilip bir
artifact olarak eklenebilir. **Hiçbir şey yüklenmez.**

```bash
gh workflow run preview_next.yml -f channel=canvas
```

Kanallar: `canvas`, `chess`, `en-data`, `tr`, `tr-story`.

Run bittiğinde "Artifacts" bölümünde `preview-<kanal>` adlı bir dosya
olur. İçinde `<kanal>.mp4` vardır. Bu dosya, yayınlanacak videoyla
**birebir aynı** dosyadır: aynı çizim, aynı tohum, aynı ses.

Artifacts 14 gün saklanır.

### Elle çalıştırmak

```bash
python -m shorts_engine.auto_canvas_upload --queue canvas --render-only
python -m shorts_engine.auto_canvas_upload --queue chess  --render-only
python -m shorts_engine.auto_data_upload  --render-only
python -m shorts_engine.auto_upload       --channel tr --render-only
python -m shorts_engine.auto_chat_upload   --render-only
```

Uploader hazırlanan dosyanın yolunu `PREVIEW=` ile bir satır olarak
yazar ve durur. Yükleme yapılmaz.

## İzlenmeyen videoları gizlemek

```bash
gh workflow run hide_unwatched.yml -f channel=canvas -f apply=true
```

Bir video şu iki şartı birlikte tutuyorsa "izlenmemiş" sayılır:

- **5 veya daha az** izlenme
- **2 günden** eski (yeni videoya şans verilir)

Bu videolar `private` yapılır — **silinmez**, geri alınabilir.

`apply=false` (varsayılan) yalnızca rapor yazar, hiçbir şeyi
değiştirmez. `apply=true` gizlemeyi yapar.

Her çalıştırma `shorts_engine/unwatched_report_<kanal>.json` dosyasına
yazar. Dosyada kanalın **bütün** videoları, izlenme sayıları ve yaşları
yla durur; hangisinin neden seçildiği veya neden seçilmediği görülür.

Zamanlanmış çalıştırma her sabah 06:23 UTC'de bütün kanalları temizler.
Elle çalıştırmada `apply` verilmezse gizleme yapılmaz, sadece rapor
yazılır.

### Eşiği değiştirmek

```bash
gh workflow run hide_unwatched.yml -f channel=canvas -f apply=true \
  -f max_views=10 -f min_age_days=7
```
