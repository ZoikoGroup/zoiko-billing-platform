"""UK Part C, C3: a contract's document discount is saved and reaches the invoice.

Before: the Contract model had no discount column, the create screen's "Contract Discount" was never sent, a quotation's
discount was dropped on conversion, and generate_invoice_from_contract invoiced with no discount (100 + 20% VAT with a
10% discount became 120.00). Now contracts.discount_percentage (0-100, default 0) is stored, carried from the quotation,
passed to the invoice before it is recalculated, and included in contract.value through the shared calculation.

Also proven here: set_contract_items ignored is_tax_inclusive (a VAT-inclusive contract's value had VAT added again) and
generate_invoice_from_contract dropped resolved_price_type (a lump-sum price was multiplied by the quantity)."""
import importlib.util
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import sqlalchemy as sa
from pydantic import ValidationError

from app.core import rollout
from app.core.exceptions import NotFoundException
from app.modules.billing.models import (
    Contract, ContractStatus, Invoice, Quotation, QuotationItem, QuoteStatus, ResolvedPriceType,
)
from app.modules.billing.schemas import ContractCreate, ContractResponse, ContractUpdate
from app.modules.billing.services.contract_service import ContractService
from tests.conftest import make_customer, make_organization

D = Decimal
FLAG = "billing.discount_before_tax"
BACKEND = Path(__file__).resolve().parent.parent


@pytest.fixture
def flag(monkeypatch):
    def set_(on, *org_ids):
        rows = {(FLAG, o): "on" for o in org_ids} if on else {}
        monkeypatch.setattr(rollout, "_rows", lambda: rows)
    set_(False)
    return set_


def _item(price="100", tax="20", qty="1", disc="0", inclusive=False, **extra):
    return {"description": "Support", "quantity": D(qty), "unit_price": D(price), "tax_percentage": D(tax),
            "discount_percentage": D(disc), "is_tax_inclusive": inclusive, **extra}


def _contract(db, code, items, discount=None, status=ContractStatus.ACTIVE):
    org = make_organization(db, code=code)
    cust = make_customer(db, org.id, code=f"C{code}", currency="GBP")
    svc = ContractService(db)
    kw = {"discount_percentage": D(discount)} if discount is not None else {}
    c = svc.create_contract(org.id, 1, cust.id, contract_name="Support", start_date=date.today(), currency="GBP", **kw)
    svc.set_contract_items(c.id, org.id, items)
    db.commit()
    c.status = status                       # active without activation: no subscription (C4 covers that path)
    db.commit()
    db.refresh(c)
    return org, c


def _invoice(db, org, c):
    inv = ContractService(db).generate_invoice_from_contract(c.id, org.id, 1)
    db.refresh(inv)
    return inv


# ── the example in the brief: 100 + 20% VAT with a 10% contract discount ────────────────────────────────────────

@pytest.mark.parametrize("on,vat,total", [(False, "20.00", "110.00"), (True, "18.00", "108.00")])
def test_direct_contract_discount_reaches_the_invoice(db_session, flag, on, vat, total):
    org, c = _contract(db_session, f"C3D{int(on)}", [_item()], discount="10")
    flag(on, org.id)
    assert c.discount_percentage == D("10")
    inv = _invoice(db_session, org, c)
    assert inv.discount_percentage == D("10")
    assert (inv.tax_amount, inv.total_amount) == (D(vat), D(total))


@pytest.mark.parametrize("on,vat,total", [(False, "20.00", "110.00"), (True, "18.00", "108.00")])
def test_contract_value_includes_the_discount(db_session, flag, on, vat, total):
    org = make_organization(db_session, code=f"C3V{int(on)}")
    flag(on, org.id)
    cust = make_customer(db_session, org.id, code="CV", currency="GBP")
    svc = ContractService(db_session)
    c = svc.create_contract(org.id, 1, cust.id, contract_name="S", start_date=date.today(), currency="GBP",
                            discount_percentage=D("10"))
    svc.set_contract_items(c.id, org.id, [_item()])
    db_session.commit()
    db_session.refresh(c)
    assert c.value == D(total)


