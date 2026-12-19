"""The application's database role reads and writes rows but cannot change the schema or its security."""

from __future__ import annotations

import pytest

from api.dialect import DatabaseError


@pytest.fixture
def as_app_role(db):
    """``db`` acting as a database user whose only membership is ``dateaubase_app``."""
    db.execute("CREATE USER [app_role_probe] WITHOUT LOGIN")
    db.execute("ALTER ROLE [dateaubase_app] ADD MEMBER [app_role_probe]")
    db.commit()
    db.execute("EXECUTE AS USER = N'app_role_probe'")
    yield db
    db.rollback()
    db.execute("REVERT")
    db.execute("DROP USER [app_role_probe]")
    db.commit()


def test_reads_and_writes_the_rows_of_its_organization(as_app_role) -> None:
    as_app_role.execute("INSERT INTO dbo.Site (Name) VALUES (N'Probe site')")
    names = {r[0] for r in as_app_role.execute("SELECT Name FROM dbo.Site").fetchall()}
    assert names == {"Site", "Probe site"}


@pytest.mark.parametrize(
    "statement",
    [
        "ALTER SECURITY POLICY rls.OrgPolicy WITH (STATE = OFF)",
        "ALTER TABLE dbo.Site ADD Probe int NULL",
        "DROP TABLE dbo.Site",
        "CREATE TABLE dbo.Probe (Id int)",
    ],
)
def test_cannot_change_the_schema_or_turn_security_off(as_app_role, statement: str) -> None:
    with pytest.raises(DatabaseError):
        as_app_role.execute(statement)
