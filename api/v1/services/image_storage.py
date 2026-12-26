"""Image validation, metadata extraction, thumbnail generation, and confined disk storage."""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import BinaryIO
from uuid import uuid4

from api.config import settings
from ..errors import BadRequestError, PayloadTooLargeError, ValidationError

try:
    from PIL import Image as PILImage

    PILLOW_AVAILABLE = True
except ImportError:
    PILImage = None
    PILLOW_AVAILABLE = False

MAX_IMAGE_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB
UPLOAD_CHUNK_SIZE = 64 * 1024  # 64 KB
MAX_IMAGE_PIXELS = 40_000_000  # Anti-decompression-bomb pixel cap

ALLOWED_IMAGE_FORMATS: dict[str, str] = {
    "JPEG": "jpg",
    "PNG": "png",
    "TIFF": "tiff",
    "BMP": "bmp",
    "WEBP": "webp",
}

ALLOWED_IMAGE_EXTENSIONS: frozenset[str] = frozenset(ALLOWED_IMAGE_FORMATS.values())

MEDIA_TYPE_BY_FORMAT: dict[str, str] = {
    "JPEG": "image/jpeg",
    "JPG": "image/jpeg",
    "PNG": "image/png",
    "TIFF": "image/tiff",
    "TIF": "image/tiff",
    "BMP": "image/bmp",
    "WEBP": "image/webp",
}

MEDIA_TYPE_BY_EXT: dict[str, str] = {
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "png": "image/png",
    "tiff": "image/tiff",
    "tif": "image/tiff",
    "bmp": "image/bmp",
    "webp": "image/webp",
}

if PILLOW_AVAILABLE and PILImage is not None:
    PILImage.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


@dataclass(frozen=True)
class ImageMetadata:
    """Extracted image dimensions, validated format, SHA-256 checksum, and thumbnail."""

    width: int
    height: int
    n_channels: int
    image_format: str
    file_ext: str
    sha256: str
    thumbnail_bytes: bytes | None


def read_upload_stream(
    stream: BinaryIO,
    *,
    max_bytes: int | None = None,
    chunk_size: int = UPLOAD_CHUNK_SIZE,
) -> bytes:
    """Read an uploaded stream in fixed-size chunks, aborting once ``max_bytes`` is exceeded."""
    cap = settings.max_image_upload_bytes if max_bytes is None else max_bytes
    if cap < 0:
        raise ValueError("max_bytes must be non-negative")

    chunks: list[bytes] = []
    total = 0
    while True:
        # Read at most one byte past the cap so huge payloads fail without buffering.
        to_read = min(chunk_size, cap - total + 1)
        chunk = stream.read(to_read)
        if not chunk:
            break
        total += len(chunk)
        if total > cap:
            raise PayloadTooLargeError(
                f"Uploaded image exceeds maximum allowed size of {cap} bytes."
            )
        chunks.append(chunk)
    return b"".join(chunks)


def resolve_safe_upload_path(base_dir: Path, relative_path: str) -> Path:
    """Resolve ``relative_path`` inside ``base_dir``, rejecting traversal or absolute paths."""
    if not relative_path or not relative_path.strip():
        raise BadRequestError("Upload path must not be empty.")
    if "\x00" in relative_path:
        raise BadRequestError("Invalid upload path: NUL byte is not permitted.")
    if relative_path.startswith(("/", "\\")):
        raise BadRequestError("Invalid upload path: absolute paths are not permitted.")
    if (
        Path(relative_path).is_absolute()
        or PurePosixPath(relative_path).is_absolute()
        or PureWindowsPath(relative_path).is_absolute()
    ):
        raise BadRequestError("Invalid upload path: absolute paths are not permitted.")

    base_resolved = base_dir.resolve()
    candidate_resolved = (base_resolved / relative_path).resolve()
    if candidate_resolved == base_resolved or not candidate_resolved.is_relative_to(base_resolved):
        raise BadRequestError("Invalid upload path: path escapes upload directory.")
    return candidate_resolved


def media_type_for_format(image_format: str | None) -> str:
    """Map an allow-listed image format name to a safe raster MIME type."""
    if not image_format:
        return "application/octet-stream"
    return MEDIA_TYPE_BY_FORMAT.get(image_format.strip().upper(), "application/octet-stream")


def media_type_for_path(file_path: Path) -> str:
    """Map a file's extension to a safe allow-listed MIME type (never HTML or SVG)."""
    ext = file_path.suffix.lower().lstrip(".")
    return MEDIA_TYPE_BY_EXT.get(ext, "application/octet-stream")


