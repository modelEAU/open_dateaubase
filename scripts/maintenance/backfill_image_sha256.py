#!/usr/bin/env python3
"""Fill ValueImage.ImageSha256 for images stored before the digest was recorded.

The digest is computed from the stored file under the API's upload base
directory (``settings.upload_base_dir``), the same root the API serves images
from. Run it on the host that holds the uploads.

Default mode reports what would be written and changes nothing. ``--apply``
writes the digests, one organization at a time.

Rows left without a digest are listed and make the script exit with code 1:
  - the stored file is missing;
  - a lab image whose bytes are already recorded for the same sample in the
    same analysis series (UQ_ValueImage_LabImage). That is a duplicate
    measurement and has to be resolved by hand.

Usage:
    uv run python scripts/maintenance/backfill_image_sha256.py
    uv run python scripts/maintenance/backfill_image_sha256.py --apply
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


@dataclass
class BackfillReport:
    """Outcome of one backfill run across the scanned organizations."""

    hashed: int = 0
    missing_files: list[dict] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)

    @property
    def unresolved(self) -> int:
        return len(self.missing_files) + len(self.duplicates)


def _org_ids(cursor, org_id: int | None) -> list[int]:
    if org_id is not None:
        return [org_id]
    cursor.execute("SELECT [Organization_ID] FROM [dbo].[Organization] ORDER BY [Organization_ID]")
    return [int(r[0]) for r in cursor.fetchall()]


def backfill_image_sha256(
    conn, upload_base_dir: Path, *, apply: bool, org_id: int | None = None
) -> BackfillReport:
    """Compute and (with ``apply``) store the digest of every image that lacks one."""
    report = BackfillReport()
    cursor = conn.cursor()
    for oid in _org_ids(cursor, org_id):
        cursor.execute("EXEC sp_set_session_context N'OrgId', ?", oid)
        cursor.execute(
            """
            SELECT [Observation_ID], [StoragePath], [AnalysisSeries_ID], [Sample_ID]
            FROM [dbo].[ValueImage]
            WHERE [ImageSha256] IS NULL
            ORDER BY [Observation_ID]
            """
        )
        rows = cursor.fetchall()
        claimed: dict[tuple[int, int, bytes], int] = {}
        for obs_id, storage_path, series_id, sample_id in rows:
            path = upload_base_dir / storage_path
            if not path.is_file():
                report.missing_files.append({"org_id": oid, "observation_id": obs_id, "path": str(path)})
                continue
            digest = hashlib.sha256(path.read_bytes()).digest()
            if series_id is not None:
                key = (series_id, sample_id, digest)
                cursor.execute(
                    """
                    SELECT TOP 1 [Observation_ID] FROM [dbo].[ValueImage]
                    WHERE [AnalysisSeries_ID] = ? AND [Sample_ID] = ? AND [ImageSha256] = ?
                    """,
                    series_id,
                    sample_id,
                    digest,
                )
                existing = cursor.fetchone()
                first = existing[0] if existing else claimed.get(key)
                if first is not None:
                    report.duplicates.append(
                        {"org_id": oid, "observation_id": obs_id, "duplicate_of": first}
                    )
                    continue
                claimed[key] = obs_id
            if apply:
                cursor.execute(
                    "UPDATE [dbo].[ValueImage] SET [ImageSha256] = ? WHERE [Observation_ID] = ?",
                    digest,
                    obs_id,
                )
            report.hashed += 1
        if apply:
            conn.commit()
    return report


def _print_report(report: BackfillReport, *, apply: bool) -> None:
    verb = "Stored" if apply else "Would store"
    print(f"{verb} {report.hashed} digest(s).")
    for row in report.missing_files:
        print(f"  missing file: org {row['org_id']} observation {row['observation_id']}: {row['path']}")
    for row in report.duplicates:
        print(
            f"  duplicate lab image: org {row['org_id']} observation {row['observation_id']} "
            f"has the same bytes as observation {row['duplicate_of']}"
        )
    if report.unresolved:
        print(f"{report.unresolved} image(s) left without a digest.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill ValueImage.ImageSha256 from the stored files.")
    parser.add_argument("--apply", action="store_true", help="Write the digests (default: report only).")
    parser.add_argument("--org-id", type=int, default=None, help="Backfill a single OrgId.")
    parser.add_argument("--database", default=None, help="Override target database name from settings.")
    parser.add_argument(
        "--upload-base-dir",
        type=Path,
        default=None,
        help="Root the StoragePath values are relative to (default: the API's upload_base_dir).",
    )
    args = parser.parse_args(argv)

    import pyodbc

    from api.config import settings
    from api.database import _build_odbc_str

    odbc_str = _build_odbc_str()
    if args.database:
        odbc_str = re.sub(r"DATABASE=[^;]*;", f"DATABASE={args.database};", odbc_str)
    upload_base_dir = args.upload_base_dir or Path(settings.upload_base_dir)

    conn = pyodbc.connect(odbc_str, autocommit=False)
    try:
        report = backfill_image_sha256(conn, upload_base_dir, apply=args.apply, org_id=args.org_id)
        _print_report(report, apply=args.apply)
        return 1 if report.unresolved else 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
