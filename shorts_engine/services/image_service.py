"""Pollinations.ai image downloader and PIL/Pillow validator.

Supports both modes:
- **Keyed mode** (when ``POLLINATIONS_API_KEY`` is set): calls
  ``https://gen.pollinations.ai/image/{prompt}`` with ``Authorization: Bearer``
  concurrently, without the Classic per-IP limit or corner logo.
- **Classic keyless mode** (default when no key is set): calls
  ``https://image.pollinations.ai/prompt/{prompt}``. Because the Classic API
  enforces 1 image every 45 seconds per IP (returning HTTP 402 with
  ``Retry-After`` otherwise), requests are paced sequentially when keyless.

Every downloaded file is validated with Pillow and upscaled/cropped to the
target 9:16 resolution when the endpoint returns a smaller image.
"""

from __future__ import annotations

import logging
import random
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from typing import Sequence
from urllib.parse import quote

import requests
from PIL import Image, ImageOps, UnidentifiedImageError

from shorts_engine.config import Settings

logger = logging.getLogger(__name__)


def build_image_url(
    prompt: str,
    settings: Settings,
    seed: int,
) -> str:
    """Build the Pollinations image generation URL for a prompt."""
    encoded = quote(prompt.strip(), safe="")
    if settings.pollinations_api_key:
        base = settings.pollinations_gen_url.rstrip("/")
        return (
            f"{base}/{encoded}"
            f"?width={settings.image_width}&height={settings.image_height}"
            f"&model={quote(settings.pollinations_model, safe='')}"
            f"&seed={seed}"
        )
    base = settings.pollinations_classic_url.rstrip("/")
    return (
        f"{base}/{encoded}"
        f"?width={settings.image_width}&height={settings.image_height}"
        f"&model={quote(settings.pollinations_model, safe='')}"
        f"&nologo=true&seed={seed}"
    )


def validate_and_save_image(
    data: bytes,
    output_path: Path,
    target_width: int,
    target_height: int,
) -> Path:
    """Verify raw bytes form a valid image, normalize to target size, and save."""
    if not data:
        raise ValueError("Image response body is empty.")
    try:
        with Image.open(BytesIO(data)) as img:
            img.verify()
        with Image.open(BytesIO(data)) as img:
            rgb = img.convert("RGB")
            if rgb.size != (target_width, target_height):
                rgb = ImageOps.fit(
                    rgb,
                    (target_width, target_height),
                    method=Image.Resampling.LANCZOS,
                )
            output_path.parent.mkdir(parents=True, exist_ok=True)
            rgb.save(output_path, format="JPEG", quality=92)
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"Downloaded payload is not a valid image: {exc}") from exc
    return output_path


def _parse_retry_after(header_value: str | None, fallback: float) -> float:
    if not header_value:
        return fallback
    try:
        parsed = float(header_value.strip())
        return max(1.0, parsed)
    except ValueError:
        return fallback


def download_single_image(
    prompt: str,
    output_path: Path,
    settings: Settings,
    seed: int | None = None,
    session: requests.Session | None = None,
) -> Path:
    """Download and validate one image from Pollinations.ai."""
    chosen_seed = seed if seed is not None else random.randint(1, 9_999_999)
    url = build_image_url(prompt, settings, chosen_seed)
    headers: dict[str, str] = {"Accept": "image/*"}
    if settings.pollinations_api_key:
        headers["Authorization"] = f"Bearer {settings.pollinations_api_key}"

    http = session or requests.Session()
    max_attempts = max(1, settings.retry_attempts)
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            response = http.get(
                url,
                headers=headers,
                timeout=settings.pollinations_timeout_s,
            )
            if response.status_code in {402, 429, 503}:
                wait_s = _parse_retry_after(
                    response.headers.get("Retry-After"),
                    settings.pollinations_classic_min_interval_s
                    if not settings.pollinations_api_key
                    else 5.0 * attempt,
                )
                last_error = RuntimeError(
                    f"Pollinations returned HTTP {response.status_code} "
                    f"(Retry-After={wait_s:.0f}s)"
                )
                if attempt < max_attempts:
                    logger.warning("%s — waiting %.1fs before retry %d/%d", last_error, wait_s, attempt + 1, max_attempts)
                    time.sleep(wait_s)
                    continue
                raise last_error

            response.raise_for_status()
            return validate_and_save_image(
                response.content,
                output_path,
                settings.image_width,
                settings.image_height,
            )
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            if attempt < max_attempts:
                backoff = min(settings.retry_max_wait_s, settings.retry_min_wait_s * (2 ** (attempt - 1)))
                logger.warning(
                    "Image attempt %d/%d failed (%s); retrying in %.1fs",
                    attempt,
                    max_attempts,
                    exc,
                    backoff,
                )
                time.sleep(backoff)
            else:
                break

    raise RuntimeError(f"Failed to download image after {max_attempts} attempts: {last_error}") from last_error


def fetch_images(
    prompts: Sequence[str],
    output_dir: Path,
    settings: Settings,
    session: requests.Session | None = None,
) -> list[Path]:
    """Download a batch of images for the given prompts.

    Uses concurrent downloads in keyed mode and paced sequential downloads in
    keyless Classic mode to stay inside Pollinations' per-IP rate limit.
    """
    if not prompts:
        raise ValueError("prompts must not be empty.")
    output_dir.mkdir(parents=True, exist_ok=True)

    targets = [output_dir / f"scene_{idx:02d}.jpg" for idx in range(len(prompts))]

    if settings.pollinations_api_key:
        logger.info("Fetching %d images concurrently via gen.pollinations.ai", len(prompts))
        results: dict[int, Path] = {}
        with ThreadPoolExecutor(max_workers=min(5, len(prompts))) as executor:
            futures = {
                executor.submit(
                    download_single_image,
                    prompt,
                    targets[idx],
                    settings,
                    None,
                    session,
                ): idx
                for idx, prompt in enumerate(prompts)
            }
            for future in as_completed(futures):
                idx = futures[future]
                results[idx] = future.result()
        return [results[i] for i in range(len(prompts))]

    logger.info(
        "Fetching %d images sequentially via Classic API (%.0fs spacing)",
        len(prompts),
        settings.pollinations_classic_min_interval_s,
    )
    paths: list[Path] = []
    for idx, prompt in enumerate(prompts):
        if idx > 0 and settings.pollinations_classic_min_interval_s > 0:
            time.sleep(settings.pollinations_classic_min_interval_s)
        paths.append(
            download_single_image(
                prompt,
                targets[idx],
                settings,
                session=session,
            )
        )
    return paths
