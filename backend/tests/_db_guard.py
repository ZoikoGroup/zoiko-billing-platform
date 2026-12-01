"""Refuse to run the test suite against a non-local database.

Most tests use an in-memory SQLite database, but anything that opens
app.database.SessionLocal (or the app's engine) uses BILLING_DATABASE_URL --
which on a developer machine is whatever .env says. One old test file used to
commit users, organizations and conversations into a REMOTE database on every
run. This guard runs in tests/conftest.py before the app's engine exists and
stops the whole session unless the effective database is local: SQLite (any
file or memory) or a loopback host (localhost / 127.0.0.1 / ::1) -- which is
what CI's throwaway postgres service container is.

To run the suite locally against an untouched database, point it at a local
file for that run:

    bash:        BILLING_DATABASE_URL=sqlite:///./test_run.sqlite3 ENVIRONMENT=development pytest
    PowerShell:  $env:BILLING_DATABASE_URL="sqlite:///./test_run.sqlite3"; $env:ENVIRONMENT="development"; pytest
"""

from __future__ import annotations

from urllib.parse import urlparse

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]", ""}


def is_local_database_url(url: str | None) -> bool:
    """True for an empty URL (the app then falls back to a local SQLite file),
    any sqlite URL, and a postgres / other URL whose host is loopback."""
    value = (url or "").strip()
    if not value:
        return True
    parsed = urlparse(value)
    scheme = parsed.scheme.split("+")[0].lower()
    if scheme == "sqlite":
        return True
    return (parsed.hostname or "").lower() in LOCAL_HOSTS


def describe(url: str | None) -> str:
    """scheme://host:port/database, never the credentials."""
    parsed = urlparse((url or "").strip())
    host = parsed.hostname or "(none)"
    port = f":{parsed.port}" if parsed.port else ""
    return f"{parsed.scheme or '?'}://{host}{port}{parsed.path}"


def require_local_database(url: str | None) -> None:
    """Raise SystemExit-style via pytest.exit when `url` is not local."""
    if is_local_database_url(url):
        return
    import pytest

    pytest.exit(
        "Refusing to run the test suite: BILLING_DATABASE_URL points at a non-local database "
        f"({describe(url)}). Tests must never touch a shared or remote database.\n"
        "Run with a local one for this session, e.g.\n"
        "  bash:        BILLING_DATABASE_URL=sqlite:///./test_run.sqlite3 ENVIRONMENT=development pytest\n"
        '  PowerShell:  $env:BILLING_DATABASE_URL="sqlite:///./test_run.sqlite3"; $env:ENVIRONMENT="development"; pytest',
        returncode=4,
    )
