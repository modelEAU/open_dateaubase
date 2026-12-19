"""Multi-org tenancy checks for tenant-scoped unique constraints/indexes (DAT-04)."""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest

pyodbc = pytest.importorskip("pyodbc")

from api import database  # noqa: E402
from api.dialect import IntegrityViolation  # noqa: E402


@pytest.mark.tenancy
def test_two_orgs_can_insert_identical_standards_blanks_and_analysis_series(two_orgs) -> None:
    """Two distinct organizations do not collide on Sample or AnalysisSeries unique keys."""
    (org_a, _), (org_b, _) = two_orgs["a"], two_orgs["b"]
    tag = uuid.uuid4().hex[:8]
    lot = f"LOT-{tag}"
    cert_dt = datetime(2026, 1, 15, 0, 0, 0)
    blank_dt = datetime(2026, 1, 16, 0, 0, 0)

    created_samples: list[tuple[int, int]] = []
    created_series: list[tuple[int, int]] = []
    created_steps: list[tuple[int, int]] = []

    try:
        for org_id in (org_a, org_b):
            conn = database.get_connection(org_id)
            try:
                cur = conn.cursor()

                # Master standard (SampleKind_ID=3, SamplingPoint_ID IS NULL, same Identifier)
                std_id = cur.execute(
                    "INSERT INTO dbo.Sample "
                    "(SampleKind_ID, SamplingPoint_ID, Identifier, SampleDateTimeStart, Replicate) "
                    "OUTPUT INSERTED.Sample_ID VALUES (3, NULL, ?, ?, 1)",
                    lot,
                    cert_dt,
                ).fetchone()[0]
                created_samples.append((org_id, std_id))

                # Blank (SampleKind_ID=5, SamplingPoint_ID IS NULL, Identifier IS NULL)
                blank_id = cur.execute(
                    "INSERT INTO dbo.Sample "
                    "(SampleKind_ID, SamplingPoint_ID, Identifier, SampleDateTimeStart, Replicate) "
                    "OUTPUT INSERTED.Sample_ID VALUES (5, NULL, NULL, ?, 1)",
                    blank_dt,
                ).fetchone()[0]
                created_samples.append((org_id, blank_id))

                # Standards AnalysisSeries (SamplingPoint_ID IS NULL, Laboratory_ID IS NULL)
                stream_id = cur.execute(
                    "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (2)"
                ).fetchone()[0]
                cur.execute(
                    "INSERT INTO dbo.AnalysisSeries "
                    "(Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID, Laboratory_ID) "
                    "VALUES (?, ?, 1, NULL, 1, 1, NULL)",
                    stream_id,
                    f"TSS standards {tag}",
                )
                created_series.append((org_id, stream_id))

                # Reconstruction ProcessingStep (OperationKind_ID=8, identical recipe)
                step_id = cur.execute(
                    "INSERT INTO dbo.ProcessingStep "
                    "(Name, MethodName, OperationKind_ID, MethodParameters, ExecutedDateTime) "
                    "OUTPUT INSERTED.ProcessingStep_ID "
                    "VALUES (N'recon', N'undo_adjustments', 8, ?, '2026-01-01')",
                    f'{{"tag": "{tag}"}}',
                ).fetchone()[0]
                created_steps.append((org_id, step_id))

                conn.commit()
            finally:
                conn.close()

        assert len(created_samples) == 4
        assert len(created_series) == 2
        assert len(created_steps) == 2

        # Within a single org, uniqueness is still enforced.
        conn_a = database.get_connection(org_a)
        try:
            cur_a = conn_a.cursor()
            with pytest.raises(IntegrityViolation, match="UQ_Sample_MasterStandardLot"):
                cur_a.execute(
                    "INSERT INTO dbo.Sample "
                    "(SampleKind_ID, SamplingPoint_ID, Identifier, SampleDateTimeStart, Replicate) "
                    "VALUES (3, NULL, ?, ?, 2)",
                    lot,
                    cert_dt,
                )
            conn_a.rollback()

            with pytest.raises(IntegrityViolation, match="UQ_Sample_Identity"):
                cur_a.execute(
                    "INSERT INTO dbo.Sample "
                    "(SampleKind_ID, SamplingPoint_ID, Identifier, SampleDateTimeStart, Replicate) "
                    "VALUES (5, NULL, NULL, ?, 1)",
                    blank_dt,
                )
            conn_a.rollback()

            dup_stream = cur_a.execute(
                "INSERT INTO dbo.Stream (StreamKind_ID) OUTPUT INSERTED.Stream_ID VALUES (2)"
            ).fetchone()[0]
            with pytest.raises(IntegrityViolation, match="UQ_AnalysisSeries_Identity"):
                cur_a.execute(
                    "INSERT INTO dbo.AnalysisSeries "
                    "(Stream_ID, Name, Parameter_ID, SamplingPoint_ID, ValueKind_ID, Unit_ID, Laboratory_ID) "
                    "VALUES (?, ?, 1, NULL, 1, 1, NULL)",
                    dup_stream,
                    f"TSS standards dup {tag}",
                )
            conn_a.rollback()
        finally:
            conn_a.close()
    finally:
        for org_id, stream_id in created_series:
            conn = database.get_connection(org_id)
            try:
                cur = conn.cursor()
                cur.execute("DELETE FROM dbo.AnalysisSeries WHERE Stream_ID = ?", stream_id)
                cur.execute("DELETE FROM dbo.Stream WHERE Stream_ID = ?", stream_id)
                conn.commit()
            finally:
                conn.close()
        for org_id, sample_id in created_samples:
            conn = database.get_connection(org_id)
            try:
                conn.cursor().execute("DELETE FROM dbo.Sample WHERE Sample_ID = ?", sample_id)
                conn.commit()
            finally:
                conn.close()
        for org_id, step_id in created_steps:
            conn = database.get_connection(org_id)
            try:
                conn.cursor().execute(
                    "DELETE FROM dbo.ProcessingStep WHERE ProcessingStep_ID = ?", step_id
                )
                conn.commit()
            finally:
                conn.close()
