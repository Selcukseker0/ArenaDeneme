"""Batch generator for Orbit Quiz Shorts JSON packs using Gemini (free tier).

Usage:
    python -m shorts_engine.generate_packs --channel tr --count 10
    python -m shorts_engine.generate_packs --channel en --count 10
"""
from __future__ import annotations

import argparse
import json
import logging
import re
from pathlib import Path

from google import genai
from google.genai import types

from shorts_engine.config import load_settings

logger = logging.getLogger(__name__)

TOPICS_TR = [
    "Az bilinen ama popüler futbolcular (oynadığı kulüpler ve yıllar)",
    "Efsane NBA basketbolcuları (oynadığı takımlar ve yıllar)",
    "Ünlü Formula 1 pilotları (yarıştığı takımlar ve yıllar)",
    "Popüler film ve dizi evrenleri / karakterleri (ipuçları ve yıllar)",
    "Dünya devleri teknoloji ve oyun markaları (önemli ürünler ve yıllar)",
]

TOPICS_EN = [
    "Underrated yet famous footballers (clubs and years)",
    "Legendary NBA players (teams and years)",
    "Famous Formula 1 drivers (teams and years)",
    "Iconic movie & TV series characters (clues and years)",
    "Global tech & gaming brands (iconic products and years)",
]


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:32] or "pack"


def _build_prompt(channel: str, topic: str, series_num: int) -> str:
    lang = "Turkish" if channel == "tr" else "English"
    series_prefix = "TR" if channel == "tr" else "QUIZ"
    return (
        f"Generate ONE valid JSON object for a 3-question Orbit Quiz Short in {lang}.\n"
        f"Topic: {topic}.\n"
        f"Set \"series\" to \"{series_prefix} #{series_num}\".\n"
        "Include keys: series, fps (30), intro_s (0.7), step_s (0.9), hold_s (0.25), "
        "countdown_s (2.5), reveal_s (2.6), cta (short engaging string), quizzes (array of exactly 3 objects).\n"
        "Each quiz object MUST have: title, question, answer, answer_subtitle, fact (1 short punchy line), "
        "difficulty (e.g. '6/10'), nodes (array of 4 to 6 objects with label [<=9 chars], sublabel [years or short clue], "
        "color [hex], color2 [hex], stripe ['solid'|'vertical'|'horizontal'|'diagonal']).\n"
        "Return ONLY raw JSON. No markdown fences."
    )


def generate_pack(client: genai.Client, model: str, channel: str, topic: str, series_num: int) -> dict:
    resp = client.models.generate_content(
        model=model,
        contents=_build_prompt(channel, topic, series_num),
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.8),
    )
    raw = (resp.text or "").strip()
    data = json.loads(raw)
    if not isinstance(data, dict) or len(data.get("quizzes", [])) != 3:
        raise ValueError("Model did not return a valid 3-question pack.")
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Orbit Quiz packs using Gemini.")
    parser.add_argument("--channel", choices=["tr", "en"], default="tr")
    parser.add_argument("--count", type=int, default=5, help="Number of 3-question packs to generate.")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    cfg = load_settings()
    if not cfg.gemini_api_key:
        raise RuntimeError("Missing GEMINI_API_KEY in shorts_engine/.env")

    client = genai.Client(api_key=cfg.gemini_api_key)
    out_dir = Path("shorts_engine/examples/packs/en") if args.channel == "en" else Path("shorts_engine/examples/packs")
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = len(list(out_dir.glob("*.json")))
    topics = TOPICS_EN if args.channel == "en" else TOPICS_TR

    for i in range(args.count):
        num = existing + i + 1
        topic = topics[i % len(topics)]
        data = generate_pack(client, cfg.gemini_model, args.channel, topic, num)
        out_path = out_dir / f"gen_{args.channel}_{num:02d}_{_slugify(data['quizzes'][0]['answer'])}.json"
        out_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        logger.info("Created %s (%s)", out_path.as_posix(), ", ".join(q["answer"] for q in data["quizzes"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
