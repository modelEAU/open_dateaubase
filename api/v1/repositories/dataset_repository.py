"""Data access for Dataset, its channels and its shares.

Row-level security shows a session its own datasets plus those shared with
its organization; ``shared_by`` tells the two apart.
"""

from __future__ import annotations

from api.dialect import Connection
from open_dateaubase.datetime_utils import to_utc_naive

_COLUMNS = {
    "name": "Name",
    "description": "Description",
    "purpose": "Purpose",
    "start_datetime": "StartDateTime",
    "end_datetime": "EndDateTime",
}


def _ids(csv: str | None) -> list[int]:
    return sorted(int(x) for x in csv.split(",")) if csv else []


def list_datasets(conn: Connection, org_id: int, dataset_id: int | None = None) -> list[dict]:
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT d.[Dataset_ID], d.[Name], d.[Description], d.[Purpose],
               d.[StartDateTime], d.[EndDateTime], d.[OwnerAccount_ID],
               CASE WHEN d.[OrgId] <> ? THEN o.[Name] END,
               (SELECT STRING_AGG(CAST(dc.[Channel_ID] AS varchar(12)), ',')
                FROM dbo.[DatasetChannel] dc WHERE dc.[Dataset_ID] = d.[Dataset_ID]),
               (SELECT STRING_AGG(CAST(s.[Organization_ID] AS varchar(12)), ',')
                FROM dbo.[DatasetShare] s WHERE s.[Dataset_ID] = d.[Dataset_ID])
        FROM dbo.[Dataset] d
        JOIN dbo.[Organization] o ON o.[Organization_ID] = d.[OrgId]
        WHERE CAST(? AS int) IS NULL OR d.[Dataset_ID] = ?
        ORDER BY d.[Dataset_ID]
        """,
        org_id,
        dataset_id,
        dataset_id,
    )
    rows = cursor.fetchall()
    cursor.close()
    return [
        {
            "dataset_id": r[0],
            "name": r[1],
            "description": r[2],
            "purpose": r[3],
            "start_datetime": r[4],
            "end_datetime": r[5],
            "owner_user_id": r[6],
            "shared_by": r[7],
            "channel_ids": _ids(r[8]),
            "shared_with": _ids(r[9]),
        }
        for r in rows
    ]


def get_dataset(conn: Connection, org_id: int, dataset_id: int) -> dict | None:
    found = list_datasets(conn, org_id, dataset_id)
    return found[0] if found else None


def _set_channels(cursor, dataset_id: int, channel_ids: list[int]) -> None:
    cursor.execute("DELETE FROM dbo.[DatasetChannel] WHERE [Dataset_ID] = ?", dataset_id)
    for channel_id in set(channel_ids):
        cursor.execute(
            "INSERT INTO dbo.[DatasetChannel] ([Dataset_ID], [Channel_ID]) VALUES (?, ?)", dataset_id, channel_id
        )


def create_dataset(conn: Connection, data: dict) -> int:
    cursor = conn.cursor()
    values = {
        col: to_utc_naive(data.get(k)) if k in ("start_datetime", "end_datetime") else data.get(k)
        for k, col in _COLUMNS.items()
    }
    dataset_id = cursor.insert("Dataset", values, returning=["Dataset_ID"]).fetchone()[0]
    _set_channels(cursor, dataset_id, data.get("channel_ids") or [])
    cursor.close()
    return dataset_id


def patch_dataset(conn: Connection, dataset_id: int, data: dict) -> None:
    cursor = conn.cursor()
    fields = [k for k in _COLUMNS if k in data]
    if fields:
        vals = [
            to_utc_naive(data[k]) if k in ("start_datetime", "end_datetime") else data[k]
            for k in fields
        ]
        cursor.execute(
            f"UPDATE dbo.[Dataset] SET {', '.join(f'[{_COLUMNS[k]}] = ?' for k in fields)} WHERE [Dataset_ID] = ?",
            *vals,
            dataset_id,
        )
    if "channel_ids" in data:
        _set_channels(cursor, dataset_id, data["channel_ids"])
    cursor.close()


def _foreign_streams(conn: Connection, org_id: int, stream_ids: list[int], subtype: str) -> list[int]:
    """The ids in ``stream_ids`` that are not ``subtype`` streams of ``org_id``."""
    if not stream_ids:
        return []
    cursor = conn.cursor()
    marks = ", ".join("?" * len(stream_ids))
    owned = {
        r[0]
        for r in cursor.execute(
            f"SELECT [Stream_ID] FROM dbo.[{subtype}] WHERE [OrgId] = ? AND [Stream_ID] IN ({marks})",
            org_id,
            *stream_ids,
        ).fetchall()
    }
    cursor.close()
    return sorted(set(stream_ids) - owned)


def foreign_channels(conn: Connection, org_id: int, channel_ids: list[int]) -> list[int]:
    """The ids in ``channel_ids`` that are not channels of ``org_id``."""
    return _foreign_streams(conn, org_id, channel_ids, "Channel")


def foreign_lab_series(conn: Connection, org_id: int, series_ids: list[int]) -> list[int]:
    """The ids in ``series_ids`` that are not lab series of ``org_id``."""
    return _foreign_streams(conn, org_id, series_ids, "AnalysisSeries")


def org_exists(conn: Connection, org_id: int) -> bool:
    cursor = conn.cursor()
    row = cursor.execute("SELECT 1 FROM dbo.[Organization] WHERE [Organization_ID] = ?", org_id).fetchone()
    cursor.close()
    return row is not None


def share(conn: Connection, dataset_id: int, org_id: int) -> None:
    """Grant the dataset to ``org_id``; sharing twice is a no-op."""
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO dbo.[DatasetShare] ([Dataset_ID], [Organization_ID])
        SELECT ?, ? WHERE NOT EXISTS (
            SELECT 1 FROM dbo.[DatasetShare] WHERE [Dataset_ID] = ? AND [Organization_ID] = ?)
        """,
        dataset_id,
        org_id,
        dataset_id,
        org_id,
    )
    cursor.close()


def unshare(conn: Connection, dataset_id: int, org_id: int) -> bool:
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM dbo.[DatasetShare] WHERE [Dataset_ID] = ? AND [Organization_ID] = ?", dataset_id, org_id
    )
    removed = cursor.rowcount > 0
    cursor.close()
    return removed
