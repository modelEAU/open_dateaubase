"""Image metadata extraction, thumbnail generation, and upload disk storage."""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from api.config import settings

try:
    from PIL import Image as PILImage

    PILLOW_AVAILABLE = True
except ImportError:
    PILImage = None
    PILLOW_AVAILABLE = False


@dataclass(frozen=True)
class ImageMetadata:
    """Extracted image dimensions, format, and optional JPEG thumbnail."""

    width: int
    height: int
    n_channels: int
    image_format: str
    thumbnail_bytes: bytes | None


def file_extension(filename: str | None, *, default: str = "bin") -> str:
    """Return the normalized lowercase extension without leading dot."""
    return Path(filename or f"image.{default}").suffix.lower().lstrip(".") or default


def extract_image_metadata(
    image_bytes: bytes, *, default_format: str = "BIN"
) -> ImageMetadata:
    """Extract image dimensions, channels, format, and 400x400 JPEG thumbnail."""
    width, height, n_channels = 0, 0, 0
    img_format = default_format
    thumbnail_bytes = None

    if PILLOW_AVAILABLE and PILImage is not None:
        try:
            pil_img = PILImage.open(io.BytesIO(image_bytes))
            width, height = pil_img.size
            n_channels = len(pil_img.getbands())
            img_format = pil_img.format or default_format
            thumb = pil_img.copy()
            thumb.thumbnail((400, 400))
            thumb_buf = io.BytesIO()
            thumb.convert("RGB").save(thumb_buf, format="JPEG", quality=85)
            thumbnail_bytes = thumb_buf.getvalue()
        except Exception:
            pass

    return ImageMetadata(
        width=width,
        height=height,
        n_channels=n_channels,
        image_format=img_format,
        thumbnail_bytes=thumbnail_bytes,
    )


def write_upload_bytes(abs_path: Path, data: bytes) -> None:
    """Create parent directories and write uploaded image bytes to disk."""
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(data)


def save_lab_image(
    image_bytes: bytes,
    *,
    lab_experiment_id: int,
    replicate: int,
    timestamp: datetime,
    file_ext: str,
) -> str:
    """Write a lab image under ``upload_base_dir`` and return its relative storage path."""
    ts_safe = timestamp.isoformat().replace(":", "-")
    rel_path = f"lab_images/{lab_experiment_id}/{replicate}_{ts_safe}.{file_ext}"
    abs_path = Path(settings.upload_base_dir) / rel_path
    write_upload_bytes(abs_path, image_bytes)
    return rel_path


def save_sensor_image(
    image_bytes: bytes,
    *,
    channel_id: int,
    timestamp: datetime,
    file_ext: str,
) -> str:
    """Write a sensor image under ``upload_dir`` and return its relative storage path."""
    ts_safe = timestamp.isoformat().replace(":", "-")
    rel_path = f"images/{channel_id}/{ts_safe}.{file_ext}"
    abs_path = Path(settings.upload_dir) / str(channel_id) / f"{ts_safe}.{file_ext}"
    write_upload_bytes(abs_path, image_bytes)
    return rel_path
