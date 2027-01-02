"""Automated queue uploader for English-voiced Veri Shorts to the EN YouTube channel."""
from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import replace
from pathlib import Path

from shorts_engine.config import load_settings
from shorts_engine.qc import check_video
from shorts_engine.services.notifier import send_telegram_upload_alert
from shorts_engine.services.upload_guard import confirm as guard_confirm
from shorts_engine.services.history_records import merge_with_remote
from shorts_engine.services.upload_guard import is_done as guard_is_done
from shorts_engine.services.upload_guard import (
    load_records,
    save_records,
)
from shorts_engine.services.upload_guard import release as guard_release
from shorts_engine.services.upload_guard import reserve as guard_reserve
from shorts_engine.services.youtube_client import (
    build_youtube_service,
    upload_thumbnail,
    upload_video,
    wait_until_processed,
)
from shorts_engine.thumbnail import render_data_thumbnail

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
    {"folder": "data_shorts_lightyear", "title": "How Far Is a Light Year? #shorts", "description": "One light year is 9.46 trillion km — 8 minutes 20 seconds from the Sun, and 100,000 light years across the Milky Way!\n\nSource: International Astronomical Union definition (Julian year) and NASA.\n\n#space #science #facts #shorts"},
    {"folder": "data_shorts_emails", "title": "How Many Emails Are Sent Every Day? #shorts", "description": "376 billion emails a day — 4.4 million every second, and 45% of it is spam!\n\nSources: The Radicati Group, Email Statistics Report 2024-2028; Kaspersky, Spam and Phishing in 2025.\n\n#data #tech #facts #shorts"},
{"folder": "data_shorts_neurons", "title": "How Many Neurons Are in Your Brain? #shorts", "description": "86 billion neurons, not 100 billion — and they counted them by turning brains into soup!\n\nSource: Azevedo et al., Journal of Comparative Neurology, 2009.\n\n#data #science #facts #shorts"},
{"folder": "data_shorts_hairs", "title": "How Many Hairs Do You Lose Every Day? #shorts", "description": "50 to 100 hairs fall out every day — but blondes start with 150,000 and redheads with 90,000!\n\nSources: BioNumbers (Flindt, Springer 2006); Canadian Dermatology Association.\n\n#data #science #facts #shorts"},
{"folder": "data_shorts_words", "title": "How Many Words Do You Speak Every Day? #shorts", "description": "16,000 words a day — 460 million in a lifetime — and we talk 20% less than in 2005!\n\nSource: Mehl et al., Science, 2007; Pfeifer and Mehl.\n\n#data #science #facts #shorts"},
{"folder": "data_shorts_birds", "title": "How Many Bird Species Are There? #shorts", "description": "About 10,000 species and 50 billion birds — but only 4 species have a billion of them!\n\nSources: Callaghan et al., PNAS, 2021; Loss et al., The Condor, 2014.\n\n#data #nature #facts #shorts"},
{"folder": "data_shorts_bloodcells", "title": "How Many Blood Cells Do You Replace Every Second? #shorts", "description": "2 million new red blood cells every second and 84% of your body’s cells are blood!\n\nSources: MedlinePlus Genetics, National Library of Medicine.\n\n#data #science #body #shorts"},
{"folder": "data_shorts_trees", "title": "How Many Trees Have We Cut Down? #shorts", "description": "3 trillion left — but we have already lost 46% of them, 10 million hectares every year!\n\nSource: Crowther et al., Nature, 2015.\n\n#data #nature #facts #shorts"},
{"folder": "data_shorts_sand", "title": "How Long to Count Every Grain of Sand? #shorts", "description": "7.5 quintillion grains — one per second would take 237 billion years! The universe is only 13.8 billion years old.\n\nSource: Zalasiewicz et al., Geology, 2009.\n\n#data #science #facts #shorts"},
]


def load_history() -> list[dict[str, object]]:
    """Load the upload history (legacy list-of-strings is upgraded on read)."""
    return load_records(HISTORY_PATH)


def save_history(items: list[dict[str, object]]) -> None:
    save_records(HISTORY_PATH, items)