@pytest.mark.parametrize("on,vat,total", [(False, "20.00", "110.00"), (True, "18.00", "108.00")])
def test_contract_from_a_quotation_keeps_the_discount(db_session, flag, on, vat, total):
    org = make_organization(db_session, code=f"C3Q{int(on)}")
    flag(on, org.id)
    cust = make_customer(db_session, org.id, code="CQ", currency="GBP")
    q = Quotation(organization_id=org.id, customer_id=cust.id, quote_number=f"Q-C3-{int(on)}",
                  status=QuoteStatus.ACCEPTED, currency="GBP", discount_percentage=D("10"),
                  subtotal=D("100"), tax_amount=D(vat), total_amount=D(total), discount_amount=D("10"))
    db_session.add(q)
    db_session.flush()
    db_session.add(QuotationItem(organization_id=org.id, quotation_id=q.id, line_number=1, description="Support",
                                 quantity=D("1"), unit_price=D("100"), tax_percentage=D("20"),
                                 discount_percentage=D("0"), total_amount=D("120")))
    db_session.commit()
    c = ContractService(db_session).convert_quotation_to_contract(org.id, 1, q.id)
    assert c.discount_percentage == D("10")
    assert c.value == D(total)                         # the same figure the quotation showed
    c.status = ContractStatus.ACTIVE
    db_session.commit()
    inv = _invoice(db_session, org, c)
    assert (inv.discount_percentage, inv.tax_amount, inv.total_amount) == (D("10"), D(vat), D(total))


@pytest.mark.parametrize("on,vat,total", [(False, "20.00", "200.00"), (True, "18.00", "198.00")])
def test_mixed_vat_rates(db_session, flag, on, vat, total):
    org, c = _contract(db_session, f"C3M{int(on)}", [_item(), _item(tax="0")], discount="10")
    flag(on, org.id)
    inv = _invoice(db_session, org, c)
    assert (inv.tax_amount, inv.total_amount) == (D(vat), D(total))


# ── VAT-inclusive and lump-sum prices ───────────────────────────────────────────────────────────────────────────

def test_vat_inclusive_contract_value_does_not_add_vat_twice(db_session, flag):
    """120.00 including 20% VAT is worth 120.00, not 144.00."""
    org, c = _contract(db_session, "C3INC", [_item("120", inclusive=True)])
    assert c.value == D("120.00")
    inv = _invoice(db_session, org, c)
    assert (inv.tax_amount, inv.total_amount) == (D("20.00"), D("120.00"))
    assert inv.total_amount == c.value


@pytest.mark.parametrize("on,vat,total", [(False, "20.00", "110.00"), (True, "18.00", "108.00")])
def test_vat_inclusive_with_a_discount(db_session, flag, on, vat, total):
    org, c = _contract(db_session, f"C3ID{int(on)}", [_item("120", inclusive=True)], discount="10")
    flag(on, org.id)
    inv = _invoice(db_session, org, c)
    assert (inv.tax_amount, inv.total_amount) == (D(vat), D(total))


def test_lump_sum_price_is_not_multiplied_by_the_quantity_on_the_invoice(db_session, flag):
    org, c = _contract(db_session, "C3LS", [_item("300", qty="3", resolved_price_type=ResolvedPriceType.LUMP_SUM)])
    assert c.value == D("360.00")                      # 300 for the line + 20% VAT
    inv = _invoice(db_session, org, c)
    assert (inv.tax_amount, inv.total_amount) == (D("60.00"), D("360.00"))
    assert inv.items[0].resolved_price_type == ResolvedPriceType.LUMP_SUM


# ── nothing changes for contracts without a discount ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("on", [False, True])
def test_existing_contract_without_a_discount_is_unchanged(db_session, flag, on):
    items = [_item("33.33"), _item("66.67", disc="12.5"), _item("10", tax="5", qty="3")]
    org, c = _contract(db_session, f"C3N{int(on)}", items)
    flag(on, org.id)
    assert c.discount_percentage == D("0")
    assert c.value == sum((i.total_amount for i in c.items), D("0"))      # today's figure: the sum of the lines
    inv = _invoice(db_session, org, c)
    assert inv.discount_percentage in (None, D("0"))
    # The invoice is today's: the unchanged document calculation of the same lines with no document discount. (It may
    # differ from the contract value by a cent of rounding: the value sums rounded lines. That gap predates C3.)
    from app.modules.billing.models import InvoiceItem, InvoiceStatus
    from app.modules.billing.services.invoice_service import InvoiceService
    from tests.conftest import make_invoice

    manual = make_invoice(db_session, org.id, c.customer_id, status=InvoiceStatus.DRAFT, total_amount="0",
                          currency="GBP", invoice_number=f"MAN-{int(on)}")
    for n, i in enumerate(c.items, 1):
        db_session.add(InvoiceItem(organization_id=org.id, invoice_id=manual.id, line_number=n, description="L",
                                   quantity=i.quantity, unit_price=i.unit_price, total=i.total_amount,
                                   tax_percentage=i.tax_percentage, discount_percentage=i.discount_percentage))
    db_session.commit()
    manual = InvoiceService(db_session).recalculate_invoice(manual.id, org.id)
    assert (inv.subtotal, inv.tax_amount, inv.total_amount) == (manual.subtotal, manual.tax_amount, manual.total_amount)


