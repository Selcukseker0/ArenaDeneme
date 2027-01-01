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

from shorts_engine.services.history_records import merge_with_remote
from shorts_engine.config import load_settings
from shorts_engine.services.notifier import send_telegram_upload_alert
from shorts_engine.services.youtube_client import upload_video

logger = logging.getLogger(__name__)

CANVAS_QUEUE: list[dict[str, Any]] = [
    {"kind": "simulation", "folder": "video1_multiplying_balls", "seed": 42, "title": "1 Top 10.000 Topa Dönüşüyor! #shorts", "desc": "Toplar kapıdan geçtikçe çoğalıyor! Sonuna kadar izle!\n\n#shorts #satisfying #simulation #physics"},
    {"kind": "puzzle", "folder": "video2_golden_ball", "seed": 108, "title": "Altın Topu Takip Et! (99% Kaybediyor) #shorts", "desc": "25 bardak arasından altın topu bulabilir misin? Cevabını yoruma yaz!\n\n#shorts #challenge #quiz #game"},
    {"kind": "simulation", "folder": "video3_escape_rings", "seed": 7, "title": "8 Halkanın Hepsi Kırılır mı? #shorts", "desc": "Top her boşluktan kaçtığında halka parçalanıyor!\n\n#shorts #satisfying #simulation #asmr"},
    {"kind": "battle", "folder": "video4_territory_war", "seed": 21, "title": "Rengini Seç: Kırmızı vs Mavi vs Sarı vs Yeşil! #shorts", "desc": "Hangi renk kazanacak? Yorumlara tahminini yaz!\n\n#shorts #simulation #satisfying #battle"},
    {"kind": "simulation", "folder": "video5_polyrhythm", "seed": 12, "title": "16 Sarkaç Kusursuz Dalga Oluşturuyor! #shorts", "desc": "Kulaklığı tak ve sonuna kadar izle!\n\n#shorts #asmr #satisfying #polyrhythm"},
    {"kind": "simulation", "folder": "video6_growing_ball", "seed": 33, "title": "Her Sekmede Büyüyen Top! #shorts", "desc": "Kaç sekmede patlayacak?\n\n#shorts #satisfying #physics #simulation"},
    {"kind": "puzzle", "folder": "video7_color_test", "seed": 99, "title": "Seviye 4'ü Geçen Sadece %1! #shorts", "desc": "Farklı rengi 3 saniyede bulabilir misin?\n\n#shorts #eyetest #quiz #challenge"},
    {"kind": "simulation", "folder": "video8_falling_sand", "seed": 55, "title": "Renkli Kum Fiziği (ASMR) #shorts", "desc": "Rahatlatıcı fizik simülasyonu!\n\n#shorts #asmr #satisfying #sand"},
    # --- Batch 2 (Yeni Oyun + Yeni Seed'ler) ---
    {"kind": "battle", "folder": "video10_agar_battle", "seed": 2026, "title": "Rengini Seç! Hangisi Herkesi Yutacak? #shorts", "desc": "Kırmızı vs Mavi vs Sarı vs Yeşil! Sona kalan arenayı kazanıyor! Tarafını yoruma yaz!\n\n#shorts #battle #simulation #satisfying"},
    {"kind": "simulation", "folder": "video1_multiplying_balls", "seed": 777, "title": "Kaos Modu: 1 Top 10.000'e Çıkıyor! #shorts", "desc": "Bu sefer çok daha hızlı patlıyor! Sonuna kadar izle!\n\n#shorts #satisfying #simulation #physics"},
    {"kind": "puzzle", "folder": "video2_golden_ball", "seed": 314, "title": "Altın Top Testi #2 (Sadece %1 Buluyor!) #shorts", "desc": "Gözünü kırpma! Altın top hangi bardakta?\n\n#shorts #challenge #quiz #game"},
    {"kind": "simulation", "folder": "video3_escape_rings", "seed": 404, "title": "İmkansız Halka Kaçışı (Seed #404) #shorts", "desc": "Top son halkayı kırabilecek mi? Yorumlara yaz!\n\n#shorts #satisfying #asmr #physics"},
    {"kind": "battle", "folder": "video4_territory_war", "seed": 999, "title": "Büyük Renk Savaşı #2 — Kimin Takımı Kazanır? #shorts", "desc": "Kırmızı vs Mavi vs Sarı vs Yeşil! Tarafını seç!\n\n#shorts #simulation #battle #satisfying"},
    {"kind": "simulation", "folder": "video5_polyrhythm", "seed": 88, "title": "Hipnotik Sarkaç Dalgası (Kulaklıkla İzle) #shorts", "desc": "16 sarkaç kusursuz uyuma nasıl giriyor?\n\n#shorts #asmr #polyrhythm #satisfying"},
    {"kind": "simulation", "folder": "video6_growing_ball", "seed": 512, "title": "Top Her Çarpmada Büyürse Ne Olur? #shorts", "desc": "Çember ne kadar dayanabilecek?\n\n#shorts #physics #simulation #satisfying"},
    # --- Batch 3 (Yeni Animasyonlar) ---
    {"kind": "puzzle", "folder": "video11_bilmece_topu", "seed": 42, "title": "Bilmece Topu: 6 Top, 6 Cevap! #shorts", "desc": "Her top bir ipucu veriyor. Hangi rengi seçeceksin? Cevabını yoruma yaz!\n\n#shorts #bulmaca #quiz #challenge"},
    {"kind": "puzzle", "folder": "video11_bilmece_topu", "seed": 777, "title": "Bilmece Topu: Bu Sefer 6 Farklı İpucu! #shorts", "desc": "Sıralama değişti. Bu kez daha zor! Kaç tanesini bilirsin?\n\n#shorts #bulmaca #quiz #challenge"},
    {"kind": "puzzle", "folder": "video12_ters_dondurucu", "seed": 108, "title": "Ters Döndürücü: En Son Kim Düşer? #shorts", "desc": "Halkalar ters yönde dönüyor. Top ilk nerede yere düşer? Yorumlara yaz!\n\n#shorts #bulmaca #simulation #challenge"},
    {"kind": "puzzle", "folder": "video12_ters_dondurucu", "seed": 404, "title": "Ters Döndürücü #2: Halkalar Karıştı! #shorts", "desc": "Bu sefer halkalar farklı hızda dönüyor. Sonucu tahmin edebilir misin?\n\n#shorts #bulmaca #simulation #challenge"},
    {"kind": "simulation", "folder": "video13_mikro_dunya", "seed": 21, "title": "Mikro Dünya: Hangi Hücre Bölünecek? #shorts", "desc": "90 hücre bir alanda dolaşıyor. Bölünen hangisi? Cevabını yoruma yaz!\n\n#shorts #bilim #simulasyon #eğitim"},
    {"kind": "simulation", "folder": "video13_mikro_dunya", "seed": 999, "title": "Mikro Dünya #2: Bu Sefer 90 Hücre Daha! #shorts", "desc": "Mikroskobun altında yeni bir kare. Kaç hücre bölünecek?\n\n#shorts #bilim #simulasyon #eğitim"},
    {"kind": "puzzle", "folder": "video14_ipucu_makinesi", "seed": 55, "title": "İpucu Makinesi: 3 İpucu, 1 Cevap! #shorts", "desc": "Makine üç ipucu veriyor. Sen de bilirsen yoruma yaz!\n\n#shorts #bulmaca #quiz #challenge"},
    {"kind": "puzzle", "folder": "video14_ipucu_makinesi", "seed": 314, "title": "İpucu Makinesi #2: Bu Sefer Başka Nesne! #shorts", "desc": "Yeni nesne, yeni ipuçları. Dial her turda biraz daha dönüyor.\n\n#shorts #bulmaca #quiz #challenge"},
]

