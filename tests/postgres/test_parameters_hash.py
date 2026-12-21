"""ProcessingStep.MethodParametersHash is the hash the application computes, as on SQL Server."""

from __future__ import annotations

import uuid
from datetime import datetime

from api.v1.repositories.reconstruction_repository import parameters_hash


def test_stored_hash_is_sha256_of_utf8_parameters(pg_app, pg_owner):
    org_id = pg_owner.execute(
        'INSERT INTO "dbo"."Organization" ("Name") VALUES (%s) RETURNING "Organization_ID"',
        (f"pg-hash-{uuid.uuid4().hex[:8]}",),
    ).fetchone()[0]
    parameters = '{"unit": "µg/L", "label": "Ω-é 漢 😀"}'
    conn = pg_app(org_id)
    stored = conn.execute(
        'INSERT INTO "dbo"."ProcessingStep" ("Name", "MethodParameters", "ExecutedDateTime") '
        'VALUES (%s, %s, %s) RETURNING "MethodParametersHash"',
        ("step", parameters, datetime(2026, 1, 1)),
    ).fetchone()[0]
    conn.rollback()
    assert bytes(stored) == parameters_hash(parameters)
