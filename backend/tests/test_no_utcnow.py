"""datetime.utcnow() is deprecated from Python 3.12. The app uses app.core.time_utils.utc_now_naive(), which returns the
same naive UTC value. This keeps new code from bringing the call back (migrations are not checked)."""
import ast
import pathlib
from datetime import datetime, timezone

from app.core.time_utils import utc_now_naive

APP = pathlib.Path(__file__).resolve().parents[1] / "app"


def test_no_module_calls_or_references_datetime_utcnow():
    offenders = []
    for path in APP.rglob("*.py"):
        tree = ast.parse(path.read_bytes().decode("utf-8-sig"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "utcnow" and isinstance(node.value, ast.Name) \
                    and node.value.id in ("datetime", "_dt", "dt"):
                offenders.append(f"{path.relative_to(APP)}:{node.lineno}")
    assert not offenders, offenders


def test_utc_now_naive_is_naive_utc_and_current():
    before = datetime.now(timezone.utc).replace(tzinfo=None)
    value = utc_now_naive()
    after = datetime.now(timezone.utc).replace(tzinfo=None)
    assert value.tzinfo is None and before <= value <= after
    assert type(value) is datetime