# --- Satranc kanali (educatorChess) -------------------------------------
# Satranc, animasyon kanalindan ayri bir kanaldadir: izleyici kitle
# farkli (satranc oynayanlar) ve performans incelemesi konu
# profilinin karismasini olcumustu. Bu yuzden kuyruk ayri tutulur.
# Pozisyonlar python-chess ile dogrulanir: dogru cevap gercekten mat,
# yanlis secenekler mat degil. Bkz. canvas_shorts/make_chess_short.py.
# Acilis fikirleri: kisa, etkin egitim dili. Her video uc fikir
# gosterir; sayfa seed ile hangi ucunu gosterecegini secer, bu yuzden
# ayni klasor farkli seed'lerle farkli video verir.
CHESS_QUEUE: list[dict[str, Any]] = [
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 42, "title": "AÇILIŞ FİKİRİ! Kale + Rok + Merkez #shorts", "desc": "Kralını güvenceye al, sonra saldır. İki rook birbirini görürse orta hattın boşluğu kapanır. Merkeze piyon sür, boşluğu bırakma.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 777, "title": "AÇILIŞ FİKİRİ! At + Vezir + Merkez #shorts", "desc": "Atın hapsi yok. Erken çık, merkeze yönel. Vezirin çıkışı pahalıdır. Erken hareket ettirme. Merkeze piyon sür, boşluğu bırakma.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 314, "title": "AÇILIŞ FİKİRİ! Kale + At + Merkez #shorts", "desc": "Kralını güvenceye al, sonra saldır. Atın hapsi yok. Erken çık, merkeze yönel. Merkeze piyon sür, boşluğu bırakma.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 55, "title": "AÇILIŞ FİKİRİ! At + Vezir + Fil #shorts", "desc": "Atın hapsi yok. Erken çık, merkeze yönel. Vezirin çıkışı pahalıdır. Erken hareket ettirme. Fil köşeye koşunca çapraz iki yandan açılır.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 108, "title": "AÇILIŞ FİKİRİ! Merkez + Fil + Vezir #shorts", "desc": "Merkeze piyon sür, boşluğu bırakma. Fil köşeye koşunca çapraz iki yandan açılır. Vezirin çıkışı pahalıdır. Erken hareket ettirme.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 2026, "title": "AÇILIŞ FİKİRİ! Merkez + Kale + At #shorts", "desc": "Merkeze piyon sür, boşluğu bırakma. Kralını güvenceye al, sonra saldır. Atın hapsi yok. Erken çık, merkeze yönel.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 7, "title": "AÇILIŞ FİKİRİ! Fil + Vezir + At #shorts", "desc": "Fil köşeye koşunca çapraz iki yandan açılır. Vezirin çıkışı pahalıdır. Erken hareket ettirme. Atın hapsi yok. Erken çık, merkeze yönel.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 999, "title": "AÇILIŞ FİKİRİ! Rok + Vezir + At #shorts", "desc": "İki rook birbirini görürse orta hattın boşluğu kapanır. Vezirin çıkışı pahalıdır. Erken hareket ettirme. Atın hapsi yok. Erken çık, merkeze yönel.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 31, "title": "AÇILIŞ FİKİRİ! At + Kale + Vezir #shorts", "desc": "Atın hapsi yok. Erken çık, merkeze yönel. Kralını güvenceye al, sonra saldır. Vezirin çıkışı pahalıdır. Erken hareket ettirme.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 2718, "title": "AÇILIŞ FİKİRİ! Kale + Fil + Merkez #shorts", "desc": "Kralını güvenceye al, sonra saldır. Fil köşeye koşunca çapraz iki yandan açılır. Merkeze piyon sür, boşluğu bırakma.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 12, "title": "AÇILIŞ FİKİRİ! Merkez + Kale + Vezir #shorts", "desc": "Merkeze piyon sür, boşluğu bırakma. Kralını güvenceye al, sonra saldır. Vezirin çıkışı pahalıdır. Erken hareket ettirme.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 88, "title": "AÇILIŞ FİKİRİ! Merkez + Kale + Rok #shorts", "desc": "Merkeze piyon sür, boşluğu bırakma. Kralını güvenceye al, sonra saldır. İki rook birbirini görürse orta hattın boşluğu kapanır.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 512, "title": "AÇILIŞ FİKİRİ! Merkez + Vezir + Kale #shorts", "desc": "Merkeze piyon sür, boşluğu bırakma. Vezirin çıkışı pahalıdır. Erken hareket ettirme. Kralını güvenceye al, sonra saldır.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 1024, "title": "AÇILIŞ FİKİRİ! Merkez + Rok + Kale #shorts", "desc": "Merkeze piyon sür, boşluğu bırakma. İki rook birbirini görürse orta hattın boşluğu kapanır. Kralını güvenceye al, sonra saldır.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 29, "title": "AÇILIŞ FİKİRİ! At + Fil + Vezir #shorts", "desc": "Atın hapsi yok. Erken çık, merkeze yönel. Fil köşeye koşunca çapraz iki yandan açılır. Vezirin çıkışı pahalıdır. Erken hareket ettirme.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 61, "title": "AÇILIŞ FİKİRİ! At + Rok + Vezir #shorts", "desc": "Atın hapsi yok. Erken çık, merkeze yönel. İki rook birbirini görürse orta hattın boşluğu kapanır. Vezirin çıkışı pahalıdır. Erken hareket ettirme.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 500, "title": "AÇILIŞ FİKİRİ! Merkez + Vezir + Fil #shorts", "desc": "Merkeze piyon sür, boşluğu bırakma. Vezirin çıkışı pahalıdır. Erken hareket ettirme. Fil köşeye koşunca çapraz iki yandan açılır.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 73, "title": "AÇILIŞ FİKİRİ! Vezir + Rok + Fil #shorts", "desc": "Vezirin çıkışı pahalıdır. Erken hareket ettirme. İki rook birbirini görürse orta hattın boşluğu kapanır. Fil köşeye koşunca çapraz iki yandan açılır.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 11, "title": "AÇILIŞ FİKİRİ! Fil + Vezir + Rok #shorts", "desc": "Fil köşeye koşunca çapraz iki yandan açılır. Vezirin çıkışı pahalıdır. Erken hareket ettirme. İki rook birbirini görürse orta hattın boşluğu kapanır.\n\n#shorts #satranç #açılış #chess #eğitim"},
    {"kind": "lesson", "folder": "video18_acilis_fikirleri", "seed": 17, "title": "AÇILIŞ FİKİRİ! Fil + Merkez + Vezir #shorts", "desc": "Fil köşeye koşunca çapraz iki yandan açılır. Merkeze piyon sür, boşluğu bırakma. Vezirin çıkışı pahalıdır. Erken hareket ettirme.\n\n#shorts #satranç #açılış #chess #eğitim"},
]

