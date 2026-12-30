"""Item 276 on a real PostgreSQL: the same tests as test_au_every_type.py, each in one transaction that is rolled back.

Runs only with TAX_PG_TEST_URL (a MIGRATED local database). Skipped with a reason when unset, an error when
TAX_PG_TESTS_REQUIRED is set."""
import os

import pytest

from tests.privacy.test_au_every_type import *  # noqa: F401,F403  (run again here, on this db_session)
from tests.privacy.test_au_every_type import _no_entitlement_limit, au_world, j, live  # noqa: F401
from tests.test_au_abn_check_pg import db_session  # noqa: F401  (one PostgreSQL transaction, rolled back)

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
if os.environ.get("TAX_PG_TESTS_REQUIRED") and not PG_URL:
    raise RuntimeError("TAX_PG_TESTS_REQUIRED is set but TAX_PG_TEST_URL is empty")
pytestmark = [pytest.mark.usefixtures("fixed_fx_rate"),
              pytest.mark.skipif(not PG_URL, reason="TAX_PG_TEST_URL is not set: the Australian flow is not exercised on PostgreSQL")]
