"""Check that a published video can be seen by anybody.

The upload answers with a video id, and that is all it answers with.
Whether the video is really on the channel, really public and really
carrying its title is only known by asking YouTube the way a viewer
would ask.

The API would answer, but only with a token that carries the manage
scope, and two of the channels are set up on purpose with the upload
scope alone: they only ever upload, and asking for more than a channel
needs turns a working token into a broken one. So this asks the public
side of YouTube instead, which needs no token and no scope:

    https://www.youtube.com/oembed?url=...&format=json

That endpoint answers for a video anybody may watch. It stays silent for
a private one, which is exactly the question being asked here.

Usage::

    python scripts/check_public_video.py VIDEO_ID [--title "..."]

The title is optional. When it is given, the title YouTube reports has
to be the one that was asked for; a video that was published under the
wrong name is a mistake worth knowing about.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

OEMBED = "https://www.youtube.com/oembed"
TIMEOUT_S = 30


def fetch_oembed(video_id: str) -> dict:
    """What YouTube shows the world about this video."""
    url = (
        f"{OEMBED}?url={urllib.parse.quote(f'https://www.youtube.com/watch?v={video_id}', safe='')}"
        f"&format=json"
    )
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        body = response.read().decode("utf-8", "replace")
    return json.loads(body)


def check(video_id: str, expected_title: str | None = None) -> list[str]:
    """The problems found with this video. An empty list means it is fine."""
    problems: list[str] = []
    try:
        data = fetch_oembed(video_id)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return [
                f"The video {video_id} is not visible to the public. It is "
                "private, or it was never published."
            ]
        return [f"The video {video_id} could not be checked: {exc}"]
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return [f"The video {video_id} could not be checked: {exc}"]

    title = str(data.get("title") or "")
    author = str(data.get("author_name") or "")
    if not title:
        problems.append(f"The video {video_id} is visible but carries no title.")
    if expected_title and title != expected_title:
        problems.append(
            f"The video {video_id} is published as {title!r}, not as "
            f"{expected_title!r}."
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video_id", help="The id YouTube gave the video.")
    parser.add_argument(
        "--title",
        default=None,
        help="The title the video was published under, if it should be checked.",
    )
    args = parser.parse_args(argv)

    problems = check(args.video_id, args.title)
    if problems:
        for problem in problems:
            print(f"::error::{problem}", file=sys.stderr)
        return 1
    print(f"The video {args.video_id} is public and can be seen by anybody.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
