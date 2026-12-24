"""UK Part C, C4: contract billing and VAT, behind billing.contract_subscription_lines (default off).

Before (and still with the flag off): activating a contract for 100 + 20% VAT creates a subscription whose unit price
is the contract value 120.00 with no tax percentage, so the subscription invoice is 120.00 with VAT 0.00; and
generate_invoice_from_contract also works for the same contract, so the customer can be invoiced twice (240.00).

Flag on: a contract-linked subscription bills one invoice line per contract item (product, description, quantity,
price, line discount, VAT rate, VAT-inclusive setting, price type) plus the contract discount, through the same
calculation as every other invoice, in one transaction; a contract with an active subscription refuses a direct
invoice; a subscription does not bill the first period again when the contract was already invoiced directly."""
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core import rollout
from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.billing.models import (
    BillingSubscriptionStatus, ContractStatus, Invoice, InvoiceStatus, ResolvedPriceType, Subscription,
    SubscriptionEvent,
)
from app.modules.billing.services.contract_service import ContractService
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization

D = Decimal
LINES = "billing.contract_subscription_lines"
BEFORE_TAX = "billing.discount_before_tax"


@pytest.fixture(autouse=True)
def _no_email(monkeypatch):
    # Contract activation emails the customer; never try to reach a mail server from these tests.
    import app.modules.billing.services.contract_service as cs

    monkeypatch.setattr(cs, "send_contract_activated_email", lambda **k: False)


@pytest.fixture
def flags(monkeypatch):
    state = {}

    def set_(**kw):
        state.clear()
        for key, (org_ids, on) in kw.items():
            name = {"lines": LINES, "before_tax": BEFORE_TAX}[key]
            for o in org_ids:
                if on:
                    state[(name, o)] = "on"
        monkeypatch.setattr(rollout, "_rows", lambda: dict(state))
    set_()
    return set_


def _item(price="100", tax="20", qty="1", disc="0", inclusive=False, **extra):
    return {"description": "Support", "quantity": D(qty), "unit_price": D(price), "tax_percentage": D(tax),
            "discount_percentage": D(disc), "is_tax_inclusive": inclusive, **extra}


def _contract(db, code, items, discount="0", org=None):
    org = org or make_organization(db, code=code)
    cust = make_customer(db, org.id, code=f"C{code}", currency="GBP")
    svc = ContractService(db)
    c = svc.create_contract(org.id, 1, cust.id, contract_name="Support", start_date=date.today(), currency="GBP",
                            discount_percentage=D(discount))
    if items:
        svc.set_contract_items(c.id, org.id, items)
    db.commit()
    db.refresh(c)
    return org, c


def _activate(db, org, c):
    c = ContractService(db).activate_contract(c.id, org.id, 1)
    sub = db.query(Subscription).filter(Subscription.organization_id == org.id, Subscription.contract_id == c.id).one()
    return c, sub


def _bill(db, org, sub, **kw):
    out = SubscriptionService(db).generate_invoice(sub.id, org.id, 1, **kw)
    inv = db.query(Invoice).filter(Invoice.id == out["invoice_id"]).one() if out.get("invoice_id") else None
    return out, inv


# ── flag off: exactly today's figures ───────────────────────────────────────────────────────────────────────────

def test_flag_off_keeps_todays_figures(db_session, flags):
    org, c = _contract(db_session, "C4OFF", [_item()])
    c, sub = _activate(db_session, org, c)
    assert (sub.unit_price, sub.tax_percentage in (None, D("0"))) == (D("120.00"), True)
    # Today: the contract can be invoiced directly while it has a subscription ...
    direct = ContractService(db_session).generate_invoice_from_contract(c.id, org.id, 1)
    assert (direct.tax_amount, direct.total_amount) == (D("20.00"), D("120.00"))
    # ... and the subscription then bills the same contract again: one line at 120.00 with VAT 0.00 (240.00 in all).
    out, inv = _bill(db_session, org, sub)
    assert (inv.subtotal, inv.tax_amount, inv.total_amount) == (D("120.00"), D("0.00"), D("120.00"))
    assert len(inv.items) == 1 and inv.items[0].product_id is None
    assert direct.total_amount + inv.total_amount == D("240.00")


# ── flag on: the contract's lines, with their VAT ───────────────────────────────────────────────────────────────

