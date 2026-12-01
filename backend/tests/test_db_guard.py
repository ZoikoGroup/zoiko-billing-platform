"""The test-suite database guard: only local databases are allowed."""

import pytest

from tests._db_guard import describe, is_local_database_url, require_local_database


@pytest.mark.parametrize("url", [
    "", None, "sqlite:///:memory:", "sqlite:///./x.sqlite3", "sqlite+pysqlite:////tmp/x.db",
    "postgresql://ci:ci@localhost:5432/ci?sslmode=disable", "postgresql+psycopg://u:p@127.0.0.1/db",
    "postgresql://u:p@[::1]:5432/db",
])
def test_local_databases_are_allowed(url):
    assert is_local_database_url(url) is True


@pytest.mark.parametrize("url", [
    "postgresql://u:secret@35.228.244.13:5432/zoikobilling",
    "postgresql+psycopg://u:p@db.example.com/prod",
    "postgresql://u:p@ep-cool-123.neon.tech/neondb",
    "postgresql://u:p@10.0.0.5:5432/db",              # private network is still not "this machine"
    "postgresql://u:p@localhost.evil.com/db",
])
def test_remote_databases_are_refused(url):
    assert is_local_database_url(url) is False
    with pytest.raises(BaseException) as exc:           # pytest.exit raises Exit
        require_local_database(url)
    assert "Refusing to run the test suite" in str(exc.value)


def test_description_never_contains_credentials():
    text = describe("postgresql://admin:Sup3rSecret@35.228.244.13:5432/zoikobilling")
    assert "Sup3rSecret" not in text and "admin" not in text
    assert text == "postgresql://35.228.244.13:5432/zoikobilling"
