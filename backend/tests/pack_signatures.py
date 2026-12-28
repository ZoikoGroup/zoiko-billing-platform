"""Test helper: sign every fixture of a rule-pack version, as the Tax Lead must before Approve (28 Dec 2026, item 36).

It goes through the real signing code, so a fixture whose result differs from the expected values still can't be signed.
The one exception is a pack class defined in a test (a stand-in "version 3"): the committed fixtures were not written for
it, so its comparison is taken as agreeing."""
from contextlib import nullcontext
from unittest.mock import patch

from app.modules.tax import rule_pack_review as rpr


def sign_all_fixtures(db, row, publisher):
    cls = rpr._pack_code(row)
    stand_in = cls is not None and not cls.__module__.startswith("app.")
    done = rpr.counting_decisions(db, row)
    with patch.object(rpr, "_same", return_value=True) if stand_in else nullcontext():
        for f in rpr.signable_fixtures(row):
            if f["fixture_id"] not in done:
                rpr.decide_fixture(db, actor=publisher, version_id=row.id, fixture_id=f["fixture_id"], decision="sign",
                                   reason="Checked in this test", actor_role="tax_publisher")
    return row