def test_flag_on_bills_the_contract_lines_with_vat(db_session, flags):
    org, c = _contract(db_session, "C4ON", [_item()])
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert (inv.subtotal, inv.tax_amount, inv.total_amount) == (D("100.00"), D("20.00"), D("120.00"))
    assert inv.balance_due == D("120.00") and inv.status == InvoiceStatus.DRAFT
    assert [(i.description.startswith("Support"), i.tax_percentage, i.total) for i in inv.items] == [(True, D("20"), D("120.00"))]
    assert out["amount"] in ("120.00", 120.0, D("120.00"))


@pytest.mark.parametrize("before_tax,vat,total", [(False, "20.00", "110.00"), (True, "18.00", "108.00")])
def test_flag_on_with_a_contract_discount(db_session, flags, before_tax, vat, total):
    org, c = _contract(db_session, f"C4D{int(before_tax)}", [_item()], discount="10")
    flags(lines=([org.id], True), before_tax=([org.id], before_tax))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert inv.discount_percentage == D("10")
    assert (inv.tax_amount, inv.total_amount) == (D(vat), D(total))


def test_two_items_at_20_and_0_percent(db_session, flags):
    org, c = _contract(db_session, "C4TWO", [_item(), _item("50", tax="0")])
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert sorted(i.tax_percentage for i in inv.items) == [D("0"), D("20")]
    assert (inv.tax_amount, inv.total_amount) == (D("20.00"), D("170.00"))


def test_vat_inclusive_items(db_session, flags):
    org, c = _contract(db_session, "C4INC", [_item("120", inclusive=True)])
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert (inv.tax_amount, inv.total_amount) == (D("20.00"), D("120.00"))
    assert inv.items[0].is_tax_inclusive is True


def test_lump_sum_item_keeps_its_price_type(db_session, flags):
    org, c = _contract(db_session, "C4LS", [_item("300", qty="3", resolved_price_type=ResolvedPriceType.LUMP_SUM)])
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert (inv.tax_amount, inv.total_amount) == (D("60.00"), D("360.00"))


def test_part_month_first_term_scales_every_line(db_session, flags, monkeypatch):
    monkeypatch.setattr(SubscriptionService, "_calendar_aligned", lambda self, org_id: True)
    org, c = _contract(db_session, "C4PM", [_item("310"), _item("62", tax="0")])
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    sub.next_billing_at = date(2026, 12, 16)                      # 16 of 31 days to the 1st
    db_session.commit()
    out, inv = _bill(db_session, org, sub)
    prices = sorted(i.unit_price for i in inv.items)
    assert prices == [D("32.00"), D("160.00")], prices             # 62 x 16/31 and 310 x 16/31
    assert (inv.tax_amount, inv.total_amount) == (D("32.00"), D("224.00"))
    assert all("pro rata 16/31" in i.description for i in inv.items)
    # the second period is a full one
    out2, inv2 = _bill(db_session, org, sub)
    assert sorted(i.unit_price for i in inv2.items) == [D("62.00"), D("310.00")]
    assert inv2.total_amount == D("434.00")


def test_the_same_period_twice_gives_one_invoice(db_session, flags):
    org, c = _contract(db_session, "C4TW", [_item()])
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    first, _ = _bill(db_session, org, sub)
    sub.next_billing_at = sub.current_term_start                  # the scheduler runs the same period again
    db_session.commit()
    again = SubscriptionService(db_session).generate_invoice(sub.id, org.id, 1)
    assert again.get("skipped") is True
    assert db_session.query(Invoice).filter(Invoice.subscription_id == sub.id).count() == 1


def test_preview_agrees_with_the_invoice(db_session, flags):
    org, c = _contract(db_session, "C4PV", [_item(), _item("50", tax="0")], discount="10")
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    svc = SubscriptionService(db_session)
    preview = svc.billing_preview(sub)
    out, inv = _bill(db_session, org, sub)
    assert (preview["tax"], preview["total"]) == (inv.tax_amount, inv.total_amount)
    assert preview["subtotal"] == inv.total_amount - inv.tax_amount


# ── flag on: never billed twice ─────────────────────────────────────────────────────────────────────────────────

def test_a_contract_with_an_active_subscription_refuses_a_direct_invoice(db_session, flags):
    org, c = _contract(db_session, "C4DB1", [_item()])
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    with pytest.raises(BadRequestException, match="billed through its subscription"):
        ContractService(db_session).generate_invoice_from_contract(c.id, org.id, 1)
    assert db_session.query(Invoice).filter(Invoice.contract_id == c.id).count() == 0


