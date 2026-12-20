"""Redraw an upload as a clean product photo with an image edit model.

The model re-draws rather than masks, so the result looks like a store listing
but can differ in small details (a hidden collar, a half-visible label). Callers
keep the uploaded photo as the item's original so it can always be restored.
"""

import base64
import io
import logging
from pathlib import Path

import httpx
from PIL import Image, ImageOps

from app.config import get_settings

logger = logging.getLogger(__name__)

CLEANUP_PROMPT = (
    "Turn this phone photo into a clean product photo of the main garment, like an online "
    "clothing store's flat-lay image. Show only that one garment, laid flat, centred, facing "
    "the camera, on a plain pure white background. Remove everything else: the surface it "
    "lies on, other clothes, hangers, hands, feet, and any shadow cast on the garment. Use "
    "soft, even studio lighting with a faint natural shadow under the garment. Gently smooth "
    "heavy creases so it looks neatly laid out. It must stay recognisably the same item: keep "
    "its exact colour and fabric texture, collar, buttons, pockets, seams, sleeve length and "
    "proportions, and any label as it is. Do not add logos, text, patterns or details that "
    "are not there."
)


class ImageCleanupUnavailableError(RuntimeError):
    """No endpoint or key is configured for photo cleanup."""


def _endpoint() -> tuple[str, str]:
    settings = get_settings()
    base = (settings.image_cleanup_base_url or settings.ai_base_url or "").rstrip("/")
    key = settings.image_cleanup_api_key or settings.ai_api_key
    if not base or not key:
        raise ImageCleanupUnavailableError("Photo cleanup needs an AI base URL and API key")
    return base, key


def _upload_jpeg(path: Path) -> bytes:
    return _encode_jpeg(ImageOps.exif_transpose(Image.open(path)))


def _encode_jpeg(image: Image.Image) -> bytes:
    image = image.convert("RGB")
    buf = io.BytesIO()
    image.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def clean_up_photo(path: Path) -> Image.Image:
    """Send the photo at `path` to the image edit endpoint and return the cleaned image."""
    _endpoint()  # report a missing key before reading the photo
    return clean_up_image_bytes(_upload_jpeg(path))


def clean_up_image(image: Image.Image) -> Image.Image:
    """Like clean_up_photo, for an image already in memory."""
    _endpoint()
    return clean_up_image_bytes(_encode_jpeg(image))


def clean_up_image_bytes(jpeg: bytes) -> Image.Image:
    settings = get_settings()
    base, key = _endpoint()
    response = httpx.post(
        f"{base}/images/edits",
        headers={"Authorization": f"Bearer {key}"},
        data={
            "model": settings.image_cleanup_model,
            "prompt": CLEANUP_PROMPT,
            "quality": settings.image_cleanup_quality,
            "size": "auto",
            "background": "opaque",
            "output_format": "jpeg",
            "n": "1",
        },
        files={"image": ("photo.jpg", jpeg, "image/jpeg")},
        timeout=settings.image_cleanup_timeout,
    )
    response.raise_for_status()
    body = response.json()
    encoded = (body.get("data") or [{}])[0].get("b64_json")
    if not encoded:
        raise ValueError("Image edit response carried no image")
    usage = body.get("usage") or {}
    logger.info(
        "Photo cleanup done with %s (%s input / %s output tokens)",
        settings.image_cleanup_model,
        usage.get("input_tokens"),
        usage.get("output_tokens"),
    )
    image = Image.open(io.BytesIO(base64.b64decode(encoded)))
    image.load()
    return image