def _validate_pil_header(img: object) -> tuple[str, int, int]:
    """Check allow-listed format, positive dimensions, and pixel bomb cap."""
    fmt = (getattr(img, "format", None) or "").upper()
    if fmt not in ALLOWED_IMAGE_FORMATS:
        raise ValidationError(
            f"Unsupported image format {fmt or 'unknown'!r}. "
            f"Allowed formats: {', '.join(sorted(ALLOWED_IMAGE_FORMATS))}."
        )
    width, height = getattr(img, "size", (0, 0))
    if width <= 0 or height <= 0:
        raise ValidationError("Image dimensions must be positive.")
    if width * height > MAX_IMAGE_PIXELS:
        raise ValidationError(
            f"Image resolution ({width}x{height}) exceeds maximum allowed {MAX_IMAGE_PIXELS} pixels."
        )
    return fmt, width, height


def extract_image_metadata(
    image_bytes: bytes,
    *,
    generate_thumbnail: bool = True,
    max_bytes: int | None = None,
) -> ImageMetadata:
    """Validate image bytes with Pillow, compute SHA-256, and extract metadata/thumbnail."""
    cap = settings.max_image_upload_bytes if max_bytes is None else max_bytes
    if len(image_bytes) > cap:
        raise PayloadTooLargeError(
            f"Uploaded image exceeds maximum allowed size of {cap} bytes."
        )
    if not image_bytes:
        raise ValidationError("Uploaded image file is empty.")

    if not PILLOW_AVAILABLE or PILImage is None:
        raise ValidationError("Image validation is unavailable because Pillow is not installed.")

    PILImage.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    sha256_hex = hashlib.sha256(image_bytes).hexdigest()

    try:
        with PILImage.open(io.BytesIO(image_bytes)) as probe:
            _validate_pil_header(probe)
            probe.verify()

        with PILImage.open(io.BytesIO(image_bytes)) as pil_img:
            fmt, width, height = _validate_pil_header(pil_img)
            pil_img.load()
            n_channels = len(pil_img.getbands())
            thumbnail_bytes: bytes | None = None
            if generate_thumbnail:
                thumb = pil_img.copy()
                thumb.thumbnail((400, 400))
                thumb_buf = io.BytesIO()
                thumb.convert("RGB").save(thumb_buf, format="JPEG", quality=85)
                thumbnail_bytes = thumb_buf.getvalue()
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError(f"Invalid or corrupted image file: {exc}") from exc

    return ImageMetadata(
        width=width,
        height=height,
        n_channels=n_channels,
        image_format=fmt,
        file_ext=ALLOWED_IMAGE_FORMATS[fmt],
        sha256=sha256_hex,
        thumbnail_bytes=thumbnail_bytes,
    )


def write_upload_bytes(abs_path: Path, data: bytes) -> None:
    """Create parent directories and write uploaded image bytes to disk."""
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    abs_path.write_bytes(data)


def delete_upload(relative_path: str) -> None:
    """Remove a stored upload under ``upload_base_dir``; a missing file is not an error."""
    resolve_safe_upload_path(Path(settings.upload_base_dir), relative_path).unlink(missing_ok=True)


def save_lab_image(
    image_bytes: bytes,
    *,
    lab_experiment_id: int,
    lab_analysis_id: int,
    timestamp: datetime,
    file_ext: str,
) -> str:
    """Write a lab image under ``upload_base_dir`` and return its relative storage path.

    The path names the analysis the image belongs to and carries a random part:
    ids repeat after a database reset or restore while the files stay. A file
    already there is never overwritten.
    """
    if file_ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError(f"Disallowed image extension {file_ext!r}.")
    ts_safe = timestamp.isoformat().replace(":", "-")
    rel_path = f"lab_images/{lab_experiment_id}/{lab_analysis_id}_{ts_safe}_{uuid4().hex}.{file_ext}"
    abs_path = resolve_safe_upload_path(Path(settings.upload_base_dir), rel_path)
    abs_path.parent.mkdir(parents=True, exist_ok=True)
    handle = abs_path.open("xb")
    try:
        with handle:
            handle.write(image_bytes)
    except BaseException:
        # "xb" created the file, so what is there is this write's partial
        # copy; a file that already existed failed the open above instead.
        abs_path.unlink(missing_ok=True)
        raise
    return rel_path


def sensor_image_path(*, channel_id: int, timestamp: datetime, file_ext: str) -> str:
    """The relative storage path of the image of a channel at an instant."""
    if file_ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError(f"Disallowed image extension {file_ext!r}.")
    ts_safe = timestamp.isoformat().replace(":", "-")
    return f"images/{channel_id}/{ts_safe}.{file_ext}"


def save_sensor_image(image_bytes: bytes, rel_path: str) -> None:
    """Write a sensor image under ``upload_dir`` at a path ``sensor_image_path`` gave."""
    abs_path = resolve_safe_upload_path(Path(settings.upload_dir), rel_path.removeprefix("images/"))
    write_upload_bytes(abs_path, image_bytes)
