"""Authorise a channel for the duplicate-cleanup tool.

The cleanup tool needs the ``youtube.force-ssl`` scope. A refresh token can
only be upgraded to scopes the account actually consented to, so the account
has to approve the extra scope once in a browser.

This module drives that approval without needing Python on the user's
machine: a GitHub Actions runner (which can reach Google) prints the consent
URL, then exchanges the code the browser hands back for a token that carries
the manage scope.

Two steps, both on the same workflow:

1. Run it without a code. It prints the consent URL.
2. Open that URL, approve the request, and copy the ``code`` from the
   address bar (the redirect to ``localhost`` fails on the user's machine,
   the code is still in the URL). Run the workflow again with that code.

The renewed token is written to the token file the other workflows read, so
the cleanup can run with it straight away. ``GITHUB_TOKEN`` may not manage
repository secrets; when a token with admin rights is available in
``GH_PAT`` the secret is updated as well, otherwise the token is handed back
as a workflow artifact.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

TOKEN_URI = "https://oauth2.googleapis.com/token"
AUTH_URI = "https://accounts.google.com/o/oauth2/v2/auth"
# Desktop clients may use any port on localhost; the code is read from the
# browser's address bar, so the redirect never has to resolve.
REDIRECT_URI = "http://localhost:8765"

UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
MANAGE_SCOPE = "https://www.googleapis.com/auth/youtube.force-ssl"
SCOPES = (UPLOAD_SCOPE, MANAGE_SCOPE)

# channel -> (GitHub secret holding the token, token file the workflows read)
CHANNELS: dict[str, tuple[str, str]] = {
    "en-data": ("YOUTUBE_TOKEN_EN", "shorts_engine/token_uk.json"),
    "tr": ("YOUTUBE_TOKEN_TR", "shorts_engine/token.json"),
    "tr-story": ("YOUTUBE_TOKEN_STORY", "shorts_engine/token_story.json"),
    "canvas": ("YOUTUBE_TOKEN_CANVAS", "shorts_engine/token_canvas.json"),
    "chess": ("YOUTUBE_TOKEN_CHESS", "shorts_engine/token_chess.json"),
}

SECRET_ENV = {
    "YOUTUBE_TOKEN_EN": "YOUTUBE_TOKEN_EN",
    "YOUTUBE_TOKEN_TR": "YOUTUBE_TOKEN_TR",
    "YOUTUBE_TOKEN_STORY": "YOUTUBE_TOKEN_STORY",
    "YOUTUBE_TOKEN_CANVAS": "YOUTUBE_TOKEN_CANVAS",
    "YOUTUBE_TOKEN_CHESS": "YOUTUBE_TOKEN_CHESS",
}

# The authorization code inside a redirect URL, however the user pasted it.
# The value may be quoted or wrapped in brackets by a chat client.
_CODE_RE = re.compile(r"code=[\"'\[]?([0-9A-Za-z._~%\-/]+)")


def consent_url(
    client_id: str,
    redirect_uri: str = REDIRECT_URI,
    extend_grant: bool = False,
) -> str:
    """Build the Google consent URL that asks for both scopes.

    ``include_granted_scopes`` lets Google add the new scope to the grant
    the account already has, so one approval covers every channel the same
    account owns. It also keeps the old grant, and with it the old refresh
    token: a grant that was revoked comes back revoked, and the token dies
    in an hour. A channel that needs a working token therefore asks for a
    grant of its own, which means one approval per channel.
    """
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true" if extend_grant else "false",
    }
    return f"{AUTH_URI}?{urllib.parse.urlencode(params)}"


def encrypt_secret(public_key_b64: str, plaintext: str) -> str:
    """Seal a secret with the repository's public key.

    GitHub stores secrets encrypted; the workflow can only write a secret by
    encrypting it with the key from ``/actions/secrets/public-key``.
    """
    from nacl import encoding, public

    key = public.PublicKey(public_key_b64, encoding.Base64Encoder)
    sealed = public.SealedBox(key).encrypt(plaintext.encode("utf-8"))
    return base64.b64encode(sealed).decode("ascii")


def build_token_payload(
    response: dict[str, Any],
    client_id: str,
    client_secret: str,
    previous_refresh_token: str = "",
) -> dict[str, Any]:
    """Turn the token endpoint's answer into the token file the repo reads."""
    scope = str(response.get("scope") or "")
    granted = [item for item in scope.split() if item]
    if not granted:
        granted = list(SCOPES)
    return {
        "token": response.get("access_token", ""),
        "refresh_token": response.get("refresh_token") or previous_refresh_token,
        "token_uri": TOKEN_URI,
        "client_id": client_id,
        "client_secret": client_secret,
        "scopes": granted,
    }


