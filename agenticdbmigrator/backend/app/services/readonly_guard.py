"""Read-only fail-closed guard (Epic 13 Story 13.5).

Proves the scan login cannot write by querying HAS_PERMS_BY_NAME against
the target SQL Server database before a single schema row is read.

Returns a ReadOnlyAudit record on success; raises ReadOnlyViolationError
(listing the offending permission names) so the caller can surface a clear
message to the prospect and abort the scan.

Non-MSSQL connection strings (SQLite in tests) bypass the check and return
a trivially-verified audit — the guard is only meaningful against SQL Server.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from functools import partial

from loguru import logger
from sqlalchemy import create_engine, text

from app.models.schemas import ReadOnlyAudit
from app.services.connection_config import get_sqlserver_connect_args

# DML + DDL write permissions checked against the target database.
# We probe at DATABASE scope (not per-object) because a login with database-
# level INSERT can write to *any* table, which is sufficient grounds to abort.
_WRITE_PERMS: list[str] = [
    "INSERT",
    "UPDATE",
    "DELETE",
    "CREATE TABLE",
    "ALTER ANY TABLE",
]


class ReadOnlyViolationError(RuntimeError):
    """Raised when the scan login holds write capability.

    Attributes:
        write_perms_found: The permission names that returned 1.
        login: The SQL Server login name reported by SUSER_SNAME().
    """
    def __init__(self, write_perms_found: list[str], login: str) -> None:
        self.write_perms_found = write_perms_found
        self.login = login
        super().__init__(
            f"Read-only guard failed: login '{login}' has write permission(s): "
            f"{', '.join(write_perms_found)}. "
            "Provision a login with VIEW DEFINITION + SELECT on catalog views only "
            "(see the 'Minimum required grants' section in the report)."
        )


def _check_sync(connection_url: str) -> ReadOnlyAudit:
    """Synchronous permission probe — runs inside a thread-pool executor.

    Opens a short-lived engine, executes a single SELECT that evaluates
    HAS_PERMS_BY_NAME for each write permission, then disposes the engine.
    """
    if not connection_url.startswith("mssql"):
        # SQLite (tests) and other non-SQL-Server dialects are treated as
        # trivially read-only — the guard is only meaningful on SQL Server.
        return ReadOnlyAudit(
            verified=True,
            checked_at=datetime.now(UTC).isoformat(),
            login="(non-mssql)",
            database="(non-mssql)",
            permissions_checked=[],
            method="skipped (non-mssql)",
        )

    connect_args = get_sqlserver_connect_args()
    engine = create_engine(
        connection_url, pool_size=1, max_overflow=0, connect_args=connect_args
    )
    try:
        with engine.connect() as conn:
            # Single round-trip: evaluate every write permission and grab the
            # login name and database name in one query.
            checks_sql = ", ".join(
                f"HAS_PERMS_BY_NAME(DB_NAME(), 'DATABASE', '{p}') AS [{p}]"
                for p in _WRITE_PERMS
            )
            row = conn.execute(
                text(
                    f"SELECT {checks_sql}, "
                    "SUSER_SNAME() AS login_name, DB_NAME() AS db_name"
                )
            ).mappings().one()

        login = row["login_name"] or "(unknown)"
        database = row["db_name"] or "(unknown)"
        write_perms_found = [p for p in _WRITE_PERMS if row[p] == 1]

        if write_perms_found:
            logger.warning(
                "Read-only guard: login '{}' has write permission(s) {} on '{}' — scan rejected",
                login, write_perms_found, database,
            )
            raise ReadOnlyViolationError(write_perms_found, login)

        logger.info(
            "Read-only guard: login '{}' is confirmed read-only on '{}'", login, database
        )
        return ReadOnlyAudit(
            verified=True,
            checked_at=datetime.now(UTC).isoformat(),
            login=login,
            database=database,
            permissions_checked=list(_WRITE_PERMS),
        )
    finally:
        engine.dispose()


async def verify_readonly(connection_url: str) -> ReadOnlyAudit:
    """Async facade — runs `_check_sync` via the event loop's default executor.

    Raises:
        ReadOnlyViolationError: if the login has any write capability.
    """
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, partial(_check_sync, connection_url))
