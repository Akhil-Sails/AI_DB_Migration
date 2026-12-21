import re
from pathlib import Path
from unittest.mock import patch

from app.services import sqlserver_odbc
from app.services.sqlserver_odbc import odbc_query

APP = Path(__file__).resolve().parents[2] / "app"

# T-SQL that a database at compatibility level 100 (SQL Server 2008) rejects, even on a newer engine.
_POST_2008 = re.compile(
    r"(?<![.\w])(?:\bOFFSET\b\s*[:@\w]+\s+ROWS|\bFETCH\s+NEXT\b|\bSTRING_AGG\s*\(|\bSTRING_SPLIT\s*\(|\bTRY_CONVERT\s*\(|\bTRY_CAST\s*\("
    r"|\bTRY_PARSE\s*\(|\bFORMAT\s*\(|\bCONCAT\s*\(|\bIIF\s*\(|\bOPENJSON\b|\bFOR\s+JSON\b|\bJSON_VALUE\s*\("
    r"|\b(LAG|LEAD)\s*\(|\bDATEFROMPARTS\s*\(|\bEOMONTH\s*\(|\bTHROW\b|\bNEXT\s+VALUE\s+FOR\b|\bsys\.sequences\b)",
    re.IGNORECASE,
)
# Modules that send SQL to the source database.
_SOURCE_SQL = [
    "services/schema_extractor.py", "services/migration_engine.py", "services/readonly_guard.py", "services/validator.py",
    "services/pg/copy_rows.py", "services/readiness_scan_pipeline.py", "services/code_insight/adapters/dotnet.py",
    "api/routes/connections.py",
]


def test_source_queries_use_only_sql_server_2008_syntax() -> None:
    bad = {f: m.group(0) for f in _SOURCE_SQL if (m := _POST_2008.search((APP / f).read_text(encoding="utf-8")))}
    assert not bad, f"post-2008 T-SQL in source-facing code: {bad}"


def test_odbc_query_falls_back_to_the_newest_installed_driver() -> None:
    with patch.object(sqlserver_odbc, "_installed", return_value=["ODBC Driver 17 for SQL Server", "SQL Server"]):
        assert odbc_query()["driver"] == "ODBC Driver 17 for SQL Server"
        assert odbc_query("ODBC Driver 13 for SQL Server")["driver"] == "ODBC Driver 17 for SQL Server"
        assert odbc_query("SQL Server")["driver"] == "SQL Server"  # an installed choice is honoured


def test_odbc_query_can_turn_encryption_off_for_an_old_server() -> None:
    with patch.object(sqlserver_odbc, "_installed", return_value=["ODBC Driver 18 for SQL Server"]):
        assert odbc_query(encrypt=True)["Encrypt"] == "yes"
        assert odbc_query(encrypt=False)["Encrypt"] == "no"
