"""app/core/time_utils.py
------------------------
One place for "now in UTC" as the code has always stored it.

`datetime.utcnow()` is deprecated from Python 3.12. It returns a NAIVE datetime holding UTC. `utc_now_naive()` returns
exactly the same value (same fields, tzinfo None) without the deprecation, so every column, comparison and
subtraction that worked with utcnow() works unchanged. Use `datetime.now(timezone.utc)` only where the surrounding code
already compares with aware values."""
from datetime import datetime, timezone


def utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)
