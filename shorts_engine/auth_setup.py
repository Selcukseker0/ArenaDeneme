"""One-time interactive OAuth2 setup script to generate ``token.json``.

Run this ONCE on a machine with a browser after downloading
``client_secrets.json`` from Google Cloud Console (OAuth 2.0 Client ID ->
Desktop app). Afterward, ``pipeline.py`` runs 100% headlessly using the saved
refresh token.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

from shorts_engine.config import load_settings
from shorts_engine.services.youtube_client import MANAGE_SCOPES, SCOPES


def setup_oauth_token(
    client_secrets_path: Path | None = None,
    token_path: Path | None = None,
) -> Path:
    """Run local OAuth2 flow and persist refresh credentials to ``token.json``."""
    settings = load_settings()
    secrets = client_secrets_path or settings.client_secrets_path
    target = token_path or settings.token_path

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
            + ". The account must approve them on the consent screen."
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
    target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved headless OAuth2 credentials to {target}")
    print(f"Granted scopes: {', '.join(granted)}")
    return target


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
        "--client-secrets",
        type=Path,
        default=None,
        help="Path to client_secrets.json.",
    )
    args = parser.parse_args()

    setup_oauth_token(
        client_secrets_path=args.client_secrets,
        token_path=args.token_path,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