# Canvas kanalinin yayinlayabilecegi turler.
ALLOWED_KINDS = {"simulation", "puzzle", "battle"}

# Ders videosunun gercekten ders videosu oldugunu gosteren isaret.
# Kuyruga yanlis bir dosya yazilirsa tip belirtisi onu yakalar.
LESSON_MARKER = "AÇILIŞ FİKİRİ"

DEFAULT_HISTORY_PATH = Path("shorts_engine/canvas_upload_history.json")
CANVAS_ROOT = Path("canvas_shorts")

# Her kanalin kuyrugu, gecmisi, token'i, etiketleri ve bildirimi ayri.
# Kanal, etiketi degil kuyrugu degistirir: iki kanal birbirine karisirsa
# video yanlis yere gider ve duzeltmesi zordur.
QUEUE_DEFAULTS: dict[str, dict[str, Any]] = {
    "canvas": {
        "queue": CANVAS_QUEUE,
        "history": DEFAULT_HISTORY_PATH,
        "token": Path("shorts_engine/token_canvas.json"),
        "tags": ["shorts", "satisfying", "simulation", "physics", "asmr", "minigame"],
        "label": "ANIMASYON",
        "kinds": frozenset(ALLOWED_KINDS),
    },
    "chess": {
        "queue": CHESS_QUEUE,
        "history": Path("shorts_engine/chess_upload_history.json"),
        "token": Path("shorts_engine/token_chess.json"),
        "tags": ["shorts", "satranç", "chess", "açılış", "eğitim", "ders"],
        "label": "SATRANÇ",
        # Satranc kanali egitim icerigi yayinlar. "puzzle" turu burada
        # yasak: format reddedildi, ayni icerigin tekrar yayinlanmasi
        # kuyruga donmesiyle engellenir.
        "kinds": frozenset({"lesson"}),
    },
}