# ── changing the discount later ─────────────────────────────────────────────────────────────────────────────────

def test_changing_the_discount_updates_the_value(db_session, flag):
    org, c = _contract(db_session, "C3U", [_item()], status=ContractStatus.DRAFT)
    assert c.value == D("120.00")
    c = ContractService(db_session).update_contract(c.id, org.id, 1, discount_percentage=D("10"))
    assert (c.discount_percentage, c.value) == (D("10"), D("110.00"))


def test_an_amendment_records_the_discount_and_updates_the_value(db_session, flag):
    org, c = _contract(db_session, "C3A", [_item()])
    svc = ContractService(db_session)
    a = svc.create_amendment(c.id, org.id, 1, date.today(), date.today(), "Loyalty discount",
                             {"discount_percentage": "0"}, {"discount_percentage": "10"})
    db_session.refresh(c)
    assert a.new_values == {"discount_percentage": "10"}
    assert (c.discount_percentage, c.value) == (D("10"), D("110.00"))


# ── validation and tenancy ──────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["-1", "100.01", "250"])
def test_discount_outside_0_to_100_is_refused(bad):
    with pytest.raises(ValidationError):
        ContractCreate(customer_id=1, contract_name="X", start_date=date.today(), discount_percentage=D(bad))
    with pytest.raises(ValidationError):
        ContractUpdate(discount_percentage=D(bad))


def test_the_response_carries_the_discount(db_session, flag):
    org, c = _contract(db_session, "C3R", [_item()], discount="12.5")
    assert ContractResponse.model_validate(c).discount_percentage == D("12.5")


def test_another_tenants_contract_cannot_be_changed(db_session, flag):
    org, c = _contract(db_session, "C3T1", [_item()], status=ContractStatus.DRAFT)
    other = make_organization(db_session, code="C3T2")
    with pytest.raises(NotFoundException):
        ContractService(db_session).update_contract(c.id, other.id, 1, discount_percentage=D("50"))
    db_session.refresh(c)
    assert c.discount_percentage == D("0") and c.value == D("120.00")


# ── the migration ───────────────────────────────────────────────────────────────────────────────────────────────

def _migration():
    path = next((BACKEND / "alembic" / "versions").glob("*_contract_discount_percentage.py"))
    spec = importlib.util.spec_from_file_location("mig_contract_discount", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run(conn, fn):
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext

    with Operations.context(MigrationContext.configure(conn)):
        fn()


def test_migration_is_the_single_head_on_top_of_the_login_tokens():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    mod = _migration()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "alembic"))
    script = ScriptDirectory.from_config(cfg)
    heads = script.get_heads()
    assert len(heads) == 1                                   # one head; later migrations may chain on top of this one
    assert mod.revision in {r.revision for r in script.iterate_revisions(heads[0], "base")}   # an ancestor of the head
    assert mod.down_revision == "b2d6f8a0c4e1"


def test_migration_up_down_up_keeps_existing_rows_and_refuses_to_lose_a_discount():
    mod = _migration()
    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE contracts (id INTEGER PRIMARY KEY, organization_id INTEGER, value NUMERIC)"))
        conn.execute(sa.text("INSERT INTO contracts (id, organization_id, value) VALUES (1, 1, 120), (2, 1, 50)"))
        _run(conn, mod.upgrade)
        _run(conn, mod.upgrade)                                      # idempotent
        rows = conn.execute(sa.text("SELECT id, value, discount_percentage FROM contracts ORDER BY id")).all()
        assert [(r[0], D(str(r[1])), D(str(r[2]))) for r in rows] == [(1, D("120"), D("0")), (2, D("50"), D("0"))]
        with pytest.raises(sa.exc.IntegrityError):
            conn.execute(sa.text("UPDATE contracts SET discount_percentage = 101 WHERE id = 1"))
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE contracts SET discount_percentage = 10 WHERE id = 1"))
    with engine.begin() as conn:
        with pytest.raises(RuntimeError, match="discount"):
            _run(conn, mod.downgrade)                                # would lose a real discount
    with engine.begin() as conn:
        conn.execute(sa.text("UPDATE contracts SET discount_percentage = 0"))
        _run(conn, mod.downgrade)
        _run(conn, mod.downgrade)                                    # idempotent
        assert "discount_percentage" not in {c["name"] for c in sa.inspect(conn).get_columns("contracts")}
        assert conn.execute(sa.text("SELECT COUNT(*) FROM contracts")).scalar() == 2
        _run(conn, mod.upgrade)
        assert "discount_percentage" in {c["name"] for c in sa.inspect(conn).get_columns("contracts")}
