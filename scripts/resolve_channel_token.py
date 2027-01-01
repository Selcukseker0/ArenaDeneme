"""Prepare the token file of a channel before it uploads.

The secret of a channel holds the token that the upload uses. A refresh
token can die quietly: Google revokes it when the account changes, or it
simply expires. The upload then fails even though the channel was
re-authorised a moment earlier, because the renewed token waits in the
artifact of that run and never reached the secret.

So the secret is not trusted on its own. The token of the secret is
written first, then it is checked: a token that cannot refresh is dead,
and the newest renewed token of the channel takes its place. The channel
publishes again without a person in the loop.

Usage::

    python scripts/resolve_channel_token.py --channel canvas \\
        --token-path shorts_engine/token_canvas.json

The channel decides which secret is read and which token file is written.
The token of the secret is looked up in the environment, the renewed
token of an earlier run is fetched from the artifact of the run that
renewed it.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.secret_store import (  # noqa: E402
    artifact_token,
    extend_retention,
    newest_artifact,
    store,
)


def _secret_of(channel: str) -> str:
    """The secret that holds the token of a channel."""
    from shorts_engine.authorise_channel import CHANNELS

    if channel not in CHANNELS:
        raise SystemExit(
            f"Unknown channel {channel!r}. Use one of {', '.join(sorted(CHANNELS))}."
        )
    return CHANNELS[channel][0]


def _write(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


def _heal_the_secret(repo: str, secret_name: str, value: str) -> bool:
    """Write the working token back into the dead secret, if that is allowed.

    A secret whose token has died is a wound that stays open: every
    run falls back to the artifact, and the secret is only fixed when
    somebody re-authorises the channel by hand. The renewed token that
    the run already holds is the token the secret should have. Writing
    it back is done through the API of GitHub, with the token that has
    the rights to manage the secrets.

    If that token is not there, the channel still publishes: the
    artifact fallback is enough. The secret is simply repaired the next
    time a run has the rights to do it.
    """
    if not (os.environ.get("GH_PAT") or os.environ.get("GH_TOKEN")):
        print(
            "::warning::No token with the rights to write the secrets; the "
            f"secret {secret_name} is left as it is."
        )
        return False
    try:
        store(repo, secret_name, value)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - the channel must keep publishing
        print(f"::warning::The secret {secret_name} could not be repaired: {exc}")
        return False
    print(f"The secret {secret_name} now holds the renewed token.")
    return True


def _note_source(channel: str, source: str, detail: str = "") -> None:
    """Record where the token of a channel came from.

    The token report has to say this: a channel whose secret is dead but
    that publishes with a renewed token is healthy, yet its secret still
    has to be written anew.
    """
    path = Path("shorts_engine/channel_token_sources.json")
    record: dict[str, dict[str, str]] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                record = loaded
        except ValueError:
            record = {}
    record[channel] = {"source": source}
    if detail:
        record[channel]["detail"] = detail
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _alive(token_path: Path) -> bool:
    """Whether the token of the file still refreshes."""
    from shorts_engine.services.youtube_client import (
        TokenRevokedError,
        TokenScopeError,
        load_credentials,
    )

    try:
        load_credentials(token_path, force_refresh=True)
    except (TokenRevokedError, TokenScopeError) as exc:
        print(f"::warning::{exc}")
        return False
    except Exception as exc:  # noqa: BLE001 - a network problem is not a dead token
        print(f"::warning::The token could not be checked ({exc}); it is kept.")
        return True
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", required=True, help="channel to prepare")
    parser.add_argument("--token-path", required=True, help="file the token is written to")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""))
    args = parser.parse_args(argv)

    secret_name = _secret_of(args.channel)
    token_path = Path(args.token_path)
    secret_value = os.environ.get(secret_name, "").strip()

    if secret_value:
        try:
            json.loads(secret_value)
        except ValueError:
            print(f"::warning::The secret {secret_name} does not hold valid JSON.")
        else:
            _write(token_path, secret_value)
            if _alive(token_path):
                _note_source(args.channel, "secret")
                print(f"The token of {secret_name} works.")
                return 0
            print(f"::warning::The token of {secret_name} is dead.")

    # The secret is empty or dead: the renewed token of an earlier run is
    # the one that still works.
    if not args.repo:
        raise SystemExit(
            "No repository given, so the renewed token of an earlier run cannot "
            "be fetched. Use --repo owner/name or set GITHUB_REPOSITORY."
        )
    artifact = newest_artifact(args.repo, args.channel)
    value = artifact_token(args.repo, artifact)
    _write(token_path, value)
    # The artifact holds the renewed token. It has to stay, otherwise the
    # next run has nothing left to fall back on.
    extend_retention(args.repo, artifact)
    if not _alive(token_path):
        raise SystemExit(
            f"The renewed token of {args.channel} is dead as well. The channel "
            "has to be authorised again."
        )
    healed = _heal_the_secret(args.repo, secret_name, value)
    _note_source(
        args.channel,
        "secret" if healed else "artifact",
        (
            "The token of the secret was dead; the renewed token of run "
            f"{artifact.get('workflow_run', {}).get('id', '?')} was written "
            "back into the secret."
        )
        if healed
        else (
            "The token of the secret is dead; the renewed token of run "
            f"{artifact.get('workflow_run', {}).get('id', '?')} is used."
        ),
    )
    if healed:
        print(f"The secret of {args.channel} was repaired and is used again.")
    else:
        print(f"The renewed token of {args.channel} is used instead of the secret.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