# The Canvas channel is the animation channel: physics toys, puzzles and
# satisfying loops. A narrated piece is a different kind of video, and it
# belongs on a channel that tells stories. The kind is written down in
# every queue entry so the mistake is caught here instead of by a viewer
# who expected a physics toy and found a story instead.

# The declared kind is written by hand, so it can lie. These tokens only
# appear in narrated pieces: a scene list that plays in order, a drawn
# character, a caption. An animation on this channel has none of them.
# Checking the drawing itself means a story cannot reach the channel
# even if somebody labels it "simulation" by mistake.
NARRATIVE_TOKENS = (
    "SCENES",
    "drawCharacter",
    "drawPerson",
    "caption",
    "subtitle",
    "narrator",
    "dialogue",
)


def load_history(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else []


def save_history(path: Path, history: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(history, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def is_canvas_kind(item: dict[str, Any]) -> bool:
    """Is this entry an animation the Canvas channel may publish?"""
    return item.get("kind") in ALLOWED_KINDS


def narrative_tokens_found(folder: str) -> list[str]:
    """Which narrative tokens the drawing of this folder contains.

    A folder that does not exist has no tokens: an empty drawing is not
    a story, and a missing file is a different problem to report.
    """
    path = CANVAS_ROOT / str(folder) / "index.html"
    if not path.exists():
        return []
    source = path.read_text(encoding="utf-8", errors="ignore")
    return [token for token in NARRATIVE_TOKENS if token in source]


def lesson_marker_found(folder: str) -> bool:
    """Does this folder really draw an opening lesson?

    The kind is written by hand, so it can lie. A lesson that is not an
    opening lesson must not reach the chess channel.
    """
    path = CANVAS_ROOT / str(folder) / "index.html"
    if not path.exists():
        return False
    return LESSON_MARKER in path.read_text(encoding="utf-8", errors="ignore")


def is_animation(
    item: dict[str, Any],
    allowed_kinds: set[str] | frozenset[str] | None = None,
) -> bool:
    """May this entry be published on the channel it is queued for?

    Two gates, and both have to open. The declared kind says what the
    entry is meant to be; the drawing says what it actually is. A story
    that is mislabelled as an animation is caught by the second gate.
    """
    kinds = ALLOWED_KINDS if allowed_kinds is None else allowed_kinds
    if item.get("kind") not in kinds:
        return False
    if item.get("kind") == "lesson" and not lesson_marker_found(item.get("folder", "")):
        return False
    return not narrative_tokens_found(item.get("folder", ""))


def pick_next(
    history: list[dict[str, Any]],
    queue: list[dict[str, Any]] | None = None,
    allowed_kinds: set[str] | frozenset[str] | None = None,
) -> dict[str, Any] | None:
    done = {
        (entry["folder"], entry.get("seed"))
        for entry in history
        if isinstance(entry, dict) and "folder" in entry
    }
    for item in queue if queue is not None else CANVAS_QUEUE:
        if (item["folder"], item["seed"]) in done:
            continue
        if not is_animation(item, allowed_kinds):
            # Skipped, not failed: the run carries on with the next
            # entry and the channel keeps its rhythm.
            kind = item.get("kind")
            tokens = narrative_tokens_found(item.get("folder", ""))
            if kind in (allowed_kinds or ALLOWED_KINDS) and tokens:
                logger.error(
                    "%s (seed=%s) is declared %r but its drawing is a narrated "
                    "piece (%s). It is skipped.",
                    item.get("folder"),
                    item.get("seed"),
                    kind,
                    ", ".join(tokens),
                )
            else:
                logger.error(
                    "%s (seed=%s) is marked %r, which is not a Canvas animation. It is skipped.",
                    item.get("folder"),
                    item.get("seed"),
                    kind,
                )
            continue
        return item
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render & upload the next canvas_shorts animation.")
    parser.add_argument(
        "--queue",
        choices=sorted(QUEUE_DEFAULTS),
        default="canvas",
        help="Hangi kanala yuklenecek. Varsayilan: canvas.",
    )
    parser.add_argument("--privacy", choices=["public", "private", "unlisted"], default="public")
    parser.add_argument("--token-path", type=Path, default=None)
    parser.add_argument("--history", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    settings_for_queue = QUEUE_DEFAULTS[args.queue]
    queue = settings_for_queue["queue"]
    allowed_kinds = settings_for_queue.get("kinds", ALLOWED_KINDS)
    token_path = args.token_path or settings_for_queue["token"]
    history_path = args.history or settings_for_queue["history"]
    label = settings_for_queue["label"]

    history = load_history(history_path)
    # Another run of this channel may be working right now. What it has
    # already reserved is on the branch, so the item it picked is not
    # picked again. The records of the branch are only used to choose;
    # they are not written into the local file, because that file is the
    # one that gets pushed, and a reservation that belongs to another
    # run must not be dropped by it.
    known = merge_with_remote(history, history_path)
    item = pick_next(known, queue, allowed_kinds)
    if item is None:
        logger.warning("No unuploaded %s videos left.", args.queue)
        return 0

    folder = item["folder"]
    seed = item["seed"]
    logger.info("Next %s video: %s (seed=%d)", args.queue, folder, seed)
    if args.dry_run:
        return 0

    cmd = ["node", "canvas_shorts/render.js", folder, "--seed", str(seed)]
    subprocess.run(cmd, check=True)
    video_path = Path("canvas_shorts") / folder / f"{folder}.mp4"

    cfg = load_settings()
    cfg = replace(
        cfg,
        token_path=token_path,
        youtube_privacy_status=args.privacy,
        youtube_contains_synthetic_media=False,
    )
    tags = settings_for_queue["tags"]
    video_id = upload_video(
        video_path=video_path,
        title=item["title"],
        description=item["desc"],
        tags=tags,
        settings=cfg,
    )
    send_telegram_upload_alert(channel=label, title=item["title"], video_id=video_id)

    history.append(
        {
            "folder": folder,
            "seed": seed,
            "video_id": video_id,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    save_history(history_path, history)
    logger.info("Uploaded %s -> https://www.youtube.com/shorts/%s", folder, video_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
