"""Optional Telegram notification helper (zero extra dependencies)."""
from __future__ import annotations

import logging
import os

import requests

logger = logging.getLogger(__name__)


def send_telegram_upload_alert(channel: str, title: str, video_id: str) -> None:
    """Send a Telegram message with the uploaded Short link if configured.

    Silently returns if ``TELEGRAM_BOT_TOKEN`` or ``TELEGRAM_CHAT_ID`` is unset.
    """
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return

    url = f"https://www.youtube.com/shorts/{video_id}"
    text = f"🚀 Yeni Short Yüklendi!\n\n📺 Kanal: {channel}\n📝 Başlık: {title}\n🔗 {url}"
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": False},
            timeout=10,
        )
        resp.raise_for_status()
        logger.info("Sent Telegram notification for %s", video_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to send Telegram notification: %s", exc)