def _expected_duration(folder: str) -> float | None:
    """How long the drawing says the video should be."""
    data_path = ROOT / "canvas_shorts" / folder / "data.json"
    if not data_path.exists():
        return None
    try:
        data = json.loads(data_path.read_text(encoding="utf-8"))
        return float(data["duration"])
    except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--privacy", default="public", choices=["public", "unlisted", "private"])
    parser.add_argument(
        "--render-only",
        action="store_true",
        help="Render the next video and stop; do not upload it.",
    )
    args = parser.parse_args()

    history = load_history()
    # Another run of this channel may be working right now. What it has
    # already reserved is on the branch, so the item it picked is not
    # picked again. The records of the branch are only used to choose;
    # they are not written into the local file, because that file is the
    # one that gets pushed, and a reservation that belongs to another
    # run must not be dropped by it.
    known = merge_with_remote(history, HISTORY_PATH)
    nxt = next((item for item in QUEUE if not guard_is_done(known, item["folder"])), None)
    if not nxt:
        print("All Veri Shorts have been uploaded.")
        return 0

    folder = nxt["folder"]
    print(f"Rendering {folder} ...")
    subprocess.run(["node", "canvas_shorts/render.js", folder], cwd=ROOT, check=True)
    print(f"Adding neural voiceover to {folder} ...")
    try:
        # Only the video being published is given a voice. Every caption
        # is spoken while its own number is on the screen.
        subprocess.run(
            ["python", "canvas_shorts/add_voiceover_batch.py", folder],
            cwd=ROOT,
            check=True,
        )
    except Exception as exc:
        print(f"Voiceover skipped ({exc}), using SFX audio.")

    voiced = ROOT / "canvas_shorts" / folder / f"{folder}_voiced.mp4"
    raw = ROOT / "canvas_shorts" / folder / f"{folder}.mp4"
    video_path = voiced if voiced.exists() else raw

    if args.render_only:
        from shorts_engine.preview import preview_ready

        return preview_ready(video_path, folder)

    cfg = load_settings()
    cfg = replace(
        cfg,
        token_path=TOKEN_EN,
        youtube_privacy_status=args.privacy,
        youtube_default_language="en",
        youtube_contains_synthetic_media=False,
    )

    # The drawing says how long the video is meant to be. The finished
    # file is read once more and compared with it. Nothing goes up that
    # has not passed this gate: a silent video, a video that would be
    # played back too fast, or a picture in the wrong shape would be on
    # the channel for good.
    expected_duration = _expected_duration(folder)
    video_report = check_video(
        video_path,
        ffmpeg_binary=cfg.ffmpeg_binary,
        ffprobe_binary=cfg.ffprobe_binary,
        expected_duration_s=expected_duration,
    )
    print(video_report.summary())
    for problem in video_report.problems:
        print(f"  {problem}")
    if video_report.errors:
        print(f"{video_path.name} did not pass the quality gate and is not published.")
        return 1

    # Custom thumbnail: YouTube's auto-picked frame of a canvas render is
    # usually an empty or mid-animation frame.
    thumb_path = ROOT / "shorts_engine" / "output" / f"{folder}_thumb.jpg"
    render_data_thumbnail(
        output_path=thumb_path,
        title=nxt["title"].replace(" #shorts", ""),
        accent=(56, 189, 248),
        language="en",
    )

    # Reserve the folder BEFORE uploading so a crash between the upload and
    # the history commit cannot publish the same video twice.
    history = guard_reserve(history, folder, "en-data")
    save_history(history)

    try:
        service = build_youtube_service(cfg)
        video_id = upload_video(
            video_path=video_path,
            title=nxt["title"],
            description=nxt["description"],
            tags=["shorts", "data", "facts", "science", "comparison"],
            settings=cfg,
            youtube_service=service,
        )
        wait_until_processed(video_id, cfg, youtube_service=service)
        upload_thumbnail(video_id, thumb_path, youtube_service=service, settings=cfg)
    except Exception:
        # Nothing was published: release the reservation so a later run retries.
        history = guard_release(history, folder)
        save_history(history)
        raise

    history = guard_confirm(history, folder, "en-data", video_id, nxt["title"])
    save_history(history)
    try:
        send_telegram_upload_alert(channel="EN VERI SHORTS", title=nxt["title"], video_id=video_id)
    except Exception as exc:
        print(f"Telegram alert skipped: {exc}")
    print(f"Uploaded {folder} -> https://youtube.com/shorts/{video_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
