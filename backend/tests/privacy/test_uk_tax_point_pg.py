"""The confirmed UK tax point on PostgreSQL with the real migrations, people acting through the API (spec v2.0 §5, T06)."""
from datetime import timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError

from app.config import settings
from app.database import Base
from app.modules.billing.models import Invoice, InvoiceStatus, Payment, PaymentStatus, PaymentType
from app.modules.tax.uk_tax_point_models import UkTaxPointConfirmation, UkTaxPointSlice
from tests.conftest import make_subscription, make_subscription_plan
from tests.privacy.test_issued_details_358 import _alembic
from tests.privacy.test_uk_vat_full_check import INV, T, TODAY, customer, db_session, draft, ok, pytestmark, template, uk, x  # noqa: F401 - fixtures

TABLES = ("uk_tax_point_confirmations", "uk_tax_point_slices")


@pytest.fixture()
def bill(x, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "UK_CONTINUOUS_TAX_POINT", "suggest")
    buyer = customer(x)
    inv = x.db.get(Invoice, draft(x, buyer, [("SaaS", "19.79", "1")])[0])
    plan = make_subscription_plan(x.db, x.org_id)
    sub = make_subscription(x.db, x.org_id, inv.customer_id, plan.id, currency="GBP")
    sub.product_id, inv.subscription_id, inv.tax_date = x.product("SaaS").id, sub.id, None
    inv.items[0].is_tax_inclusive = True
    pay = Payment(organization_id=x.org_id, customer_id=inv.customer_id, payment_number="PAY-T06", amount=D("6.00"), currency="GBP",
                  payment_type=PaymentType.MANUAL, status=PaymentStatus.CLEARED, payment_date=inv.issue_date - timedelta(days=1))
    x.db.add(pay)
    x.db.commit()
    return x, inv, pay


def test_t06_through_the_api_and_the_database_refuses_changes(bill):
    w, inv, pay = bill
    api, url = w.as_("maker"), f"{T}/invoices/{inv.id}"
    assert ok(api.post(f"{url}/tax-point/check", json={"payments": []}))["tax_point"]["reasons"][0]["code"] == "PAYMENT_NOT_LINKED"
    answers = [{"payment_id": pay.id, "line_id": inv.items[0].id, "amount": "6.00"}]
    seen = ok(api.post(f"{url}/tax-point/check", json={"payments": answers}))["tax_point"]
    w.db.refresh(inv)
    assert seen["can_confirm"] and inv.tax_date is None and w.db.query(UkTaxPointConfirmation).count() == 0     # the check stores nothing
    assert api.post(f"{url}/tax-point/confirm", json={"basis": "0" * 64, "payments": answers}).status_code == 409
    assert ok(api.post(f"{url}/tax-point/confirm", json={"basis": seen["basis"], "payments": answers}))["tax_point"]["state"] == "confirmed"
    ok(api.post(f"{INV}/{inv.id}/finalize"))
    w.db.expire_all()
    rows = w.db.query(UkTaxPointSlice).order_by(UkTaxPointSlice.id).all()
    assert w.db.get(Invoice, inv.id).status == InvoiceStatus.SENT
    assert [(r.gross_amount, r.vat_amount) for r in rows] == [(D("6.00"), D("1.00")), (D("13.79"), D("2.30"))]
    for table in TABLES:
        for sql in (f"DELETE FROM {table}", f"UPDATE {table} SET organization_id = organization_id + 1"):
            with pytest.raises(DBAPIError, match="retained tax evidence|is frozen"):
                w.db.execute(text(sql))
            w.db.rollback()
    code, said = _alembic(w, "downgrade", "b7d2f6a4c8e1")
    assert code != 0 and "UK_CONTINUOUS_TAX_POINT=off" in said


def test_the_migration_and_the_models_agree_and_it_can_go_back_while_empty(x):  # noqa: F811
    there = inspect(x.db.get_bind())
    for name in TABLES:
        model, real = Base.metadata.tables[name], {c["name"]: c for c in there.get_columns(name)}
        assert {c.name: (c.nullable, str(c.type.compile(x.db.get_bind().dialect))) for c in model.columns} == {
            k: (c["nullable"], str(c["type"].compile(x.db.get_bind().dialect))) for k, c in real.items()}
        assert {tuple(i["column_names"]) for i in there.get_indexes(name)} == {tuple(c.name for c in i.columns) for i in model.indexes}
        made = x.db.execute(text("SELECT pg_get_triggerdef(oid) FROM pg_trigger WHERE tgname = :n"), {"n": f"trg_{name}_guard"}).scalar()
        assert all(c.name in made for c in model.columns if c.name not in ("id", "confirmed_by"))
    for step in (("downgrade", "b7d2f6a4c8e1"), ("upgrade", "head")):
        code, said = _alembic(x, *step)
        assert code == 0, said
    assert x.db.execute(text("SELECT to_regclass('uk_tax_point_slices')")).scalar()
