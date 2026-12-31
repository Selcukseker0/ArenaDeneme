"""One-time interactive OAuth2 setup script to generate ``token.json``.

Run this ONCE on a machine with a browser after downloading
``client_secrets.json`` from Google Cloud Console (OAuth 2.0 Client ID ->
Desktop app). Afterward, ``pipeline.py`` runs 100% headlessly using the saved
refresh token.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import MANAGE_SCOPES, SCOPES
from shorts_engine.token_utils import parse_token_text


def setup_oauth_token(
    client_secrets_path: Path | None = None,
    token_path: Path | None = None,
) -> Path:
    """Run local OAuth2 flow and persist refresh credentials to ``token.json``."""
    settings = load_settings()
    print(f"ArenaDeneme auth_setup (commit {repo_version()})")
    secrets = client_secrets_path or settings.client_secrets_path
    target = token_path or settings.token_path
    print(f"Token file: {target}")

    if not secrets.is_file():
        raise FileNotFoundError(
            f"Missing {secrets}. Download your OAuth 2.0 Desktop client JSON "
            "from Google Cloud Console and save it there first."
        )

    # The manage scope lets the duplicate-cleanup tool list the channel's
    # videos and change their visibility. It cannot break the upload flow:
    # the upload scope is requested as well.
    scopes = list(MANAGE_SCOPES)
    flow = InstalledAppFlow.from_client_secrets_file(str(secrets), scopes)
    creds = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
    )

    if not creds.refresh_token:
        raise RuntimeError(
            "Google did not return a refresh_token. Revoke prior access for this "
            "app in your Google Account and run this script again."
        )

    granted = list(creds.scopes or scopes)
    missing = [scope for scope in scopes if scope not in granted]
    if missing:
        raise RuntimeError(
            "Google did not grant the requested scopes: "
            + ", ".join(missing)
            + ". The account must approve them on the consent screen. If the "
            "screen does not offer them, add the scopes to the OAuth client's "
            "consent screen configuration (Google Cloud Console -> APIs & "
            "Services -> OAuth consent screen) and revoke this app's access at "
            "myaccount.google.com/permissions before running this again."
        )

    payload = {
        "token": creds.token,
        "refresh_token": creds.refresh_token,
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": granted,
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        _warn_about_lost_scopes(target, granted)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved headless OAuth2 credentials to {target}")
    print(f"Granted scopes: {', '.join(granted)}")
    return target


def _warn_about_lost_scopes(target: Path, granted: list[str]) -> None:
    """Keep the old token and point out any scope the new one is missing.

    Re-running the flow must never quietly weaken a token: the cleanup needs
    the manage scope, and a token that lost it fails later with
    `invalid_scope` — far away from the moment it happened.
    """
    import shutil

    try:
        previous = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return
    lost = sorted(set(previous.get("scopes") or []) - set(granted))
    if not lost:
        return
    backup = target.with_name(target.name + ".bak")
    try:
        shutil.copy2(target, backup)
    except OSError:
        backup = None
    print("")
    print("WARNING: the new token is missing scopes the previous one had:")
    for scope in lost:
        print(f"  - {scope}")
    if backup is not None:
        print(f"The previous token was kept at {backup}.")
    print(
        "The cleanup needs those scopes: without them the duplicate report "
        "fails with `invalid_scope`."
    )


# Channel -> (token file the workflows read, GitHub secret that holds it).
CHANNELS: dict[str, tuple[str, str]] = {
    "en-data": ("shorts_engine/token_uk.json", "YOUTUBE_TOKEN_EN"),
    "tr": ("shorts_engine/token.json", "YOUTUBE_TOKEN_TR"),
    "tr-story": ("shorts_engine/token_story.json", "YOUTUBE_TOKEN_STORY"),
    "canvas": ("shorts_engine/token_canvas.json", "YOUTUBE_TOKEN_CANVAS"),
    "chess": ("shorts_engine/token_chess.json", "YOUTUBE_TOKEN_CHESS"),
}


def repo_version() -> str:
    """The commit the running code comes from.

    An outdated checkout produces old behaviour -- a narrower scope, a
    different token file -- and the difference is invisible in the output.
    Naming the commit makes it obvious.
    """
    import subprocess

    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            cwd=str(Path(__file__).resolve().parent.parent),
            timeout=10,
        )
    except Exception:  # noqa: BLE001 - no git is not a reason to fail
        return "unknown"
    if result.returncode != 0:
        return "unknown"
    return result.stdout.decode("utf-8", "replace").strip() or "unknown"


def token_fingerprint(token: dict) -> str:
    """Short, non-reversible fingerprint of a token's refresh token.

    Two token files can be compared without exposing either of them: the
    fingerprint is the same only for the very same refresh token.
    """
    from shorts_engine.token_utils import token_fingerprint as _fingerprint

    return _fingerprint(token)


def check_channel_binding(token_path: Path, channel: str) -> tuple[bool, str]:
    """Make sure the token is bound to the channel it is meant for.

    The consent screen asks the account which channel to use, and the
    token is bound to that answer. Picking the wrong one is easy when two
    channels share a display name, and the mistake is invisible: the
    token works, it just publishes to somebody else's channel.
    """
    try:
        from shorts_engine.channel_registry import expected_channel

        expected = expected_channel(channel)
        if not expected:
            return True, "no channel is registered for this name"

        from dataclasses import replace

        from shorts_engine.config import load_settings
        from shorts_engine.services.youtube_client import (
            build_youtube_service,
            channel_identity,
        )

        settings = replace(load_settings(), token_path=token_path)
        identity = channel_identity(build_youtube_service(settings))
    except Exception as exc:  # noqa: BLE001 - the reason is the message
        return False, f"the channel could not be checked: {exc}"

    actual = str(identity.get("handle") or "")
    if not actual:
        return False, "YouTube did not report a channel for this token"
    if actual.lower() == expected.lower():
        return True, f"@{actual}"
    return False, (
        f"the token belongs to @{actual}, but {channel} is @{expected}. "
        f"Authorise again and pick @{expected} in the channel picker "
        "(the one that shows this handle)."
    )


def verify_token(token_path: Path) -> tuple[bool, str]:
    """Prove the token works, before it is published.

    A file can look perfect and still be unusable: the refresh token may
    have expired. Minting an access token settles that, and it is the one
    thing every channel needs. The manage scope is checked separately,
    and only when the token actually carries it.
    """
    try:
        from google.auth.transport.requests import Request

        from shorts_engine.services.youtube_client import (
            MANAGE_SCOPES,
            load_credentials,
        )

        creds = load_credentials(token_path)
        creds.refresh(Request())
    except Exception as exc:  # noqa: BLE001 - the reason is the message
        return False, str(exc)

    granted = list(getattr(creds, "scopes", None) or [])
    if not granted or all(scope in granted for scope in MANAGE_SCOPES):
        try:
            from dataclasses import replace

            from shorts_engine.config import load_settings
            from shorts_engine.services.youtube_client import (
                MANAGE_SCOPES,
                build_youtube_service,
                list_own_videos,
            )

            settings = replace(load_settings(), token_path=token_path)
            service = build_youtube_service(settings, scopes=MANAGE_SCOPES)
            videos = list_own_videos(service, max_results=1)
            return True, f"access token ok, manage scope ok ({len(videos)} video)"
        except Exception as exc:  # noqa: BLE001
            return False, f"the access token works but the manage scope does not: {exc}"
    return True, "access token ok (upload scope only)"


def check_token(token_path: Path) -> int:
    """Report the scopes a saved token carries, without touching the network.

    Useful right before pushing the token into a repository secret: it shows
    whether the manage scope really made it into the file, and which token it
    is (fingerprint), so a wrong file can be spotted immediately.
    """
    print(f"ArenaDeneme auth_setup (commit {repo_version()})")
    if not token_path.is_file():
        print(f"No token file at {token_path}.")
        return 1
    try:
        raw = json.loads(token_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"{token_path} is not valid JSON: {exc}")
        return 1
    scopes = list(raw.get("scopes") or [])
    print(f"Token file: {token_path}")
    print(f"Granted scopes: {', '.join(scopes) if scopes else '(none recorded)'}")
    print(f"Fingerprint: {token_fingerprint(raw)}")
    missing = [scope for scope in MANAGE_SCOPES if scope not in scopes]
    if missing:
        print("Missing: " + ", ".join(missing))
        print(
            "The token cannot hide or list existing videos. Run "
            "`python -m shorts_engine.auth_setup` again and approve the new scopes."
        )
        return 1
    print("The token can list and hide existing videos.")
    return 0


def secret_update_hint(secret_name: str, token_path: Path) -> str:
    """Print-ready instructions for putting a token into a GitHub secret.

    The shell command differs between bash and PowerShell, and the PowerShell
    one is what most of us actually run. The raw value is offered as well, for
    pasting straight into the GitHub web form.
    """
    posix = token_path.as_posix()
    if os.name == "nt":
        command = f'gh secret set {secret_name} --body (Get-Content -Raw "{posix}")'
    else:
        command = f'gh secret set {secret_name} --body "$(cat {posix})"'
    return (
        "\nNext step, copy and paste:\n"
        f"  {command}\n"
        "\nOr paste the raw value into GitHub > Settings > Secrets and variables\n"
        "> Actions > New repository secret:\n"
        f"  python -m shorts_engine.auth_setup --print-secret --token-path {posix}\n"
    )


def print_secret(token_path: Path) -> int:
    """Print the token file verbatim, ready to paste into a GitHub secret."""
    # stdout has to stay pure JSON, so the banner goes to stderr.
    print(f"ArenaDeneme auth_setup (commit {repo_version()})", file=sys.stderr)
    if not token_path.is_file():
        print(f"No token file at {token_path}.")
        return 1
    try:
        raw = json.loads(token_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"{token_path} is not valid JSON: {exc}")
        return 1
    granted = list(raw.get("scopes") or [])
    print(
        f"# {token_path} | scopes: {', '.join(granted) if granted else '(none)'} | "
        f"fingerprint: {token_fingerprint(raw)}",
        file=sys.stderr,
    )
    print(raw and json.dumps(raw, indent=2))
    return 0


def find_token_file(directory: Path) -> Path | None:
    """Newest token JSON under a directory, e.g. an unpacked artifact."""
    candidates = [p for p in directory.rglob("token*.json") if p.is_file()]
    if not candidates:
        return None
    return max(candidates, key=lambda p: p.stat().st_mtime)


def publish_secret(secret_name: str, token_path: Path, channel: str = "") -> int:
    """Send a token file into a GitHub secret, byte for byte.

    The value goes in over standard input, so no shell ever gets to
    reinterpret the quotes inside the JSON. That is the whole point: a token
    pasted through `--body "$(cat ...)"` can arrive with its quotes mangled,
    and the secret then holds something that is not JSON at all.
    """
    import shutil
    import subprocess

    if not token_path.is_file():
        print(f"No token file at {token_path}.")
        return 1
    payload = token_path.read_bytes()
    try:
        token = parse_token_text(payload.decode("utf-8-sig"))
    except (ValueError, UnicodeDecodeError) as exc:
        print(f"{token_path} is not a usable token: {exc}")
        return 1

    scopes = list(token.get("scopes") or [])
    missing = [scope for scope in MANAGE_SCOPES if scope not in scopes]
    fingerprint = token_fingerprint(token)
    print(f"Token file: {token_path}")
    print(f"Granted scopes: {', '.join(scopes) if scopes else '(none recorded)'}")
    print(f"Fingerprint: {fingerprint}")
    if missing:
        print(
            "Warning: this token is missing " + ", ".join(missing) + ". "
            "The cleanup will not be able to list or hide videos."
        )

    # The token is checked against the live API before it is published. A
    # token that cannot make a request would only fail later, in a
    # scheduled run, where nobody is watching.
    if channel:
        bound, detail = check_channel_binding(token_path, channel)
        if not bound:
            print(f"\nThis token is not bound to {channel}: {detail}")
            print("The token was NOT published.")
            return 1
        print(f"Bound to channel: {detail}")

    usable, reason = verify_token(token_path)
    if not usable:
        print(f"\nThis token does not work: {reason}")
        print(
            "The token was NOT published. If the reason is 'invalid_grant', "
            "the refresh token has expired and the channel has to be "
            "authorised again."
        )
        return 1
    print(f"Verified against the YouTube API ({reason}).")

    if shutil.which("gh") is None:
        print(
            "\nThe GitHub CLI is not on PATH, so the secret cannot be set from "
            "here. Paste the token into GitHub > Settings > Secrets and "
            "variables > Actions > New repository secret instead:\n"
            f"  python -m shorts_engine.auth_setup --print-secret --token-path {token_path.as_posix()}"
        )
        return 1

    result = subprocess.run(
        ["gh", "secret", "set", secret_name],
        input=payload,
        capture_output=True,
    )
    if result.returncode != 0:
        print(f"gh secret set failed: {result.stderr.decode('utf-8', 'replace').strip()}")
        return result.returncode
    print(f"\nSecret {secret_name} updated.")
    # One line that says everything: which channel, which token, and that
    # it was proven to work before it was published.
    print(
        f"OK  secret={secret_name}  fingerprint={fingerprint}  "
        f"scopes={len(scopes)}  verified=yes"
    )
    return 0


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Create a headless YouTube OAuth2 token.",
    )
    parser.add_argument(
        "--token-path",
        type=Path,
        default=None,
        help=(
            "Where to write the token. The daily workflows read "
            "shorts_engine/token_uk.json (EN channel), shorts_engine/token.json "
            "(TR quiz) and shorts_engine/token_story.json (TR stories)."
        ),
    )
    parser.add_argument(
        "--channel",
        choices=sorted(CHANNELS),
        default=None,
        help=(
            "Channel to authorise. Picks the right token file and prints the "
            "matching `gh secret set` command. Values: "
            + ", ".join(sorted(CHANNELS))
        ),
    )
    parser.add_argument(
        "--client-secrets",
        type=Path,
        default=None,
        help="Path to client_secrets.json.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Only report the scopes of an existing token file.",
    )
    parser.add_argument(
        "--print-secret",
        action="store_true",
        help=(
            "Print the token file as-is, ready to paste into the GitHub secret "
            "form. Nothing is written to GitHub."
        ),
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help=(
            "Push the token file into the channel's GitHub secret with "
            "`gh secret set`, sending the value over stdin so no shell can "
            "mangle it."
        ),
    )
    parser.add_argument(
        "--publish-dir",
        type=Path,
        default=None,
        help=(
            "Search this directory for the newest token*.json (e.g. an "
            "unpacked Actions artifact) and publish that one."
        ),
    )
    args = parser.parse_args()

    secret_name = ""
    token_path = args.token_path
    # Remember whether a path was named explicitly: an explicit path means
    # "publish this file", while `--channel` alone means "renew the channel
    # and publish the result".
    explicit_token_path = args.token_path is not None
    if args.channel:
        default_path, secret_name = CHANNELS[args.channel]
        if token_path is None:
            token_path = Path(default_path)

    if args.publish_dir:
        found = None
        if args.channel:
            # Prefer the file this channel is known to use, so a folder that
            # holds more than one token cannot lead to the wrong secret.
            expected = Path(CHANNELS[args.channel][0]).name
            matches = sorted(args.publish_dir.rglob(expected))
            if matches:
                found = max(matches, key=lambda p: p.stat().st_mtime)
        if found is None:
            found = find_token_file(args.publish_dir)
        if found is None:
            print(f"No token*.json found under {args.publish_dir}.")
            return 1
        print(f"Using {found}")
        token_path = found
        if not secret_name and args.channel is None:
            for channel, (default, secret) in CHANNELS.items():
                if default.endswith(found.name):
                    secret_name = secret
                    break

    if args.print_secret:
        return print_secret(token_path or Path("shorts_engine/token_uk.json"))

    if args.check:
        return check_token(token_path or Path("shorts_engine/token_uk.json"))

    # Publishing an existing file only writes the secret; there is nothing to
    # authorise in that case.
    if args.publish and (args.publish_dir or explicit_token_path):
        if not secret_name:
            print(
                "No secret to publish to. Use --channel "
                + ", ".join(sorted(CHANNELS))
                + " or --token-path together with --channel."
            )
            return 1
        return publish_secret(
            secret_name,
            token_path or Path("shorts_engine/token_uk.json"),
            channel=args.channel or "",
        )

    written = setup_oauth_token(
        client_secrets_path=args.client_secrets,
        token_path=token_path,
    )
    if secret_name:
        print(secret_update_hint(secret_name, written))

    if args.publish:
        # One command does the whole job: approve in the browser, then push
        # the fresh token straight into the channel's secret.
        if not secret_name:
            print(
                "No secret to publish to. Use --channel "
                + ", ".join(sorted(CHANNELS))
                + " or --token-path together with --channel."
            )
            return 1
        return publish_secret(secret_name, written, channel=args.channel or "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