def test_contract_invoice_first_then_the_subscription_skips_the_first_period(db_session, flags):
    org, c = _contract(db_session, "C4DB2", [_item()])
    c.status = ContractStatus.ACTIVE                               # invoiced directly before any subscription
    db_session.commit()
    flags(lines=([org.id], True))
    direct = ContractService(db_session).generate_invoice_from_contract(c.id, org.id, 1)
    sub = Subscription(organization_id=org.id, customer_id=c.customer_id, contract_id=c.id,
                       plan_id=_plan(db_session, org).id, subscription_number="SUB-C4DB2",
                       status=BillingSubscriptionStatus.ACTIVE, currency="GBP", quantity=1, unit_price=D("120"),
                       start_date=date.today(), current_term_start=date.today(),
                       current_term_end=date.today() + timedelta(days=30), next_billing_at=date.today(), is_active=True)
    db_session.add(sub)
    db_session.commit()
    first_billing = sub.next_billing_at
    out = SubscriptionService(db_session).generate_invoice(sub.id, org.id, 1)
    assert out["skipped"] is True and direct.invoice_number in out["reason"]
    assert db_session.query(Invoice).filter(Invoice.subscription_id == sub.id).count() == 0
    db_session.refresh(sub)
    assert sub.next_billing_at > first_billing                     # the period counts as billed, the next is not
    event = db_session.query(SubscriptionEvent).filter(SubscriptionEvent.subscription_id == sub.id,
                                                      SubscriptionEvent.event_type == "invoice_skipped").one()
    assert event.new_value["contract_invoice_number"] == direct.invoice_number
    out2, inv2 = _bill(db_session, org, sub)                        # the second period bills normally
    assert inv2.total_amount == D("120.00") and inv2.tax_amount == D("20.00")


def test_a_cancelled_contract_invoice_does_not_block_the_subscription(db_session, flags):
    org, c = _contract(db_session, "C4DB3", [_item()])
    c.status = ContractStatus.ACTIVE
    db_session.commit()
    direct = ContractService(db_session).generate_invoice_from_contract(c.id, org.id, 1)
    direct.status = InvoiceStatus.CANCELLED
    db_session.commit()
    flags(lines=([org.id], True))
    sub = Subscription(organization_id=org.id, customer_id=c.customer_id, contract_id=c.id,
                       plan_id=_plan(db_session, org).id, subscription_number="SUB-C4DB3",
                       status=BillingSubscriptionStatus.ACTIVE, currency="GBP", quantity=1, unit_price=D("120"),
                       start_date=date.today(), current_term_start=date.today(),
                       current_term_end=date.today() + timedelta(days=30), next_billing_at=date.today(), is_active=True)
    db_session.add(sub)
    db_session.commit()
    out, inv = _bill(db_session, org, sub)
    assert inv is not None and inv.total_amount == D("120.00")


def _plan(db, org):
    from app.modules.billing.models import BillingPeriod, PlanCategory, SubscriptionPlan

    plan = SubscriptionPlan(organization_id=org.id, plan_code=f"P-{org.id}", plan_name="Plan",
                            category=PlanCategory.SUBSCRIPTION, billing_period=BillingPeriod.MONTHLY,
                            unit_price=D("120"), is_active=True, is_public=False)
    db.add(plan)
    db.flush()
    return plan


# ── existing subscriptions, contracts without items, activation failures ────────────────────────────────────────

def test_an_existing_contract_subscription_bills_lines_once_the_flag_is_on(db_session, flags):
    org, c = _contract(db_session, "C4EX", [_item()])
    c, sub = _activate(db_session, org, c)                         # created with the flag off: 120.00, no VAT
    assert sub.unit_price == D("120.00")
    flags(lines=([org.id], True))
    out, inv = _bill(db_session, org, sub)
    assert (inv.tax_amount, inv.total_amount) == (D("20.00"), D("120.00"))
    db_session.refresh(sub)
    assert sub.unit_price == D("120.00")                           # the subscription itself is not changed


def test_a_contract_without_items_keeps_todays_behaviour(db_session, flags):
    org, c = _contract(db_session, "C4NI", [])
    c.value = D("120")
    db_session.commit()
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert (inv.tax_amount, inv.total_amount) == (D("0.00"), D("120.00"))
    assert "warning" not in out                                    # not a UK VAT seller here


