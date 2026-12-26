"""The statements a bulk scalar ingest sends to the database."""

from __future__ import annotations

from datetime import datetime, timezone

from api.v1.repositories import value_repository
from tests.fake_db import fake_connection


def test_the_stage_is_indexed_on_its_timestamp_before_anything_joins_it() -> None:
    conn = fake_connection()
    value_repository.insert_scalar_values(
        conn, 7, [{"timestamp": datetime(2026, 5, 4, tzinfo=timezone.utc), "value": 1.0}]
    )
    sent = [" ".join(call.args[0].split()) for call in conn.cursor.return_value.execute.call_args_list]
    indexed = next(i for i, sql in enumerate(sent) if sql.startswith("CREATE INDEX") and sql.endswith("([ts])"))
    first_read = next(i for i, sql in enumerate(sent) if "[dbo].[Observation]" in sql)
    assert indexed < first_read
