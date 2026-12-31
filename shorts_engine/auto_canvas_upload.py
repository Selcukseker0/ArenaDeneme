"""Automatic queue uploader for deterministic HTML5 Canvas Shorts.

Renders the next unuploaded animation from `canvas_shorts/` via Puppeteer +
FFmpeg, uploads it to YouTube, logs it in `shorts_engine/canvas_upload_history.json`,
and sends a Telegram notification if configured.
"""
from __future__ import annotations

import argparse
import json
import logging
import subprocess
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from shorts_engine.config import load_settings
from shorts_engine.services.notifier import send_telegram_upload_alert
from shorts_engine.services.youtube_client import upload_video

logger = logging.getLogger(__name__)

CANVAS_QUEUE: list[dict[str, Any]] = [
    {"folder": "video1_multiplying_balls", "seed": 42, "title": "1 Top 10.000 Topa Dönüşüyor! #shorts", "desc": "Toplar kapıdan geçtikçe çoğalıyor! Sonuna kadar izle!\n\n#shorts #satisfying #simulation #physics"},
    {"folder": "video2_golden_ball", "seed": 108, "title": "Altın Topu Takip Et! (99% Kaybediyor) #shorts", "desc": "25 bardak arasından altın topu bulabilir misin? Cevabını yoruma yaz!\n\n#shorts #challenge #quiz #game"},
    {"folder": "video3_escape_rings", "seed": 7, "title": "8 Halkanın Hepsi Kırılır mı? #shorts", "desc": "Top her boşluktan kaçtığında halka parçalanıyor!\n\n#shorts #satisfying #simulation #asmr"},
    {"folder": "video4_territory_war", "seed": 21, "title": "Rengini Seç: Kırmızı vs Mavi vs Sarı vs Yeşil! #shorts", "desc": "Hangi renk kazanacak? Yorumlara tahminini yaz!\n\n#shorts #simulation #satisfying #battle"},
    {"folder": "video5_polyrhythm", "seed": 12, "title": "16 Sarkaç Kusursuz Dalga Oluşturuyor! #shorts", "desc": "Kulaklığı tak ve sonuna kadar izle!\n\n#shorts #asmr #satisfying #polyrhythm"},
    {"folder": "video6_growing_ball", "seed": 33, "title": "Her Sekmede Büyüyen Top! #shorts", "desc": "Kaç sekmede patlayacak?\n\n#shorts #satisfying #physics #simulation"},
    {"folder": "video7_color_test", "seed": 99, "title": "Seviye 4'ü Geçen Sadece %1! #shorts", "desc": "Farklı rengi 3 saniyede bulabilir misin?\n\n#shorts #eyetest #quiz #challenge"},
    {"folder": "video8_falling_sand", "seed": 55, "title": "Renkli Kum Fiziği (ASMR) #shorts", "desc": "Rahatlatıcı fizik simülasyonu!\n\n#shorts #asmr #satisfying #sand"},
    {"folder": "video9_vector_story", "seed": 77, "title": "Mühendis 50.000$ İstifa Etti! #shorts", "desc": "Şirketi kurtarmak yerine 50.000 dolar eğitime harcadı! Sonuna kadar izle!\n\n#shorts #hikaye #animasyon #vektor #kurgu"},
    # --- Batch 2 (Yeni Oyun + Yeni Seed'ler) ---
    {"folder": "video10_agar_battle", "seed": 2026, "title": "Rengini Seç! Hangisi Herkesi Yutacak? #shorts", "desc": "Kırmızı vs Mavi vs Sarı vs Yeşil! Sona kalan arenayı kazanıyor! Tarafını yoruma yaz!\n\n#shorts #battle #simulation #satisfying"},
    {"folder": "video1_multiplying_balls", "seed": 777, "title": "Kaos Modu: 1 Top 10.000'e Çıkıyor! #shorts", "desc": "Bu sefer çok daha hızlı patlıyor! Sonuna kadar izle!\n\n#shorts #satisfying #simulation #physics"},
    {"folder": "video2_golden_ball", "seed": 314, "title": "Altın Top Testi #2 (Sadece %1 Buluyor!) #shorts", "desc": "Gözünü kırpma! Altın top hangi bardakta?\n\n#shorts #challenge #quiz #game"},
    {"folder": "video3_escape_rings", "seed": 404, "title": "İmkansız Halka Kaçışı (Seed #404) #shorts", "desc": "Top son halkayı kırabilecek mi? Yorumlara yaz!\n\n#shorts #satisfying #asmr #physics"},
    {"folder": "video4_territory_war", "seed": 999, "title": "Büyük Renk Savaşı #2 — Kimin Takımı Kazanır? #shorts", "desc": "Kırmızı vs Mavi vs Sarı vs Yeşil! Tarafını seç!\n\n#shorts #simulation #battle #satisfying"},
    {"folder": "video5_polyrhythm", "seed": 88, "title": "Hipnotik Sarkaç Dalgası (Kulaklıkla İzle) #shorts", "desc": "16 sarkaç kusursuz uyuma nasıl giriyor?\n\n#shorts #asmr #polyrhythm #satisfying"},
    {"folder": "video6_growing_ball", "seed": 512, "title": "Top Her Çarpmada Büyürse Ne Olur? #shorts", "desc": "Çember ne kadar dayanabilecek?\n\n#shorts #physics #simulation #satisfying"},
    # --- Batch 3 (Yeni Animasyonlar) ---
    {"folder": "video11_bilmece_topu", "seed": 42, "title": "Bilmece Topu: 6 Top, 6 Cevap! #shorts", "desc": "Her top bir ipucu veriyor. Hangi rengi seçeceksin? Cevabını yoruma yaz!\n\n#shorts #bulmaca #quiz #challenge"},
    {"folder": "video11_bilmece_topu", "seed": 777, "title": "Bilmece Topu: Bu Sefer 6 Farklı İpucu! #shorts", "desc": "Sıralama değişti. Bu kez daha zor! Kaç tanesini bilirsin?\n\n#shorts #bulmaca #quiz #challenge"},
    {"folder": "video12_ters_dondurucu", "seed": 108, "title": "Ters Döndürücü: En Son Kim Düşer? #shorts", "desc": "Halkalar ters yönde dönüyor. Top ilk nerede yere düşer? Yorumlara yaz!\n\n#shorts #bulmaca #simulation #challenge"},
    {"folder": "video12_ters_dondurucu", "seed": 404, "title": "Ters Döndürücü #2: Halkalar Karıştı! #shorts", "desc": "Bu sefer halkalar farklı hızda dönüyor. Sonucu tahmin edebilir misin?\n\n#shorts #bulmaca #simulation #challenge"},
    {"folder": "video13_mikro_dunya", "seed": 21, "title": "Mikro Dünya: Hangi Hücre Bölünecek? #shorts", "desc": "90 hücre bir alanda dolaşıyor. Bölünen hangisi? Cevabını yoruma yaz!\n\n#shorts #bilim #simulasyon #eğitim"},
    {"folder": "video13_mikro_dunya", "seed": 999, "title": "Mikro Dünya #2: Bu Sefer 90 Hücre Daha! #shorts", "desc": "Mikroskobun altında yeni bir kare. Kaç hücre bölünecek?\n\n#shorts #bilim #simulasyon #eğitim"},
    {"folder": "video14_ipucu_makinesi", "seed": 55, "title": "İpucu Makinesi: 3 İpucu, 1 Cevap! #shorts", "desc": "Makine üç ipucu veriyor. Sen de bilirsen yoruma yaz!\n\n#shorts #bulmaca #quiz #challenge"},
    {"folder": "video14_ipucu_makinesi", "seed": 314, "title": "İpucu Makinesi #2: Bu Sefer Başka Nesne! #shorts", "desc": "Yeni nesne, yeni ipuçları. Dial her turda biraz daha dönüyor.\n\n#shorts #bulmaca #quiz #challenge"},
]

