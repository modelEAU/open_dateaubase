#!/usr/bin/env python3
"""Read-only-by-default audit and explicit opt-in remediation for Channel/AnalysisSeries units.

Before migrating to schema v2.9.0 (which enforces composite foreign keys
FK_Channel_ParameterHasUnit and FK_AnalysisSeries_ParameterHasUnit), operators
should run this script in default read-only audit mode to detect:
  1. Non-image, non-status/alarm Channel rows with ``Unit_ID IS NULL``.
  2. Non-exempt Channel rows whose ``(Parameter_ID, Unit_ID)`` pair is missing
     from ``dbo.ParameterHasUnit``.
  3. Non-image AnalysisSeries rows whose ``(Parameter_ID, Unit_ID)`` pair is
     missing from ``dbo.ParameterHasUnit``.

Default mode executes SELECT queries only and never modifies any data.
Mutations require ``--apply`` together with explicit ``--map STREAM_ID=UNIT_ID``
and/or ``--allow-pair PARAMETER_ID:UNIT_ID`` arguments.

Usage:
    uv run python scripts/maintenance/audit_channel_units.py
    uv run python scripts/maintenance/audit_channel_units.py --strict
    uv run python scripts/maintenance/audit_channel_units.py --apply --allow-pair 9:2
    uv run python scripts/maintenance/audit_channel_units.py --apply --map 42=2
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


@dataclass
class AuditReport:
    """Findings collected across audited organizations."""

    null_unit_channels: list[dict] = field(default_factory=list)
    invalid_channel_pairs: list[dict] = field(default_factory=list)
    invalid_series_pairs: list[dict] = field(default_factory=list)

    @property
    def blocking_count(self) -> int:
        """Rows that will block the v2.9.0 ParameterHasUnit FK migration."""
        return len(self.invalid_channel_pairs) + len(self.invalid_series_pairs)

    @property
    def total_violations(self) -> int:
        return len(self.null_unit_channels) + self.blocking_count


def _org_ids_to_scan(cursor, org_id: int | None) -> list[int | None]:
    if org_id is not None:
        return [org_id]
    cursor.execute("SELECT [Organization_ID] FROM [dbo].[Organization] ORDER BY [Organization_ID]")
    rows: list[int | None] = [int(r[0]) for r in cursor.fetchall()]
    return rows or [None]


def audit_channel_units(conn, org_id: int | None = None) -> AuditReport:
    """Run read-only audit queries for unit integrity across one or all orgs."""
    report = AuditReport()
    cursor = conn.cursor()

    for oid in _org_ids_to_scan(cursor, org_id):
        if oid is not None:
            cursor.execute("EXEC sp_set_session_context N'OrgId', ?", oid)

        cursor.execute(
            """
            SELECT c.[OrgId], c.[Stream_ID], c.[TagName], c.[Parameter_ID],
                   p.[Parameter], c.[ChannelKind_ID], c.[ValueKind_ID]
            FROM [dbo].[Channel] c
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
            WHERE c.[Unit_ID] IS NULL
              AND c.[ValueKind_ID] <> 4
              AND c.[ChannelKind_ID] NOT IN (2, 3)
            ORDER BY c.[Stream_ID]
            """
        )
        for row in cursor.fetchall():
            report.null_unit_channels.append(
                {
                    "org_id": row[0],
                    "stream_id": row[1],
                    "tag_name": row[2],
                    "parameter_id": row[3],
                    "parameter": row[4],
                    "channel_kind_id": row[5],
                    "value_kind_id": row[6],
                }
            )

        cursor.execute(
            """
            SELECT c.[OrgId], c.[Stream_ID], c.[TagName], c.[Parameter_ID],
                   p.[Parameter], c.[Unit_ID], u.[Unit],
                   c.[ChannelKind_ID], c.[ValueKind_ID]
            FROM [dbo].[Channel] c
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = c.[Parameter_ID]
            LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = c.[Unit_ID]
            WHERE c.[ValueKind_ID] <> 4
              AND c.[ChannelKind_ID] NOT IN (2, 3)
              AND c.[Parameter_ID] IS NOT NULL
              AND c.[Unit_ID] IS NOT NULL
              AND NOT EXISTS (
                  SELECT 1 FROM [dbo].[ParameterHasUnit] phu
                  WHERE phu.[Parameter_ID] = c.[Parameter_ID]
                    AND phu.[Unit_ID] = c.[Unit_ID]
              )
            ORDER BY c.[Stream_ID]
            """
        )
        for row in cursor.fetchall():
            report.invalid_channel_pairs.append(
                {
                    "org_id": row[0],
                    "stream_id": row[1],
                    "tag_name": row[2],
                    "parameter_id": row[3],
                    "parameter": row[4],
                    "unit_id": row[5],
                    "unit": row[6],
                    "channel_kind_id": row[7],
                    "value_kind_id": row[8],
                }
            )

        cursor.execute(
            """
            SELECT a.[OrgId], a.[Stream_ID], a.[Name], a.[Parameter_ID],
                   p.[Parameter], a.[Unit_ID], u.[Unit], a.[ValueKind_ID]
            FROM [dbo].[AnalysisSeries] a
            LEFT JOIN [dbo].[Parameter] p ON p.[Parameter_ID] = a.[Parameter_ID]
            LEFT JOIN [dbo].[Unit] u ON u.[Unit_ID] = a.[Unit_ID]
            WHERE a.[ValueKind_ID] <> 4
              AND NOT EXISTS (
                  SELECT 1 FROM [dbo].[ParameterHasUnit] phu
                  WHERE phu.[Parameter_ID] = a.[Parameter_ID]
                    AND phu.[Unit_ID] = a.[Unit_ID]
              )
            ORDER BY a.[Stream_ID]
            """
        )
        for row in cursor.fetchall():
            report.invalid_series_pairs.append(
                {
                    "org_id": row[0],
                    "stream_id": row[1],
                    "name": row[2],
                    "parameter_id": row[3],
                    "parameter": row[4],
                    "unit_id": row[5],
                    "unit": row[6],
                    "value_kind_id": row[7],
                }
            )

    return report


def _parse_mapping(spec: str, sep: str) -> tuple[int, int]:
    parts = spec.split(sep)
    if len(parts) != 2 or not parts[0].strip().isdigit() or not parts[1].strip().isdigit():
        raise argparse.ArgumentTypeError(f"Expected <int>{sep}<int>, got {spec!r}")
    return int(parts[0].strip()), int(parts[1].strip())


def apply_remediations(
    conn,
    *,
    allow_pairs: list[tuple[int, int]],
    channel_maps: list[tuple[int, int]],
    org_id: int | None = None,
) -> tuple[int, int]:
    """Apply explicit ParameterHasUnit additions and Channel.Unit_ID updates."""
    cursor = conn.cursor()
    added_pairs = 0
    updated_channels = 0

    for parameter_id, unit_id in allow_pairs:
        cursor.execute(
            "IF NOT EXISTS ("
            "  SELECT 1 FROM [dbo].[ParameterHasUnit]"
            "  WHERE [Parameter_ID] = ? AND [Unit_ID] = ?"
            ") INSERT INTO [dbo].[ParameterHasUnit] ([Parameter_ID], [Unit_ID]) VALUES (?, ?)",
            parameter_id,
            unit_id,
            parameter_id,
            unit_id,
        )
        if cursor.rowcount > 0:
            added_pairs += 1

    if channel_maps:
        orgs = _org_ids_to_scan(cursor, org_id)
        for stream_id, unit_id in channel_maps:
            matched = False
            for oid in orgs:
                if oid is not None:
                    cursor.execute("EXEC sp_set_session_context N'OrgId', ?", oid)
                cursor.execute(
                    "UPDATE [dbo].[Channel] SET [Unit_ID] = ? WHERE [Stream_ID] = ?",
                    unit_id,
                    stream_id,
                )
                if cursor.rowcount > 0:
                    updated_channels += cursor.rowcount
                    matched = True
                    break
            if not matched:
                raise ValueError(f"Channel Stream_ID={stream_id} not found in scanned org(s).")

    conn.commit()
    return added_pairs, updated_channels


def _print_report(report: AuditReport) -> None:
    print(f"Channels with NULL Unit_ID (non-image, non-status/alarm): {len(report.null_unit_channels)}")
    for item in report.null_unit_channels:
        print(
            f"  [NULL Unit] OrgId={item['org_id']} Stream_ID={item['stream_id']} "
            f"Tag={item['tag_name']!r} Parameter={item['parameter']!r} (ID={item['parameter_id']})"
        )

    print(f"Channels violating ParameterHasUnit (blocks v2.9.0 FK): {len(report.invalid_channel_pairs)}")
    for item in report.invalid_channel_pairs:
        print(
            f"  [Channel FK] OrgId={item['org_id']} Stream_ID={item['stream_id']} "
            f"Tag={item['tag_name']!r} Parameter={item['parameter']!r} ({item['parameter_id']}) "
            f"Unit={item['unit']!r} ({item['unit_id']})"
        )

    print(f"AnalysisSeries violating ParameterHasUnit (blocks v2.9.0 FK): {len(report.invalid_series_pairs)}")
    for item in report.invalid_series_pairs:
        print(
            f"  [Series FK] OrgId={item['org_id']} Stream_ID={item['stream_id']} "
            f"Name={item['name']!r} Parameter={item['parameter']!r} ({item['parameter_id']}) "
            f"Unit={item['unit']!r} ({item['unit_id']})"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit (read-only by default) and optionally remediate Channel/AnalysisSeries unit integrity."
    )
    parser.add_argument("--org-id", type=int, default=None, help="Audit/remediate a single OrgId.")
    parser.add_argument("--database", default=None, help="Override target database name from settings.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 when any violations are detected in audit mode.",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply explicit remediations (--allow-pair and/or --map). Refuses to run without them.",
    )
    parser.add_argument(
        "--allow-pair",
        action="append",
        default=[],
        metavar="PARAM_ID:UNIT_ID",
        help="Insert (Parameter_ID, Unit_ID) into ParameterHasUnit (requires --apply).",
    )
    parser.add_argument(
        "--map",
        action="append",
        default=[],
        metavar="STREAM_ID=UNIT_ID",
        help="Set Channel.Unit_ID for a Stream_ID (requires --apply).",
    )
    args = parser.parse_args(argv)

    allow_pairs = [_parse_mapping(spec, ":") for spec in args.allow_pair]
    channel_maps = [_parse_mapping(spec, "=") for spec in args.map]

    if args.apply and not (allow_pairs or channel_maps):
        parser.error("--apply requires at least one --allow-pair or --map argument.")
    if not args.apply and (allow_pairs or channel_maps):
        parser.error("--allow-pair and --map require --apply.")

    import pyodbc
    from api.database import _build_odbc_str

    odbc_str = _build_odbc_str()
    if args.database:
        odbc_str = re.sub(r"DATABASE=[^;]*;", f"DATABASE={args.database};", odbc_str)

    conn = pyodbc.connect(odbc_str, autocommit=False)
    try:
        if args.apply:
            added, updated = apply_remediations(
                conn,
                allow_pairs=allow_pairs,
                channel_maps=channel_maps,
                org_id=args.org_id,
            )
            print(f"Applied: added {added} ParameterHasUnit pair(s), updated {updated} Channel row(s).")

        report = audit_channel_units(conn, org_id=args.org_id)
        _print_report(report)
        if args.strict and report.total_violations > 0:
            return 1
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
