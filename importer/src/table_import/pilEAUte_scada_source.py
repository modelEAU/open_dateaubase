from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib import parse

import pandas as pd
import sqlalchemy
from sqlalchemy import create_engine, text

from table_import.clock import Window, to_wall_clock, wall_clock_to_utc
from table_import.config import PilEAUteSCADAStructure, PilEAUteSCADAVariable
from table_import.tables import ValueTable

_DATETIME_COL = "DateAndTime"
_MILLITM_COL  = "Millitm"
_TAG_INDEX_COL = "TagIndex"
_VALUE_COL = "Val"
_TAG_TABLE = "TagTable"
_TAG_NAME_COL = "TagName"

# Wide enough to hold every row whose UTC instant is in the window, whichever
# way the clock changes make its wall-clock time read.
_QUERY_MARGIN = timedelta(hours=2)


def _build_scada_engine(structure: PilEAUteSCADAStructure) -> sqlalchemy.Engine:
    """Build a database engine — SQLite when sqlite_path is set, SQL Server otherwise.

    SQL Server connections use a raw ODBC connect string so that named instances
    (e.g. SERVER\\INSTANCE) are handled correctly without port-based resolution.
    """
    if structure.sqlite_path:
        return create_engine(f"sqlite:///{structure.sqlite_path}")
    with open(structure.credentials_path, encoding="utf-8") as f:
        username = f.readline().strip()
        password = f.readline().strip()
    odbc = (
        f"DRIVER={{{structure.odbc_driver}}};"
        f"SERVER={structure.server};"
        f"DATABASE={structure.database};"
        f"UID={username};"
        f"PWD={password};"
        f"Encrypt={'yes' if structure.encrypt else 'no'};"
        f"TrustServerCertificate={'yes' if structure.trust_server_certificate else 'no'};"
    )
    url = f"mssql+pyodbc:///?odbc_connect={parse.quote_plus(odbc)}"
    return create_engine(url, fast_executemany=True)


@dataclass
class PilEAUteSCADASource:
    structure: PilEAUteSCADAStructure
    variable: PilEAUteSCADAVariable
    engine: sqlalchemy.Engine  # shared across variables; injected at construction

    def _resolve_tag_index(self, tag: str) -> int:
        """Look up TagIndex from TagTable by TagName."""
        query = text(
            f"SELECT {_TAG_INDEX_COL} FROM {_TAG_TABLE} WHERE {_TAG_NAME_COL} = :tag"
        )
        with self.engine.connect() as conn:
            result = conn.execute(query, {"tag": tag}).scalar()
        if result is None:
            raise ValueError(
                f"Tag {tag!r} not found in {_TAG_TABLE}. "
                "Add the tag to the tag lookup table before importing."
            )
        return int(result)

    def get_values_since(self, window: Window) -> ValueTable:
        """
        Fetch the rows of this variable that lie in the window, with UTC timestamps.

        The source stores times in the SCADA timezone. The query is widened by
        ``_QUERY_MARGIN`` on each side, and the exact window is applied to the UTC
        instants once the times are converted.
        """
        tag_index = self._resolve_tag_index(self.variable.tag)
        zone = self.structure.timezone

        query = (
            f"SELECT {_DATETIME_COL}, {_MILLITM_COL}, {_VALUE_COL} "
            f"FROM {self.structure.float_table} "
            f"WHERE {_TAG_INDEX_COL} = :tag AND {_DATETIME_COL} > :cutoff"
        )
        params: dict = {
            "tag": tag_index,
            "cutoff": to_wall_clock(window.lower, zone) - _QUERY_MARGIN,
        }
        if window.end is not None:
            query += f" AND {_DATETIME_COL} < :end"
            params["end"] = to_wall_clock(window.end, zone) + _QUERY_MARGIN
        with self.engine.connect() as conn:
            result = conn.execute(text(query), params)
            rows = result.fetchall()
            col_names = list(result.keys())

        if not rows:
            return ValueTable(pd.DataFrame(columns=ValueTable.acceptable_columns))

        df = pd.DataFrame(rows, columns=col_names)
        wall = pd.to_datetime(df[_DATETIME_COL]) + pd.to_timedelta(df[_MILLITM_COL], unit="ms")
        df["Timestamp"] = wall_clock_to_utc(wall, zone, datetime.now(timezone.utc), window.after)
        df = df[window.select(df["Timestamp"])].copy()
        df["Value"] = pd.to_numeric(df[_VALUE_COL])
        df["QualityCode"] = None
        return ValueTable(df[["Timestamp", "Value", "QualityCode"]])
