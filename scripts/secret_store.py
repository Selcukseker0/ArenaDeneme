"""Read and write the repository secrets.

``gh secret set`` is not available on every runner: the CLI that ships with
the image can be older than the flag the workflow passes, and the run then
fails with "unknown flag". The API does not have that problem, and it
needs the same permission anyway.

A value is sealed with the repository's public key (the same way GitHub
seals it on the web) and sent to
``PUT /repos/{owner}/{repo}/actions/secrets/{name}``.

Two things can be done with this script:

``set``
    Store a value, read from a file or from the standard input.
``restore``
    Fetch the renewed token of an earlier run from its artifact and store
    it, so a channel that has been re-authorised does not need a new
    approval every time its token is renewed.

Usage::

    python scripts/secret_store.py set --repo owner/name \\
        --name YOUTUBE_TOKEN_CANVAS --value-file shorts_engine/token_canvas.json
    python scripts/secret_store.py restore --repo owner/name --channel canvas

A token that has to manage the secrets is read from ``GH_PAT``. The
workflow's own token is not allowed to write them.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests  # noqa: E402

API = "https://api.github.com"
WORKFLOW = "authorise_channel.yml"


def _token() -> str:
    """The token that may manage the secrets."""
    value = os.environ.get("GH_PAT") or os.environ.get("GH_TOKEN", "")
    if not value:
        raise SystemExit(
            "No token with the rights to manage the secrets. Set GH_PAT to a "
            "token with admin rights on the repository."
        )
    return value


def _headers() -> dict[str, str]:
    return {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {_token()}",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _get(path: str, **kwargs) -> requests.Response:
    """Call the GitHub API and return the answer."""
    response = requests.get(f"{API}{path}", headers=_headers(), timeout=60, **kwargs)
    if response.status_code >= 400:
        raise SystemExit(
            f"The API answered {response.status_code} for {path}: {response.text[:400]}"
        )
    return response


def seal(public_key_b64: str, plaintext: str) -> str:
    """Seal a value with the repository's public key."""
    from nacl import encoding, public

    key = public.PublicKey(public_key_b64, encoding.Base64Encoder)
    sealed = public.SealedBox(key).encrypt(plaintext.encode("utf-8"))
    return base64.b64encode(sealed).decode("ascii")


def store(repo: str, name: str, value: str) -> None:
    """Store a value in a repository secret."""
    key = _get(f"/repos/{repo}/actions/secrets/public-key").json()
    encrypted = seal(key["key"], value)
    response = requests.put(
        f"{API}/repos/{repo}/actions/secrets/{name}",
        headers=_headers(),
        json={"encrypted_value": encrypted, "key_id": key["key_id"]},
        timeout=60,
    )
    if response.status_code >= 400:
        raise SystemExit(
            f"The API answered {response.status_code} while writing {name}: "
            f"{response.text[:400]}"
        )


def newest_artifact(repo: str, channel: str) -> dict:
    """The newest artifact that holds the renewed token of a channel.

    Every artifact of the repository is looked at, not only the ones of
    the authorisation workflow: a token that was uploaded by an upload run
    is just as good as one that was uploaded by an authorisation run.
    """
    wanted = f"youtube-token-{channel}"
    artifacts = _get(
        f"/repos/{repo}/actions/artifacts",
        params={"per_page": 100},
    ).json()
    found = [
        artifact
        for artifact in artifacts.get("artifacts", [])
        if artifact.get("name") == wanted and not artifact.get("expired")
    ]
    if not found:
        raise SystemExit(f"No run holds a renewed token for {channel}.")
    found.sort(key=lambda artifact: str(artifact.get("created_at") or ""), reverse=True)
    return found[0]


