"""ODBC connection options for the SQL Server source, shared by every place that builds its URL.

An old source (SQL Server 2008 / 2008 R2) usually only speaks TLS 1.0, which ODBC Driver 18 refuses
(it encrypts by default and needs TLS 1.2). So the driver and the encryption switch are settings, and
when the chosen driver is not installed the newest installed one is used instead.
"""

_PREFERRED = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "ODBC Driver 13 for SQL Server",
    "ODBC Driver 11 for SQL Server",
)

# Database compatibility level -> the SQL Server release whose T-SQL it allows.
COMPATIBILITY_NAMES = {
    80: "2000", 90: "2005", 100: "2008", 110: "2012", 120: "2014", 130: "2016", 140: "2017", 150: "2019", 160: "2022",
}


def _installed() -> list[str]:
    try:
        import pyodbc

        return list(pyodbc.drivers())
    except Exception:
        return []


def pick_driver(configured: str = "") -> str:
    installed = _installed()
    if configured and configured in installed:
        return configured
    return next((d for d in _PREFERRED if d in installed), configured or _PREFERRED[0])


def odbc_query(driver: str = "", encrypt: bool = True) -> dict[str, str]:
    """The `driver` / `Encrypt` / `TrustServerCertificate` query parameters for a mssql+pyodbc URL."""
    return {
        "driver": pick_driver(driver),
        "Encrypt": "yes" if encrypt else "no",
        "TrustServerCertificate": "yes",
    }
