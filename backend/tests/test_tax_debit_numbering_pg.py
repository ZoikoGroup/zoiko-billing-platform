"""tests/test_tax_debit_numbering_pg.py
P1-6: concurrent issuers on one series get distinct, consecutive numbers (row lock on a real PostgreSQL).
Commits to a throwaway database, so it runs only with TAX_PG_TEST_URL plus TAX_PG_RACE_COMMITS=1 (never locally)."""
import os
import threading

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not (PG_URL and os.environ.get("TAX_PG_RACE_COMMITS") == "1"),
    reason="needs TAX_PG_TEST_URL and TAX_PG_RACE_COMMITS=1 (commits to a throwaway PostgreSQL database)",
)

from app.modules.billing.services import document_numbering as numbering  # noqa: E402


def test_concurrent_allocations_are_distinct_and_consecutive():
    from app.database import Base
    from app.modules.organizations.models import Organization
    from app.modules.tax.models import SellerLegalEntity

    engine = create_engine(PG_URL, pool_size=8)
    assert engine.dialect.name == "postgresql"
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        org = Organization(organization_name="Race Org", organization_code="RACEDN")
        s.add(org)
        s.flush()
        entity = SellerLegalEntity(organization_id=org.id, entity_code="RACE1", legal_name="Race Ltd", country_code="GB")
        s.add(entity)
        s.commit()
        org_id, entity_id = org.id, entity.id
    got, errors = [], []

    def worker():
        try:
            with Session(engine) as s:
                got.append(numbering.allocate(s, org_id, entity_id, "debit_note", "DN", "2026"))
                s.commit()
        except Exception as exc:                                  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and sorted(got) == list(range(1, 9))