def test_a_uk_vat_seller_contract_without_items_is_warned(db_session, flags):
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.tax.legal_entity_service import LegalEntityService

    org, c = _contract(db_session, "C4UK", [])
    c.value = D("120")
    entity = LegalEntityService(db_session).ensure_default_entity(org.id)
    entity.country_code = "GB"
    BillingConfigurationService(db_session).get_configuration(org.id).vat_number = "GB123456789"
    db_session.commit()
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    assert c.subscription_created is True
    assert "no line items" in (c.subscription_warning or "") and "VAT" in c.subscription_warning
    out, inv = _bill(db_session, org, sub)
    assert "no line items" in out.get("warning", "")


def test_a_failed_subscription_is_reported_and_the_contract_still_activates(db_session, flags, monkeypatch):
    from app.modules.billing.schemas import ContractResponse

    org, c = _contract(db_session, "C4FAIL", [_item()])
    real_flush = db_session.flush

    def boom(*a, **k):
        if any(isinstance(o, Subscription) for o in db_session.new):
            raise RuntimeError("simulated database error")
        return real_flush(*a, **k)

    monkeypatch.setattr(db_session, "flush", boom)
    c = ContractService(db_session).activate_contract(c.id, org.id, 1)
    monkeypatch.setattr(db_session, "flush", real_flush)
    db_session.refresh(c)
    assert c.status == ContractStatus.ACTIVE
    body = ContractResponse.model_validate(c)
    assert body.subscription_created is False
    assert "subscription could not be created" in (body.subscription_warning or "").lower()
    assert db_session.query(Subscription).filter(Subscription.contract_id == c.id).count() == 0


# ── governed sellers: the product reaches the tax engine; without one the invoice stays held ────────────────────

def test_governed_seller_lines_carry_the_product(db_session, flags):
    from app.modules.tax.enums import TaxQuoteStatus
    from tests.test_tax_phase3b_packs import UkVatDomesticServices, build_world, govern, publish_pack, quote

    w = build_world(db_session, org_code="C4GOV")
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    org = w["org"]
    svc = ContractService(db_session)
    c = svc.create_contract(org.id, 1, w["gb_consumer"].id, contract_name="Gov", start_date=date.today(), currency="GBP")
    svc.set_contract_items(c.id, org.id, [_item(product_id=w["svc"].id, price_source="negotiated")])
    db_session.commit()
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert [i.product_id for i in inv.items] == [w["svc"].id]
    assert inv.seller_entity_id == w["uk"].id
    # Governed tax needs an explicit tax point. Subscription invoices have never set one, so the invoice is held
    # until a person enters it (unchanged by C4; the code does not choose a legal tax point).
    held = quote(w, inv)
    assert held.status != TaxQuoteStatus.QUOTED and held.tax_amount is None
    inv.tax_date = inv.issue_date
    db_session.commit()
    res = quote(w, inv)
    assert res.status == TaxQuoteStatus.QUOTED, (res.refusal_code, res.refusal_reason)
    assert res.tax_amount == D("20.00")


def test_governed_seller_line_without_a_product_is_held_never_zero(db_session, flags):
    from app.modules.tax.enums import TaxQuoteStatus
    from tests.test_tax_phase3b_packs import UkVatDomesticServices, build_world, govern, publish_pack, quote

    w = build_world(db_session, org_code="C4GNP")
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    org = w["org"]
    svc = ContractService(db_session)
    c = svc.create_contract(org.id, 1, w["gb_consumer"].id, contract_name="Gov", start_date=date.today(), currency="GBP")
    svc.set_contract_items(c.id, org.id, [_item()])
    db_session.commit()
    flags(lines=([org.id], True))
    c, sub = _activate(db_session, org, c)
    out, inv = _bill(db_session, org, sub)
    assert inv.items[0].product_id is None
    res = quote(w, inv)
    assert res.status != TaxQuoteStatus.QUOTED
    assert res.tax_amount is None                                  # held: never 0%, never a guess


# ── tenancy ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_another_tenants_contract_items_are_never_billed(db_session, flags):
    org_a, c_a = _contract(db_session, "C4TA", [_item("999")])
    org_b, c_b = _contract(db_session, "C4TB", [_item()])
    flags(lines=([org_a.id, org_b.id], True))
    c_b, sub_b = _activate(db_session, org_b, c_b)
    out, inv = _bill(db_session, org_b, sub_b)
    assert inv.organization_id == org_b.id and inv.total_amount == D("120.00")
    with pytest.raises(NotFoundException):
        SubscriptionService(db_session).generate_invoice(sub_b.id, org_a.id, 1)
