"""Regression tests for SEC-06 / Issue #111: image upload & download hardening."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient
from PIL import Image as PILImage

from api.config import settings
from api.database import get_db
from api.main import app
from api.v1.dependencies import get_current_user
from api.v1.errors import BadRequestError, PayloadTooLargeError, ValidationError
from api.v1.services import image_storage, ingestion_service


def _make_image_bytes(fmt: str = "PNG", size: tuple[int, int] = (4, 4)) -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", size, color="red").save(buf, format=fmt)
    return buf.getvalue()


def _principal(role: str = "member", user_id: int = 1, org_id: int = 1) -> dict:
    return {
        "user_id": user_id,
        "org_id": org_id,
        "role": role,
        "is_platform_admin": False,
        "person_id": user_id,
    }


def _conn_with_site_owner(owner_id: int | None):
    conn = MagicMock()
    conn.cursor.return_value.execute.return_value.fetchone.return_value = (
        None if owner_id is ... else (owner_id,)
    )
    return conn


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def isolated_uploads(monkeypatch, tmp_path):
    upload_dir = tmp_path / "uploads" / "images"
    upload_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "upload_dir", str(upload_dir))
    return tmp_path / "uploads"


class _TrackingStream:
    """Binary stream yielding zeros up to ``total_size`` while tracking read bytes."""

    def __init__(self, total_size: int) -> None:
        self.total_size = total_size
        self.bytes_read = 0

    def read(self, n: int = -1) -> bytes:
        if self.bytes_read >= self.total_size:
            return b""
        remaining = self.total_size - self.bytes_read
        to_give = remaining if n < 0 else min(n, remaining)
        self.bytes_read += to_give
        return b"A" * to_give


# ---------------------------------------------------------------------------
# 1. Streaming size limit (413)
# ---------------------------------------------------------------------------


class TestStreamingSizeLimit:
    def test_default_cap_is_20_mb(self):
        assert image_storage.MAX_IMAGE_UPLOAD_BYTES == 20 * 1024 * 1024

    def test_read_upload_stream_aborts_before_buffering_unbounded_bytes(self):
        cap = image_storage.MAX_IMAGE_UPLOAD_BYTES
        stream = _TrackingStream(total_size=100 * 1024 * 1024)  # 100 MB virtual stream

        with pytest.raises(PayloadTooLargeError):
            image_storage.read_upload_stream(stream)  # type: ignore[arg-type]

        # Stopped immediately after crossing the 20 MB cap, never buffering 100 MB.
        assert stream.bytes_read == cap + 1

    def test_oversized_site_picture_returns_413(self, client, isolated_uploads):
        conn = _conn_with_site_owner(1)
        app.dependency_overrides[get_db] = lambda: conn
        try:
            oversized = b"\x00" * (image_storage.MAX_IMAGE_UPLOAD_BYTES + 1024)
            resp = client.post(
                "/api/v1/sites/10/sampling-locations/5/picture",
                files={"picture": ("big.png", io.BytesIO(oversized), "image/png")},
            )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 413

    def test_oversized_sensor_and_lab_image_return_413(
        self, client, isolated_uploads, monkeypatch
    ):
        monkeypatch.setattr(settings, "max_image_upload_bytes", 1024)
        conn = MagicMock()
        app.dependency_overrides[get_db] = lambda: conn
        try:
            oversized = b"X" * 2048
            resp_sensor = client.post(
                "/api/v1/ingest/sensor-image",
                data={
                    "das_name": "PlantSCADA",
                    "signal_interface_name": "CamSI",
                    "tag": "CAM-01",
                    "parameter_name": "floc",
                    "unit_name": "-",
                    "timestamp": "2026-01-01T00:00:00Z",
                },
                files={"image": ("big.png", io.BytesIO(oversized), "image/png")},
            )
            resp_lab = client.post(
                "/api/v1/ingest/lab-image",
                data={
                    "name": "Exp",
                    "experiment_datetime": "2026-01-01T00:00:00Z",
                    "sample_id": "1",
                    "parameter_id": "1",
                    "sampling_point_id": "1",
                    "unit_id": "1",
                    "series_name": "s",
                },
                files=[("images", ("big.png", io.BytesIO(oversized), "image/png"))],
            )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp_sensor.status_code == 413
        assert resp_lab.status_code == 413


# ---------------------------------------------------------------------------
# 2. Content validation & spoofed / disallowed payload rejection (422)
# ---------------------------------------------------------------------------


class TestContentValidation:
    @pytest.mark.parametrize(
        ("filename", "payload"),
        [
            ("evil.html", b"<html><script>alert(1)</script></html>"),
            ("vector.svg", b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'),
            ("spoofed.jpg", b"<html><body>not a jpeg</body></html>"),
            ("garbage.png", b"\x00\xff\x13\x37random-garbage"),
            ("empty.png", b""),
            ("truncated.png", _make_image_bytes("PNG")[:24]),
            ("truncated.jpg", _make_image_bytes("JPEG")[:24]),
            ("anim.gif", _make_image_bytes("GIF")),
            (None, b"not-an-image"),
        ],
    )
    def test_extract_image_metadata_rejects_non_image_or_disallowed(self, filename, payload):
        with pytest.raises(ValidationError):
            image_storage.extract_image_metadata(payload)

    @pytest.mark.parametrize(
        ("filename", "payload"),
        [
            ("evil.html", b"<html><script>alert(1)</script></html>"),
            ("vector.svg", b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
            ("spoofed.jpg", b"<html>not a jpg</html>"),
            ("garbage.png", b"random-garbage-bytes"),
        ],
    )
    def test_http_endpoints_reject_spoofed_payloads_with_422(
        self, client, isolated_uploads, filename, payload
    ):
        conn = _conn_with_site_owner(1)
        app.dependency_overrides[get_db] = lambda: conn
        try:
            with patch(
                "api.v1.endpoints.sites.site_repository.get_sampling_locations_for_site",
                return_value=[{"id": 5, "picture_path": None}],
            ):
                resp_site = client.post(
                    "/api/v1/sites/10/sampling-locations/5/picture",
                    files={"picture": (filename, io.BytesIO(payload), "image/jpeg")},
                )

            resp_sensor = client.post(
                "/api/v1/ingest/sensor-image",
                data={
                    "das_name": "PlantSCADA",
                    "signal_interface_name": "CamSI",
                    "tag": "CAM-01",
                    "parameter_name": "floc",
                    "unit_name": "-",
                    "timestamp": "2026-01-01T00:00:00Z",
                },
                files={"image": (filename, io.BytesIO(payload), "image/jpeg")},
            )

            with patch(
                "api.v1.services.ingestion_service.ingestion_repository.get_sample_sampling_point_id",
                return_value=1,
            ):
                resp_lab = client.post(
                    "/api/v1/ingest/lab-image",
                    data={
                        "name": "Exp",
                        "experiment_datetime": "2026-01-01T00:00:00Z",
                        "sample_id": "1",
                        "parameter_id": "1",
                        "sampling_point_id": "1",
                        "unit_id": "1",
                        "series_name": "s",
                    },
                    files=[("images", (filename, io.BytesIO(payload), "image/jpeg"))],
                )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp_site.status_code == 422
        assert resp_sensor.status_code == 422
        assert resp_lab.status_code == 422

    def test_upload_file_with_none_filename_rejected_when_invalid_bytes(
        self, isolated_uploads
    ):
        upload = UploadFile(filename=None, file=io.BytesIO(b"<html>bad</html>"))
        raw = image_storage.read_upload_stream(upload.file)
        with pytest.raises(ValidationError):
            image_storage.extract_image_metadata(raw)

    def test_decompression_bomb_pixel_cap_rejected(self, monkeypatch):
        assert PILImage.MAX_IMAGE_PIXELS == 40_000_000
        monkeypatch.setattr(image_storage, "MAX_IMAGE_PIXELS", 10)
        png_100px = _make_image_bytes("PNG", size=(10, 10))
        with pytest.raises(ValidationError, match="pixels"):
            image_storage.extract_image_metadata(png_100px)


# ---------------------------------------------------------------------------
# 3. Valid uploads: format-derived extension, filename=None, SHA-256
# ---------------------------------------------------------------------------


class TestValidImageUploads:
    @pytest.mark.parametrize(
        ("fmt", "expected_ext"),
        [
            ("PNG", "png"),
            ("JPEG", "jpg"),
            ("TIFF", "tiff"),
            ("BMP", "bmp"),
            ("WEBP", "webp"),
        ],
    )
    def test_allowed_formats_extract_metadata_and_sha256(self, fmt, expected_ext):
        raw = _make_image_bytes(fmt)
        meta = image_storage.extract_image_metadata(raw)
        assert meta.image_format == fmt
        assert meta.file_ext == expected_ext
        assert meta.width == 4
        assert meta.height == 4
        assert meta.sha256 == hashlib.sha256(raw).hexdigest()
        assert meta.thumbnail_bytes is not None

    def test_sensor_image_derives_extension_from_pillow_ignoring_filename(
        self, client, isolated_uploads
    ):
        png_bytes = _make_image_bytes("PNG")
        expected_sha = hashlib.sha256(png_bytes).hexdigest()
        conn = MagicMock()
        app.dependency_overrides[get_db] = lambda: conn
        try:
            with (
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_channel_kind_by_name", return_value=1),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_parameter_by_name", return_value=16),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_unit_by_name", return_value=11),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_or_create_das", return_value=(1, False)),
                patch("api.v1.services.ingestion_service.signal_interface_repository.find_signal_interface_by_das_and_name", return_value=2),
                patch("api.v1.services.ingestion_service.ingestion_repository.find_or_create_sensor_metadata", return_value=42),
                patch("api.v1.services.ingestion_service.value_repository.insert_image_value", return_value=99),
            ):
                resp = client.post(
                    "/api/v1/ingest/sensor-image",
                    data={
                        "das_name": "PlantSCADA",
                        "signal_interface_name": "CamSI",
                        "tag": "CAM-01",
                        "parameter_name": "floc",
                        "unit_name": "-",
                        "timestamp": "2026-01-01T00:00:00Z",
                    },
                    # Misleading .html/.jpg extension on PNG bytes
                    files={"image": ("misleading.html", io.BytesIO(png_bytes), "text/html")},
                )
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 201
        body = resp.json()
        assert body["storage_path"].endswith(".png")
        assert body["sha256"] == expected_sha
        assert (isolated_uploads / body["storage_path"]).is_file()

    def test_upload_with_filename_none_succeeds_via_service(self, isolated_uploads):
        jpeg_bytes = _make_image_bytes("JPEG")
        expected_sha = hashlib.sha256(jpeg_bytes).hexdigest()
        conn = MagicMock()
        with (
            patch("api.v1.services.ingestion_service.ingestion_repository.get_sample_sampling_point_id", return_value=6),
            patch("api.v1.services.ingestion_service.ingestion_repository.insert_lab_experiment", return_value=7),
            patch("api.v1.services.ingestion_service.ingestion_repository.find_or_create_analysis_series", return_value=22),
            patch("api.v1.services.ingestion_service.ingestion_repository.get_sample_collection_time", return_value=ingestion_service.parse_utc_datetime("2026-01-01T00:00:00Z")),
            patch("api.v1.services.ingestion_service.ingestion_repository.insert_lab_analysis", return_value=30),
            patch("api.v1.services.ingestion_service.value_repository.insert_lab_image_value", return_value=101),
        ):
            res = ingestion_service.ingest_lab_image(
                conn,
                name="LabRun",
                experiment_datetime="2026-01-01T00:00:00Z",
                sample_id=1,
                parameter_id=16,
                sampling_point_id=6,
                unit_id=11,
                series_name="floc",
                campaign_id=None,
                description=None,
                created_by_person_id=None,
                laboratory_id=None,
                analyst_person_id=None,
                procedure_id=None,
                quality_code=None,
                notes=None,
                images=[(None, jpeg_bytes)],
            )

        assert res["storage_paths"][0].endswith(".jpg")
        assert res["sha256_digests"] == [expected_sha]
        assert (isolated_uploads / res["storage_paths"][0]).is_file()


# ---------------------------------------------------------------------------
# 4. Path confinement & traversal rejection (400)
# ---------------------------------------------------------------------------


class TestPathTraversalRejection:
    @pytest.mark.parametrize(
        "bad_path",
        [
            "../../etc/passwd",
            "../outside.png",
            "sampling_points/../../etc/passwd",
            "/etc/passwd",
            "//etc/passwd",
            "C:\\Windows\\win.ini",
            "bad\x00path.png",
            "",
            ".",
        ],
    )
    def test_resolve_safe_upload_path_rejects_unsafe_paths(self, tmp_path, bad_path):
        base = tmp_path / "uploads"
        base.mkdir()
        with pytest.raises(BadRequestError):
            image_storage.resolve_safe_upload_path(base, bad_path)

    def test_resolve_safe_upload_path_rejects_symlink_escape(self, tmp_path):
        base = tmp_path / "uploads"
        base.mkdir()
        outside = tmp_path / "secret.txt"
        outside.write_text("secret", encoding="utf-8")
        link = base / "escape.png"
        link.symlink_to(outside)

        with pytest.raises(BadRequestError):
            image_storage.resolve_safe_upload_path(base, "escape.png")

    @pytest.mark.parametrize("bad_path", ["../../etc/passwd", "/etc/passwd"])
    def test_site_picture_get_and_delete_reject_traversal_with_400(
        self, client, isolated_uploads, bad_path
    ):
        conn = _conn_with_site_owner(1)
        app.dependency_overrides[get_db] = lambda: conn
        try:
            with patch(
                "api.v1.endpoints.sites.site_repository.get_sampling_locations_for_site",
                return_value=[{"id": 5, "picture_path": bad_path}],
            ):
                resp_get = client.get("/api/v1/sites/10/sampling-locations/5/picture")
                resp_del = client.delete("/api/v1/sites/10/sampling-locations/5/picture")
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp_get.status_code == 400
        assert resp_del.status_code == 400

    @pytest.mark.parametrize("bad_path", ["../../etc/passwd", "/etc/passwd"])
    def test_timeseries_image_file_rejects_traversal_with_400(
        self, client, isolated_uploads, bad_path
    ):
        conn = MagicMock()
        app.dependency_overrides[get_db] = lambda: conn
        try:
            with patch(
                "api.v1.endpoints.timeseries.value_repository.get_image_metadata",
                return_value={"storage_path": bad_path, "image_format": "PNG"},
            ):
                resp = client.get("/api/v1/timeseries/images/1/file")
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 400


# ---------------------------------------------------------------------------
# 5. Download response security headers (nosniff + safe Content-Type)
# ---------------------------------------------------------------------------


class TestDownloadSecurityHeaders:
    def test_site_picture_download_sets_nosniff_and_safe_content_type(
        self, client, isolated_uploads
    ):
        png_bytes = _make_image_bytes("PNG")
        pic_dir = isolated_uploads / "sampling_points"
        pic_dir.mkdir(parents=True, exist_ok=True)
        (pic_dir / "5_test.png").write_bytes(png_bytes)

        conn = MagicMock()
        app.dependency_overrides[get_db] = lambda: conn
        try:
            with patch(
                "api.v1.endpoints.sites.site_repository.get_sampling_locations_for_site",
                return_value=[{"id": 5, "picture_path": "sampling_points/5_test.png"}],
            ):
                resp = client.get("/api/v1/sites/10/sampling-locations/5/picture")
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp.status_code == 200
        assert resp.headers.get("x-content-type-options") == "nosniff"
        assert resp.headers.get("content-type") == "image/png"

    def test_timeseries_image_download_sets_nosniff_and_never_serves_html_or_svg(
        self, client, isolated_uploads
    ):
        png_bytes = _make_image_bytes("PNG")
        img_dir = isolated_uploads / "images" / "42"
        img_dir.mkdir(parents=True, exist_ok=True)
        (img_dir / "sample.png").write_bytes(png_bytes)

        conn = MagicMock()
        app.dependency_overrides[get_db] = lambda: conn
        try:
            with patch(
                "api.v1.endpoints.timeseries.value_repository.get_image_metadata",
                return_value={"storage_path": "images/42/sample.png", "image_format": "PNG"},
            ):
                resp_ok = client.get("/api/v1/timeseries/images/1/file")

            with patch(
                "api.v1.endpoints.timeseries.value_repository.get_image_metadata",
                return_value={"storage_path": "images/42/sample.png", "image_format": "SVG"},
            ):
                resp_svg = client.get("/api/v1/timeseries/images/1/file")

            with patch(
                "api.v1.endpoints.timeseries.value_repository.get_image_thumbnail",
                return_value=b"thumb",
            ):
                resp_thumb = client.get("/api/v1/timeseries/images/1/thumbnail")
        finally:
            app.dependency_overrides.pop(get_db, None)

        assert resp_ok.status_code == 200
        assert resp_ok.headers.get("x-content-type-options") == "nosniff"
        assert resp_ok.headers.get("content-type") == "image/png"

        assert resp_svg.status_code == 200
        assert resp_svg.headers.get("x-content-type-options") == "nosniff"
        assert resp_svg.headers.get("content-type") == "application/octet-stream"

        assert resp_thumb.status_code == 200
        assert resp_thumb.headers.get("x-content-type-options") == "nosniff"


# ---------------------------------------------------------------------------
# 6. _site_owner enforcement on sampling-point picture POST / DELETE
# ---------------------------------------------------------------------------


class TestSiteOwnerOnSamplingPointPicture:
    def test_non_owner_member_rejected_with_403_on_post_and_delete(
        self, client, isolated_uploads
    ):
        png_bytes = _make_image_bytes("PNG")
        app.dependency_overrides[get_current_user] = lambda: _principal("member", user_id=1)
        app.dependency_overrides[get_db] = lambda: _conn_with_site_owner(2)
        try:
            resp_post = client.post(
                "/api/v1/sites/10/sampling-locations/5/picture",
                files={"picture": ("p.png", io.BytesIO(png_bytes), "image/png")},
            )
            resp_del = client.delete("/api/v1/sites/10/sampling-locations/5/picture")
        finally:
            app.dependency_overrides.pop(get_current_user, None)
            app.dependency_overrides.pop(get_db, None)

        assert resp_post.status_code == 403
        assert resp_del.status_code == 403

    def test_owner_and_admin_can_post_and_delete_picture(
        self, client, isolated_uploads
    ):
        png_bytes = _make_image_bytes("PNG")
        expected_sha = hashlib.sha256(png_bytes).hexdigest()

        for principal, owner_id in [
            (_principal("member", user_id=1), 1),
            (_principal("admin", user_id=99), 2),
        ]:
            app.dependency_overrides[get_current_user] = lambda p=principal: p
            app.dependency_overrides[get_db] = lambda oid=owner_id: _conn_with_site_owner(oid)
            try:
                with (
                    patch(
                        "api.v1.endpoints.sites.site_repository.get_sampling_locations_for_site",
                        return_value=[{"id": 5, "picture_path": None}],
                    ),
                    patch(
                        "api.v1.endpoints.sites.site_repository.update_sampling_location_picture"
                    ),
                ):
                    resp_post = client.post(
                        "/api/v1/sites/10/sampling-locations/5/picture",
                        files={"picture": ("wrong.jpg", io.BytesIO(png_bytes), "image/jpeg")},
                    )

                assert resp_post.status_code == 200
                pic_path = resp_post.json()["picture_path"]
                assert pic_path.endswith(".png")
                assert resp_post.json()["sha256"] == expected_sha
                assert (isolated_uploads / pic_path).is_file()

                with (
                    patch(
                        "api.v1.endpoints.sites.site_repository.get_sampling_locations_for_site",
                        return_value=[{"id": 5, "picture_path": pic_path}],
                    ),
                    patch(
                        "api.v1.endpoints.sites.site_repository.update_sampling_location_picture"
                    ),
                ):
                    resp_del = client.delete("/api/v1/sites/10/sampling-locations/5/picture")

                assert resp_del.status_code == 204
                assert not (isolated_uploads / pic_path).exists()
            finally:
                app.dependency_overrides.pop(get_current_user, None)
                app.dependency_overrides.pop(get_db, None)