def artifact_token(repo: str, artifact: dict) -> str:
    """Download an artifact and return the token it holds."""
    response = requests.get(
        f"{API}/repos/{repo}/actions/artifacts/{artifact['id']}/zip",
        headers=_headers(),
        timeout=120,
        allow_redirects=True,
    )
    if response.status_code >= 400:
        raise SystemExit(
            f"The artifact could not be downloaded ({response.status_code}): "
            f"{response.text[:400]}"
        )
    with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
        names = [name for name in bundle.namelist() if name.endswith(".json")]
        if not names:
            raise SystemExit("The artifact holds no token file.")
        # The shortest path is the token itself; the longer ones are the
        # other files that may travel with it.
        name = sorted(names, key=lambda item: (len(item), item))[0]
        return bundle.read(name).decode("utf-8")


def extend_retention(repo: str, artifact: dict, days: int = 90) -> str:
    """Keep the artifact around, so the token can be restored later on.

    The renewed token of a channel lives in this artifact. When it expires,
    a channel whose secret is dead has no token left. The artifact is
    therefore kept for a long time.

    Changing the retention needs the write right on the actions. A token
    without that right keeps the artifact as it is; the artifact then
    keeps its own retention, which is enough to publish with. The reason
    is returned so it can be written down.
    """
    try:
        response = requests.patch(
            f"{API}/repos/{repo}/actions/artifacts/{artifact['id']}",
            headers=_headers(),
            json={"retention_days": days},
            timeout=60,
        )
    except Exception as exc:  # noqa: BLE001 - the upload must not fail over it
        print(f"::warning::The retention of the artifact stays as it is: {exc}")
        return f"error: {exc}"
    if response.status_code >= 400:
        reason = f"http {response.status_code}: {response.text[:200]}"
        print(f"::warning::The retention of the artifact stays as it is: {reason}")
        return reason
    return "ok"


def extend_all_retention(repo: str, days: int = 90) -> list[str]:
    """Keep every token artifact of the repository around.

    A token without the rights to change the artifacts cannot list them
    either. That is not a reason to stop the run: the artifacts keep their
    own retention, and the channels that need them fall back on the
    artifact that is still there.
    """
    kept: list[str] = []
    try:
        artifacts = _get(
            f"/repos/{repo}/actions/artifacts",
            params={"per_page": 100},
        ).json()
    except SystemExit as exc:
        print(f"::warning::The artifacts could not be listed: {exc}")
        return kept
    for artifact in artifacts.get("artifacts", []):
        # The filter of the API matches a name exactly, so the token
        # artifacts are picked out here.
        if not str(artifact.get("name", "")).startswith("youtube-token-"):
            continue
        if artifact.get("expired"):
            continue
        reason = extend_retention(repo, artifact, days)
        kept.append(f"{artifact.get('name')}={artifact.get('id')} ({reason})")
    return kept


def delete_artifact(repo: str, artifact_id: int) -> str:
    """Delete an artifact, so the repository does not fill up with them."""
    try:
        response = requests.delete(
            f"{API}/repos/{repo}/actions/artifacts/{artifact_id}",
            headers=_headers(),
            timeout=60,
        )
    except Exception as exc:  # noqa: BLE001 - the upload must not fail over it
        print(f"::warning::The old artifact stays: {exc}")
        return f"error: {exc}"
    if response.status_code >= 400:
        reason = f"http {response.status_code}: {response.text[:200]}"
        print(f"::warning::The old artifact stays: {reason}")
        return reason
    return "ok"


def refresh_artifact(repo: str, channel: str, token_path: Path) -> str:
    """Make sure the channel has one token artifact that lives long.

    The artifact holds the renewed token of the channel. It is written to
    the given file so that the workflow can upload it again with a long
    life. The id of the old artifact is written next to it, so that the
    workflow can delete it afterwards.
    """
    try:
        artifact = newest_artifact(repo, channel)
        value = artifact_token(repo, artifact)
    except SystemExit as exc:
        print(f"::warning::{exc}")
        return f"none: {exc}"
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(value, encoding="utf-8")
    Path(f"artifact_old_{channel}.txt").write_text(
        f"{artifact['id']}\n", encoding="utf-8"
    )
    print(f"The token of {channel} is ready for a new artifact.")
    return str(artifact["id"])


