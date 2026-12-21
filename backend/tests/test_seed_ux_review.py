"""The UX-review seed must refuse every non-local database before it writes anything."""
import pytest

from scripts.seed_local_demo import NotLocalDatabase, assert_local_database_url


@pytest.mark.parametrize("url", ["postgresql://u:p@db.example.com:5432/app", "postgresql://u:p@10.0.0.5/app", "mysql://x@localhost/db"])
def test_refuses_a_non_local_database(url):
    with pytest.raises(NotLocalDatabase):
        assert_local_database_url(url)


def test_accepts_local_sqlite_and_localhost_postgres():
    assert assert_local_database_url("sqlite:///./x.sqlite3")
    assert assert_local_database_url("postgresql://u:p@localhost:5432/app")
