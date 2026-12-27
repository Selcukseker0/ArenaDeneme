"""Automated queue uploader for English-voiced Veri Shorts to the EN YouTube channel."""
from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import replace
from pathlib import Path

from shorts_engine.config import load_settings
from shorts_engine.services.notifier import send_telegram_upload_alert
from shorts_engine.services.youtube_client import upload_video

ROOT = Path(__file__).resolve().parent.parent
HISTORY_PATH = ROOT / "shorts_engine" / "data_upload_history.json"
TOKEN_EN = ROOT / "shorts_engine" / "token_uk.json"

QUEUE = [
    {"folder": "data_shorts", "title": "How Heavy Is $1 Trillion in $1 Bills? #shorts", "description": "1 gram per bill adds up fast — 99 Eiffel Towers heavy and 109,000 km tall! #data #facts #science #shorts"},
    {"folder": "data_shorts_seconds", "title": "How Long Is 1 Trillion Seconds? #shorts", "description": "1 million seconds is 11 days. 1 trillion seconds is 31,709 years! #data #time #facts #shorts"},
    {"folder": "data_shorts_gold", "title": "How Big Is ALL the Gold Ever Mined? #shorts", "description": "All 212,000 tons of gold ever mined fit in a single 22-meter cube — less than 4 Olympic pools! #gold #facts #shorts"},
    {"folder": "data_shorts_steps", "title": "How Far Is 1 Billion Steps? #shorts", "description": "1 billion steps equals 750,000 km — around Earth 18 times, or to the Moon and back! #facts #data #shorts"},
    {"folder": "data_shorts_heartbeat", "title": "How Many Heartbeats in a Lifetime? #shorts", "description": "Around 2.9 billion beats in 80 years — without a single day off! #science #body #facts #shorts"},
    {"folder": "data_shorts_water", "title": "How Much of Earth's Water Is Drinkable? #shorts", "description": "Earth is 71% water, yet less than 1% is accessible liquid fresh water. #earth #facts #shorts"},
    {"folder": "data_shorts_fold", "title": "Fold Paper 42 Times — Where Does It Reach? #shorts", "description": "Exponential math is wild: 42 folds reach past the Moon! #math #science #facts #shorts"},
    {"folder": "data_shorts_sun", "title": "How Many Earths Fit Inside the Sun? #shorts", "description": "About 1.3 million Earths fit inside the Sun! #space #science #facts #shorts"},
    {"folder": "data_shorts_lightning", "title": "How Hot Is a Single Bolt of Lightning? #shorts", "description": "30,000°C — 5× hotter than the surface of the Sun! #weather #science #facts #shorts"},
    {"folder": "data_shorts_ants", "title": "How Many Ants Live on Earth? #shorts", "description": "20 quadrillion ants — 2.5 million for every human! #nature #facts #shorts"},
]


def load_history() -> list[str]:
    if HISTORY_PATH.exists():
        return json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
    return []


def save_history(items: list[str]) -> None:
    HISTORY_PATH.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--privacy", default="public", choices=["public", "unlisted", "private"])
    args = parser.parse_args()

    history = load_history()
    nxt = next((item for item in QUEUE if item["folder"] not in history), None)
    if not nxt:
        print("All Veri Shorts have been uploaded.")
        return 0

    folder = nxt["folder"]
    print(f"Rendering {folder} ...")
    subprocess.run(["node", "canvas_shorts/render.js", folder], cwd=ROOT, check=True)
    print(f"Adding neural voiceover to {folder} ...")
    try:
        subprocess.run(["python", "canvas_shorts/add_voiceover_batch.py"], cwd=ROOT, check=True)
    except Exception as exc:
        print(f"Voiceover skipped ({exc}), using SFX audio.")

    voiced = ROOT / "canvas_shorts" / folder / f"{folder}_voiced.mp4"
    raw = ROOT / "canvas_shorts" / folder / f"{folder}.mp4"
    video_path = voiced if voiced.exists() else raw

    cfg = load_settings()
    cfg = replace(
        cfg,
        token_path=TOKEN_EN,
        youtube_privacy_status=args.privacy,
        youtube_default_language="en",
        youtube_contains_synthetic_media=False,
    )
    video_id = upload_video(
        video_path=video_path,
        title=nxt["title"],
        description=nxt["description"],
        tags=["shorts", "data", "facts", "science", "comparison"],
        settings=cfg,
    )
    # Persist history BEFORE sending Telegram alert so a notification error never causes duplicate uploads.
    history.append(folder)
    save_history(history)
    try:
        send_telegram_upload_alert(channel="EN VERI SHORTS", title=nxt["title"], video_id=video_id)
    except Exception as exc:
        print(f"Telegram alert skipped: {exc}")
    print(f"Uploaded {folder} -> https://youtube.com/shorts/{video_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