def decode_code(code: str) -> str:
    """Undo a percent-encoded code.

    Some browsers hand the redirect URL back with the code escaped
    (``4%2F0AeanS0b...``). Sending that literal string to the token
    endpoint is a different code, and Google answers ``invalid_grant``.
    """
    if "%" not in code:
        return code
    try:
        return urllib.parse.unquote(code)
    except Exception:  # noqa: BLE001 - a broken escape is not worth crashing on
        return code


def channel_of(access_token: str) -> str:
    """Ask YouTube which channel the token actually belongs to.

    The consent screen lets the account pick a channel, and the token is
    bound to that choice. Reading it back proves the token landed on the
    intended channel instead of a sibling one.
    """
    url = (
        "https://www.googleapis.com/youtube/v3/channels"
        "?part=snippet&mine=true"
    )
    request = urllib.request.Request(url, method="GET")
    request.add_header("Authorization", f"Bearer {access_token}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 - the channel is a nice-to-have
        return f"unknown ({exc})"
    items = payload.get("items") or []
    if not items:
        return "unknown (no channel)"
    snippet = items[0].get("snippet") or {}
    return f"{snippet.get('title', '?')} ({items[0].get('id', '?')})"


def exchange_code(code: str, client_id: str, client_secret: str) -> dict[str, Any]:
    """Swap an authorization code for an access and refresh token.

    ``urlopen`` raises an ``HTTPError`` whose text is only "HTTP Error 400:
    Bad Request". Google puts the actual reason in the response body
    (``invalid_grant``, ``invalid_scope``, ``Access blocked`` ...), so the
    body is read and folded into the error message. Without it the failure
    says nothing about what went wrong.
    """
    body = urllib.parse.urlencode(
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": REDIRECT_URI,
            "grant_type": "authorization_code",
        }
    ).encode("ascii")
    request = urllib.request.Request(TOKEN_URI, data=body, method="POST")
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        payload = exc.read().decode("utf-8", "replace").strip()
        raise RuntimeError(
            f"the token endpoint answered {exc.code} {exc.reason}: {payload}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"the token endpoint could not be reached: {exc.reason}") from exc


def _api(path: str, method: str = "GET", payload: dict[str, Any] | None = None) -> Any:
    """Call the GitHub API with the given token."""
    import urllib.request as request_module

    token = os.environ.get("GH_PAT") or os.environ.get("GH_TOKEN", "")
    url = f"https://api.github.com{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    request = request_module.Request(url, data=data, method=method)
    request.add_header("Accept", "application/vnd.github+json")
    request.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    with request_module.urlopen(request, timeout=60) as response:
        raw = response.read().decode("utf-8")
    return json.loads(raw) if raw else {}


def write_secret(repo: str, name: str, value: str) -> None:
    """Store the token in the repository secret.

    ``GITHUB_TOKEN`` has no ``secrets`` permission, so this only works when
    a token with admin rights is supplied through ``GH_PAT``.
    """
    public_key = _api(f"/repos/{repo}/actions/secrets/public-key")
    encrypted = encrypt_secret(public_key["key"], value)
    _api(
        f"/repos/{repo}/actions/secrets/{name}",
        method="PUT",
        payload={"encrypted_value": encrypted, "key_id": public_key["key_id"]},
    )


def _write_status(channel: str, lines: list[str]) -> None:
    """Record the outcome in a file the workflow commits to the repository.

    The run log is not always reachable afterwards, so a failure that cannot
    be read is a failure that cannot be fixed. Every exit path writes its
    reason here.
    """
    Path(f"authorise_status_{channel}.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def _fail(channel: str, secret_name: str, message: str, extra: list[str] | None = None) -> int:
    """Print the reason, record it in the repository and fail the step."""
    print(f"::error::{message}")
    _write_status(
        channel,
        [
            f"channel={channel}",
            f"secret={secret_name}",
            "state=error",
            f"error={message}",
            *(extra or []),
        ],
    )
    return 1


def main() -> int:
    import sys

    channel = os.environ.get("CHANNEL", "en-data")
    if channel not in CHANNELS:
        print(f"::error::Unknown channel {channel!r}. Use {', '.join(CHANNELS)}.")
        return 1

    secret_name, token_path = CHANNELS[channel]
    raw = os.environ.get(SECRET_ENV[secret_name], "")
    if not raw:
        return _fail(
            channel,
            secret_name,
            f"Secret {secret_name} is empty. The channel has no token to upgrade "
            f"yet; create one with `python -m shorts_engine.auth_setup "
            f"--channel {channel}`.",
        )

    try:
        current = json.loads(raw)
    except ValueError as exc:
        return _fail(
            channel,
            secret_name,
            f"Secret {secret_name} does not hold valid JSON: {exc}",
        )

    client_id = str(current.get("client_id") or "")
    client_secret = str(current.get("client_secret") or "")
    if not client_id or not client_secret:
        return _fail(
            channel,
            secret_name,
            f"{secret_name} has no client_id/client_secret. The token was not "
            "created by the OAuth flow and cannot be upgraded.",
        )

    code = (os.environ.get("CODE") or "").strip()
    if not code:
        url = consent_url(client_id)
        print("Step 1 of 2: open this URL, approve the request, then copy the")
        print("'code' parameter from the address bar and run this workflow again")
        print("with that code.")
        print()
        print(url)
        # The log is not always reachable, so the URL is also written to a
        # file the workflow commits to the repository.
        # The file name carries the channel: two channels are often
        # authorised one after the other, and a fixed name would let the
        # second run overwrite the first run's URL.
        url_file = Path(f"authorise_url_{channel}.txt")
        url_file.parent.mkdir(parents=True, exist_ok=True)
        url_file.write_text(url + "\n", encoding="utf-8")
        Path(f"authorise_status_{channel}.txt").write_text(
            f"channel={channel}\n"
            f"secret={secret_name}\n"
            "state=consent-url-issued\n"
            "next=open the URL, approve, then re-run with the code\n",
            encoding="utf-8",
        )
        return 0

    if not code.startswith("4/"):
        # The user usually copies the whole redirect URL (or a chat client's
        # markdown rendering of it). Pick the code out of whatever was pasted.
        match = _CODE_RE.search(code)
        if not match:
            return _fail(
                channel,
                secret_name,
                "No 'code' parameter found in the value you passed. Copy the "
                "code from the address bar of the localhost redirect, or the "
                "whole redirect URL.",
                ["code_kind=not-a-url", f"code_len={len(code)}"],
            )
        code = match.group(1)

    # The code is single use and dies within minutes. Its shape is recorded
    # without the value itself, so a truncated or stale code is visible in
    # the report instead of being guessed at.
    code_shape = [
        "code_kind=code",
        f"code_len={len(code)}",
        f"code_starts_with_4slash={'yes' if code.startswith('4/') else 'no'}",
    ]

    # A code that came back percent-encoded is a valid code in the address
    # bar but a different string on the wire, and Google answers
    # "invalid_grant" for it. The decoded form is tried as well.
    candidates = [code]
    decoded = decode_code(code)
    if decoded != code:
        candidates.append(decoded)
        code_shape.append("code_decoded=yes")

    response: dict[str, Any] | None = None
    failure: Exception | None = None
    for candidate in candidates:
        try:
            response = exchange_code(candidate, client_id, client_secret)
            failure = None
            break
        except Exception as exc:  # noqa: BLE001
            failure = exc

    if response is None:
        print(
            "If the error mentions invalid_scope or 'Access blocked', the OAuth "
            "consent screen of this client does not offer "
            f"{MANAGE_SCOPE}. Add it in the Google Cloud Console (APIs & "
            "Services -> OAuth consent screen -> Data Access) and try again."
        )
        return _fail(
            channel,
            secret_name,
            f"The token exchange failed: {failure}",
            code_shape,
        )

    payload = build_token_payload(
        response,
        client_id,
        client_secret,
        previous_refresh_token=str(current.get("refresh_token") or ""),
    )
    granted = payload["scopes"]
    print(f"Granted scopes: {', '.join(granted)}")
    missing = [scope for scope in SCOPES if scope not in granted]
    if missing:
        return _fail(
            channel,
            secret_name,
            "Google did not grant: " + ", ".join(missing) + ". The consent "
            "screen of this client has to offer them.",
        )

    # The renewed token is written to the file the other workflows read, so
    # the cleanup can use it right away without a secret round-trip.
    target = Path(token_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Renewed token written to {target}")

    # Its fingerprint is published so the token that ends up in the secret can
    # be verified later without exposing the credential. The fingerprint is a
    # convenience: a problem here must not throw away a renewed token.
    try:
        from shorts_engine.token_utils import token_fingerprint
    except Exception:  # noqa: BLE001 - the token matters more than the hash
        def token_fingerprint(_token: dict[str, Any]) -> str:
            return "-"

    fingerprint = token_fingerprint(payload)
    Path(f"authorise_fingerprint_{channel}.txt").write_text(
        fingerprint + "\n", encoding="utf-8"
    )
    print(f"Token fingerprint: {fingerprint}")

    # The consent screen lets the account pick a channel, and the token is
    # bound to that pick. Reading the channel back proves the token landed
    # on the intended channel instead of a sibling one.
    actual_channel = channel_of(str(payload.get("token") or ""))
    print(f"Token belongs to channel: {actual_channel}")

    repo = os.environ.get("REPO", "")
    updated_secret = False
    secret_error = ""
    if os.environ.get("GH_PAT"):
        try:
            write_secret(repo, secret_name, json.dumps(payload, indent=2))
            updated_secret = True
            print(f"Secret {secret_name} now carries the manage scope.")
        except Exception as exc:  # noqa: BLE001
            secret_error = f"{type(exc).__name__}: {exc}"
            print(f"::warning::Could not update the secret {secret_name}: {exc}")
    elif not os.environ.get("GH_TOKEN"):
        secret_error = "neither GH_PAT nor GH_TOKEN is set"
    if not updated_secret:
        print(
            f"::warning::{secret_name} was not updated (the workflow token "
            "cannot manage secrets). The token is attached to this run as an "
            "artifact; update the secret with it if you want the next cleanup "
            "to run without a new approval."
        )

    # The run log is not always reachable, so the outcome is written to a
    # file the workflow commits to the repository: which channel was renewed,
    # which scopes it carries, and whether the secret itself was updated.
    status_lines = [
        f"channel={channel}",
        f"secret={secret_name}",
        f"fingerprint={fingerprint}",
        f"actual_channel={actual_channel}",
        f"scopes={','.join(granted)}",
        f"secret_updated={'yes' if updated_secret else 'no'}",
        # A token without a refresh token dies in an hour, so the report
        # has to say whether there is one.
        f"refresh_token={'present' if payload.get('refresh_token') else 'absent'}",
        f"secret_error={secret_error}",
        "next=download the artifact and publish it, if secret_updated=no",
    ]
    Path(f"authorise_status_{channel}.txt").write_text(
        "\n".join(status_lines) + "\n", encoding="utf-8"
    )
    _write_status(channel, status_lines)

    print()
    if updated_secret:
        print("Next: verify the token")
        print(f"  gh workflow run token_health.yml --ref main")
    else:
        print("Next: publish the artifact to the secret")
        print(
            "  python -m shorts_engine.auth_setup --publish --channel "
            f"{channel} --publish-dir <artifact klasörü>"
        )
    return 0


def run() -> int:
    """Run the authorisation and record the reason of every outcome.

    The run log is not always reachable afterwards, so a failure that
    cannot be read is a failure that cannot be fixed. An error that is
    not handled inside :func:`main` is written to the status file as
    well, so the reason is always somewhere in the repository.
    """
    try:
        return main()
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - the reason must be recorded
        channel = os.environ.get("CHANNEL", "en-data")
        secret_name = CHANNELS.get(channel, ("YOUTUBE_TOKEN", ""))[0]
        import traceback

        traceback.print_exc()
        return _fail(
            channel,
            secret_name,
            f"{type(exc).__name__}: {exc}",
            ["stage=unhandled-error"],
        )


if __name__ == "__main__":
    raise SystemExit(run())