def _report(channel: str, lines: list[str]) -> None:
    """Record the outcome in a file the workflow commits to the repository."""
    Path(f"authorise_stored_{channel}.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def restore(repo: str, channel: str, secret_name: str) -> int:
    """Store the renewed token of an earlier run in the secret."""
    try:
        artifact = newest_artifact(repo, channel)
        value = artifact_token(repo, artifact)
        store(repo, secret_name, value)
    except SystemExit as exc:
        _report(channel, ["secret_stored=no", f"reason={exc}"])
        print(f"::warning::{exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - the reason has to be written down
        _report(channel, ["secret_stored=no", f"reason={type(exc).__name__}: {exc}"])
        print(f"::warning::{exc}")
        return 1
    extend_retention(repo, artifact)
    _report(
        channel,
        [
            "secret_stored=yes",
            f"source_artifact={artifact['name']}",
            f"source_run={artifact.get('workflow_run', {}).get('id', '')}",
        ],
    )
    print(f"The secret {secret_name} now carries the token of {artifact['name']}.")
    return 0


def read_value(args: argparse.Namespace) -> str:
    """The value to store: from a file or from the standard input."""
    if args.stdin:
        return sys.stdin.read()
    path = Path(args.value_file)
    if not path.exists():
        raise SystemExit(f"There is no file at {path}.")
    return path.read_text(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    # The repository can be named before or after the command, so the
    # option is understood in both places.
    parser.add_argument("--repo", default=os.environ.get("REPO", ""))
    sub = parser.add_subparsers(dest="command", required=True)

    setter = sub.add_parser("set", help="store a value in a secret")
    setter.add_argument("--repo", default=argparse.SUPPRESS)
    setter.add_argument("--name", required=True, help="name of the secret")
    group = setter.add_mutually_exclusive_group(required=True)
    group.add_argument("--value-file", help="file that holds the value")
    group.add_argument("--stdin", action="store_true", help="read the value from stdin")

    restorer = sub.add_parser("restore", help="store the token of an earlier run")
    restorer.add_argument("--repo", default=argparse.SUPPRESS)
    restorer.add_argument("--channel", required=True, help="channel to restore")
    restorer.add_argument("--name", default="", help="name of the secret")

    keeper = sub.add_parser("keep", help="keep the token artifacts alive")
    keeper.add_argument("--repo", default=argparse.SUPPRESS)
    keeper.add_argument("--days", type=int, default=90, help="how long they are kept")

    refresher = sub.add_parser("refresh", help="prepare the token for a new artifact")
    refresher.add_argument("--repo", default=argparse.SUPPRESS)
    refresher.add_argument("--channel", required=True, help="channel to refresh")
    refresher.add_argument("--token-path", required=True, help="file the token is written to")

    args = parser.parse_args(argv)
    # The option is accepted before and after the command; the one that
    # was given last is the one that counts.
    repo = getattr(args, "repo", "") or os.environ.get("REPO", "")
    if not repo:
        raise SystemExit("No repository given. Use --repo owner/name or set REPO.")
    args.repo = repo

    if args.command == "set":
        value = read_value(args)
        if not value.strip():
            raise SystemExit("The value is empty, so there is nothing to store.")
        store(args.repo, args.name, value)
        print(f"The secret {args.name} now carries the new value.")
        return 0

    if args.command == "keep":
        kept = extend_all_retention(args.repo, args.days)
        print(f"{len(kept)} token artifact(s) are kept for {args.days} days.")
        return 0

    if args.command == "refresh":
        result = refresh_artifact(args.repo, args.channel, Path(args.token_path))
        print(result)
        return 0

    secret_name = args.name
    if not secret_name:
        from shorts_engine.authorise_channel import CHANNELS

        if args.channel not in CHANNELS:
            raise SystemExit(f"Unknown channel {args.channel!r}.")
        secret_name = CHANNELS[args.channel][0]
    return restore(args.repo, args.channel, secret_name)


if __name__ == "__main__":
    raise SystemExit(main())
