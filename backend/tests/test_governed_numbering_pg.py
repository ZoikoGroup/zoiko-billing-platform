"""tests/test_governed_numbering_pg.py
E02-MODEL (decided 9 Dec): concurrent issuers of a GOVERNED seller get distinct, consecutive numbers, and the partial
unique indexes exist on a real PostgreSQL. Commits to a throwaway database, so it runs only with TAX_PG_TEST_URL plus
TAX_PG_RACE_COMMITS=1 (CI), never locally."""
import os
import threading
from datetime import date

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not (PG_URL and os.environ.get("TAX_PG_RACE_COMMITS") == "1"),
    reason="needs TAX_PG_TEST_URL and TAX_PG_RACE_COMMITS=1 (commits to a throwaway PostgreSQL database)",
)

from app.modules.billing.services import document_numbering as dn  # noqa: E402


def test_concurrent_governed_numbers_are_distinct_consecutive_and_indexed():
    from app.database import Base
    from app.modules.organizations.models import Organization
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.models import SellerLegalEntity

    engine = create_engine(PG_URL, pool_size=12)
    assert engine.dialect.name == "postgresql"
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        org = Organization(organization_name="Race Num Org", organization_code="RACEGN")
        s.add(org)
        s.flush()
        entity = SellerLegalEntity(organization_id=org.id, entity_code="RACEGN1", legal_name="Race Num Ltd",
                                   country_code="GB", tax_regime=EntityTaxRegime.GOVERNED)
        s.add(entity)
        s.commit()
        org_id, entity_id = org.id, entity.id
    got, errors = [], []

    def worker(kind):
        try:
            with Session(engine) as s:
                entity = s.get(SellerLegalEntity, entity_id)
                got.append((kind, dn.allocate_document_number(s, entity, kind, date(2026, 6, 1))))
                s.commit()
        except Exception as exc:                                  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(k,)) for k in ["invoice"] * 10 + ["credit_note"] * 10]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors, errors
    for kind in ("invoice", "credit_note"):
        numbers = [n for k, n in got if k == kind]
        assert sorted(n.sequence for n in numbers) == list(range(1, 11))
        assert len({n.number for n in numbers}) == 10
    inspector = inspect(engine)
    assert "uq_invoices_seller_series_period_seq" in {i["name"] for i in inspector.get_indexes("invoices")}
    assert "uq_credit_notes_seller_series_period_seq" in {i["name"] for i in inspector.get_indexes("credit_notes")}
