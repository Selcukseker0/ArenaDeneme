"""Release the packs that are waiting for a decision to be made.

A pack can carry ``"hold": true`` in its JSON. The uploader skips such
a pack, so the channel keeps its rhythm while the decision is still
open.

This tool takes the decision and lifts the hold. It is run once, by
hand, when the thing that was being measured is over:

    # Which title format won the A/B test?
    python -m shorts_engine.release_packs --winner b

    # Or lift every hold without changing a word.
    python -m shorts_engine.release_packs --all

The winning title format is written into the hook of every pack that
asks for it, so the next video carries the format that was measured to
be the better one. The subject of the pack (the number, the name of
the theme) is filled in from the pack itself.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from shorts_engine.auto_upload import is_on_hold, list_packs

logger = logging.getLogger(__name__)

# The two title formats that were measured against each other on the
# Turkish channel. ``{subject}`` is the thing the three clues are
# about, which each pack carries in ``"winner_hook_subject"``.
TITLE_FORMATS: dict[str, dict[str, str]] = {
    "a": {
        "hook": "3 EFSANEVİ {subject} KAÇ/3 TANIYORSUN?",
        "voice_hook": "Üç efsanevi {subject_lower} kaçta tanıyorsun?",
    },
    "b": {
        "hook": "3 EFSANEVİ {subject} - 3/3 Yapabilir misin?",
        "voice_hook": "Üç efsanevi {subject_lower}. Üçte üç yapabilir misin?",
    },
}

# Turkish has a dotted and a dotless i. Python's str.lower() maps "I"
# to "i", which turns "9 NUMARAYI" into "9 numarayi" and the voice
# reads it wrong. These are the two letters that break.
_TR_LOWER = str.maketrans({"I": "ı", "İ": "i"})


def turkish_lower(text: str) -> str:
    """Lowercase ``text`` the way Turkish does."""
    # The translation has to happen first. str.lower() already turned
    # "I" into "i", and by then there is no "I" left to fix.
    return text.translate(_TR_LOWER).lower()


def held_packs(channel: str) -> list[Path]:
    """Every pack of the channel that is waiting."""
    return [pack for pack in list_packs(channel) if is_on_hold(pack)]


def release_pack(pack: Path, winner: str | None = None) -> bool:
    """Lift the hold of one pack.

    When a winner is given, the title format it stands for is written
    into the pack, so the released video carries the format that was
    measured. The hook is only replaced when the pack asks for it with
    ``"use_winner_hook": true``: a pack about something else keeps the
    hook that belongs to its own subject.
    """
    data = json.loads(pack.read_text(encoding="utf-8"))
    if not data.pop("hold", None):
        return False

    if winner and data.get("use_winner_hook"):
        subject = str(data.get("winner_hook_subject", "")).strip()
        if not subject:
            logger.error(
                "%s asks for the winning hook but carries no subject.",
                pack.name,
            )
            return False
        template = TITLE_FORMATS[winner]
        data["hook"] = template["hook"].format(subject=subject)
        voice = data.get("voice")
        if isinstance(voice, dict):
            voice["hook"] = template["voice_hook"].format(subject_lower=turkish_lower(subject))

    data.pop("use_winner_hook", None)
    data.pop("winner_hook_subject", None)
    pack.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", choices=["tr", "en"], default="tr")
    parser.add_argument(
        "--winner",
        choices=sorted(TITLE_FORMATS),
        default=None,
        help="The title format that won. The hook of the released packs is set to it.",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Lift every hold without choosing a winner.",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)-7s | %(message)s")

    if not args.all and not args.winner:
        parser.error("Choose --winner a|b, or --all to lift the holds as they are.")

    packs = held_packs(args.channel)
    if not packs:
        print(f"No pack is on hold for channel={args.channel}.")
        return 0

    released = 0
    for pack in packs:
        if release_pack(pack, winner=args.winner):
            released += 1
            logger.info("Released %s", pack.as_posix())

    print(f"Released {released} pack(s) for channel={args.channel}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