DEFAULT_HISTORY_PATH = Path("shorts_engine/canvas_upload_history.json")


def load_history(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def save_history(path: Path, history: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def pick_next(history: list[dict[str, Any]]) -> dict[str, Any] | None:
    done = {
        (entry["folder"], entry.get("seed"))
        for entry in history
        if isinstance(entry, dict) and "folder" in entry
    }
    for item in CANVAS_QUEUE:
        if (item["folder"], item["seed"]) not in done:
            return item
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render & upload the next canvas_shorts animation.")
    parser.add_argument("--privacy", choices=["public", "private", "unlisted"], default="public")
    parser.add_argument("--token-path", type=Path, default=Path("shorts_engine/token_canvas.json"))
    parser.add_argument("--history", type=Path, default=DEFAULT_HISTORY_PATH)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    history = load_history(args.history)
    item = pick_next(history)
    if item is None:
        logger.warning("No unuploaded canvas_shorts animations left.")
        return 0

    folder = item["folder"]
    seed = item["seed"]
    logger.info("Next canvas animation: %s (seed=%d)", folder, seed)
    if args.dry_run:
        return 0

    cmd = ["node", "canvas_shorts/render.js", folder, "--seed", str(seed)]
    subprocess.run(cmd, check=True)
    video_path = Path("canvas_shorts") / folder / f"{folder}.mp4"

    cfg = load_settings()
    cfg = replace(
        cfg,
        token_path=args.token_path,
        youtube_privacy_status=args.privacy,
        youtube_contains_synthetic_media=False,
    )
    tags = ["shorts", "satisfying", "simulation", "physics", "asmr", "minigame"]
    video_id = upload_video(
        video_path=video_path,
        title=item["title"],
        description=item["desc"],
        tags=tags,
        settings=cfg,
    )
    send_telegram_upload_alert(channel="ANIMASYON", title=item["title"], video_id=video_id)

    history.append(
        {
            "folder": folder,
            "seed": seed,
            "video_id": video_id,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_history(args.history, history)
    logger.info("Uploaded %s -> https://www.youtube.com/shorts/%s", folder, video_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
