"""UK Part B, B2: a document-level discount reduces the amount VAT is charged on (VAT Notice 700 para 7.3.2(a)),
on the manual tax route, behind the per-tenant rollout flag billing.discount_before_tax (default off).

Flag off: every figure is what it was before. Flag on: line net after its own discount, reduced by the document
discount, VAT on the reduced amount (an inclusive line extracts it), the existing rounding rules; line tax and total
after both discounts, line discount_amount the line's own only, document tax and total the sums of the lines,
document discount = line discounts + the difference of the rounded nets."""
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.core import rollout
from app.modules.billing.models import InvoiceItem, InvoiceStatus, QuotationItem
from app.modules.billing.services.calculation_service import CalculationService, compute_document
from app.modules.billing.services.document_prefs import DocumentPrefs
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.quote_service import QuoteService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_invoice, make_organization

D = Decimal
FLAG = "billing.discount_before_tax"


def _line(price, tax="20", disc="0", inclusive=False, qty="1"):
    return {"quantity": D(qty), "unit_price": D(price), "tax_percentage": D(tax), "discount_percentage": D(disc),
            "is_tax_inclusive": inclusive}


CASES = [
    # (name, lines, document discount %, net, VAT, total)
    ("two lines", [_line("60"), _line("40")], "10", "90.00", "18.00", "108.00"),
    ("inclusive", [_line("120", inclusive=True)], "10", "90.00", "18.00", "108.00"),
    ("mixed rates", [_line("100"), _line("100", tax="0")], "10", "180.00", "18.00", "198.00"),
    ("line then document", [_line("100", disc="10")], "10", "81.00", "16.20", "97.20"),
    ("full discount", [_line("100")], "100", "0.00", "0.00", "0.00"),
]
PREFS = [None, DocumentPrefs(applied=True), DocumentPrefs(applied=True, tax_rounding="per_invoice")]


def _on(monkeypatch, *org_ids, globally=False):
    rows = {(FLAG, o): "on" for o in org_ids}
    if globally:
        rows[(FLAG, None)] = "on"
    monkeypatch.setattr(rollout, "_rows", lambda: rows)


def _off(monkeypatch):
    monkeypatch.setattr(rollout, "_rows", lambda: {})


def _calc(lines, pct, prefs, on):
    """(net, tax, total, doc) through the legacy path (prefs None) or the org-preference path."""
    if prefs is None:
        doc = CalculationService.summarize_document_totals(lines, D(pct), currency="GBP", discount_before_tax=on)
        lines_out = [{"tax_amount": i["tax_amount"], "total": i["total_amount"], "discount_amount": i["discount_amount"]}
                     for i in doc["items"]]
    else:
        doc = compute_document(lines, D(pct), "GBP", prefs, discount_before_tax=on)
        lines_out = doc["lines"]
    net = doc["total_amount"] - doc["tax_amount"]
    return net, doc["tax_amount"], doc["total_amount"], doc, lines_out


# ── pure calculation ─────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("prefs", PREFS, ids=["legacy", "prefs-per-line", "prefs-per-invoice"])
@pytest.mark.parametrize("name,lines,pct,net,vat,total", CASES, ids=[c[0] for c in CASES])
def test_flag_on_charges_vat_on_the_discounted_amount(prefs, name, lines, pct, net, vat, total):
    n, t, tot, doc, lines_out = _calc(lines, pct, prefs, True)
    assert (n, t, tot) == (D(net), D(vat), D(total))
    assert t == sum(l["tax_amount"] for l in lines_out)                   # document VAT = sum of line VAT
    assert tot == sum(l["total"] for l in lines_out)                      # document total = sum of line totals


@pytest.mark.parametrize("prefs", PREFS, ids=["legacy", "prefs-per-line", "prefs-per-invoice"])
def test_flag_on_stored_fields_have_the_agreed_meaning(prefs):
    lines = [_line("100", disc="10"), _line("50")]                         # line discount 10.00 on the first
    _, _, _, doc, lines_out = _calc(lines, "10", prefs, True)
    assert [l["discount_amount"] for l in lines_out] == [D("10.00"), D("0.00")]      # the line's own only
    assert [l["tax_amount"] for l in lines_out] == [D("16.20"), D("9.00")]           # after both discounts
    assert [l["total"] for l in lines_out] == [D("97.20"), D("54.00")]
    assert doc["subtotal"] == D("140.00")                                  # after line discounts, as today
    assert doc["discount_amount"] == D("24.00")                            # 10.00 line + 14.00 document
    assert doc["tax_amount"] == D("25.20") and doc["total_amount"] == D("151.20")
    assert doc["subtotal"] - (doc["discount_amount"] - D("10.00")) + doc["tax_amount"] == doc["total_amount"]


def test_inclusive_line_document_discount_is_the_net_difference():
    _, _, _, doc, _ = _calc([_line("120", inclusive=True)], "10", DocumentPrefs(applied=True), True)
    assert (doc["subtotal"], doc["discount_amount"], doc["tax_amount"], doc["total_amount"]) == \
        (D("100.00"), D("10.00"), D("18.00"), D("108.00"))


@pytest.mark.parametrize("prefs", PREFS, ids=["legacy", "prefs-per-line", "prefs-per-invoice"])
def test_flag_off_keeps_todays_figures(prefs):
    """Today: VAT on the undiscounted lines, the document discount taken off the total afterwards."""
    for lines, pct, vat, total in (([_line("60"), _line("40")], "10", "20.00", "110.00"),
                                   ([_line("100"), _line("100", tax="0")], "10", "20.00", "200.00"),
                                   ([_line("100", disc="10")], "10", "18.00", "99.00")):
        _, t, tot, doc, lines_out = _calc(lines, pct, prefs, False)
        assert (t, tot) == (D(vat), D(total))
    # and an explicit False is the same as leaving the argument out
    lines = [_line("33.33"), _line("66.67", inclusive=True), _line("10", disc="12.5")]
    if prefs is None:
        assert CalculationService.summarize_document_totals(lines, D("7.5"), currency="GBP") == \
            CalculationService.summarize_document_totals(lines, D("7.5"), currency="GBP", discount_before_tax=False)
    else:
        assert compute_document(lines, D("7.5"), "GBP", prefs) == \
            compute_document(lines, D("7.5"), "GBP", prefs, discount_before_tax=False)


def test_no_document_discount_gives_the_same_figures_either_way():
    lines = [_line("33.33"), _line("66.67", inclusive=True), _line("10", disc="12.5")]
    for prefs in PREFS:
        a = _calc(lines, "0", prefs, False)
        b = _calc(lines, "0", prefs, True)
        assert a[:3] == b[:3]


def test_line_item_function_is_unchanged_without_a_document_discount():
    a = CalculationService.calculate_line_item(D("3"), D("19.99"), D("5"), tax_percentage=D("20"), is_tax_inclusive=True)
    b = CalculationService.calculate_line_item(D("3"), D("19.99"), D("5"), tax_percentage=D("20"), is_tax_inclusive=True,
                                               document_discount_percentage=D("0"))
    assert a == b


# ── services: invoices and quotes read the tenant flag ───────────────────────────────────────────────────────────

def _invoice(db, code, with_config, pct="10"):
    org = make_organization(db, code=code)
    if with_config:
        BillingConfigurationService(db).get_configuration(org.id)
    cust = make_customer(db, org.id, currency="GBP")
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.DRAFT, total_amount="0", currency="GBP",
                       invoice_number=f"B2-{code}")
    inv.discount_percentage = D(pct)
    for n, price in ((1, "60.00"), (2, "40.00")):
        db.add(InvoiceItem(organization_id=org.id, invoice_id=inv.id, line_number=n, description=f"Line {n}",
                           quantity=D("1"), unit_price=D(price), total=D(price), tax_percentage=D("20"),
                           discount_percentage=D("0")))
    db.commit()
    return org, inv


@pytest.mark.parametrize("with_config", [False, True], ids=["legacy", "org-prefs"])
def test_invoice_recalculation_follows_the_flag(db_session, monkeypatch, with_config):
    org, inv = _invoice(db_session, f"B2I{int(with_config)}", with_config)
    svc = InvoiceService(db_session)

    _off(monkeypatch)
    inv = svc.recalculate_invoice(inv.id, org.id)
    assert (inv.tax_amount, inv.total_amount) == (D("20.00"), D("110.00"))

    _on(monkeypatch, org.id)
    inv = svc.recalculate_invoice(inv.id, org.id)
    assert (inv.subtotal, inv.discount_amount, inv.tax_amount, inv.total_amount) == \
        (D("100.00"), D("10.00"), D("18.00"), D("108.00"))
    items = sorted(inv.items, key=lambda i: i.line_number)
    assert [(i.tax_amount, i.total, i.discount_amount) for i in items] == \
        [(D("10.80"), D("64.80"), D("0.00")), (D("7.20"), D("43.20"), D("0.00"))]
    assert inv.balance_due == D("108.00")


def test_flag_is_per_tenant_and_a_global_on_reaches_everyone(db_session, monkeypatch):
    org_a, inv_a = _invoice(db_session, "B2A", True)
    org_b, inv_b = _invoice(db_session, "B2B", True)
    svc = InvoiceService(db_session)
    _on(monkeypatch, org_a.id)
    assert svc.recalculate_invoice(inv_a.id, org_a.id).tax_amount == D("18.00")
    assert svc.recalculate_invoice(inv_b.id, org_b.id).tax_amount == D("20.00")
    _on(monkeypatch, globally=True)
    assert svc.recalculate_invoice(inv_b.id, org_b.id).tax_amount == D("18.00")


def test_the_flag_is_registered_off_by_default():
    d = rollout.REGISTRY[FLAG]
    assert d["kind"] == "billing" and d["default"] == "off" and tuple(d["modes"]) == ("off", "on")
    assert rollout._env_mode(FLAG) == "off"


def test_issued_invoices_are_never_recalculated(db_session, monkeypatch):
    org, inv = _invoice(db_session, "B2S", True)
    inv.status = InvoiceStatus.SENT
    db_session.commit()
    _on(monkeypatch, org.id)
    from app.core.exceptions import BadRequestException
    with pytest.raises(BadRequestException):
        InvoiceService(db_session).recalculate_invoice(inv.id, org.id)


def test_tax_snapshot_uses_the_stored_net_when_on(db_session, monkeypatch):
    from app.modules.billing.models import Tax
    for code, on, taxable, vat in (("B2T0", False, "100.00", "20.00"), ("B2T1", True, "90.00", "18.00")):
        org, inv = _invoice(db_session, code, True)
        svc = InvoiceService(db_session)
        (_on(monkeypatch, org.id) if on else _off(monkeypatch))
        svc.recalculate_invoice(inv.id, org.id)
        svc._record_invoice_tax_snapshots(inv.id, org.id, 1)
        rows = db_session.query(Tax).filter(Tax.organization_id == org.id, Tax.invoice_id == inv.id).all()
        assert rows, "no tax snapshot written"
        assert sum(D(str(r.taxable_amount)) for r in rows) == D(taxable)
        assert sum(D(str(r.tax_amount)) for r in rows) == D(vat)


@pytest.mark.parametrize("with_config", [False, True], ids=["legacy", "org-prefs"])
def test_quote_recalculation_follows_the_flag(db_session, monkeypatch, with_config):
    from app.modules.billing.models import Quotation, QuoteStatus
    org = make_organization(db_session, code=f"B2Q{int(with_config)}")
    if with_config:
        BillingConfigurationService(db_session).get_configuration(org.id)
    cust = make_customer(db_session, org.id, currency="GBP")
    q = Quotation(organization_id=org.id, customer_id=cust.id, quote_number=f"Q-B2-{int(with_config)}",
                  status=QuoteStatus.DRAFT, currency="GBP", discount_percentage=D("10"),
                  subtotal=D("0"), tax_amount=D("0"), total_amount=D("0"), discount_amount=D("0"))
    db_session.add(q)
    db_session.flush()
    for n, price in ((1, "60.00"), (2, "40.00")):
        db_session.add(QuotationItem(organization_id=org.id, quotation_id=q.id, line_number=n, description=f"L{n}",
                                     quantity=D("1"), unit_price=D(price), tax_percentage=D("20"),
                                     discount_percentage=D("0"), total_amount=D(price)))
    db_session.commit()
    svc = QuoteService(db_session)
    _off(monkeypatch)
    q = svc.recalculate_quote(q.id, org.id)
    assert (q.tax_amount, q.total_amount) == (D("20.00"), D("110.00"))
    _on(monkeypatch, org.id)
    q = svc.recalculate_quote(q.id, org.id)
    assert (q.discount_amount, q.tax_amount, q.total_amount) == (D("10.00"), D("18.00"), D("108.00"))
    assert sorted(i.tax_amount for i in q.items) == [D("7.20"), D("10.80")]


def test_billing_configuration_response_carries_the_flag(db_session, monkeypatch):
    from app.modules.billing.schemas import BillingConfigurationResponse
    org = make_organization(db_session, code="B2CFG")
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    _off(monkeypatch)
    assert BillingConfigurationResponse.model_validate(config).discount_before_tax is False
    _on(monkeypatch, org.id)
    assert BillingConfigurationResponse.model_validate(config).discount_before_tax is True


# ── UK document label: decided from the stored numbers ───────────────────────────────────────────────────────────

def _uk_inv(lines, total, discount_amount, pct="10", shipping="0", round_off="0"):
    items = [SimpleNamespace(id=i, total=D(t), tax_amount=D(x), tax_percentage=D(r), discount_amount=D("0"))
             for i, (t, x, r) in enumerate(lines, 1)]
    inv = SimpleNamespace(organization_id=1, tax_quote_id=None, total_amount=D(total), tax_amount=D("0"),
                          discount_amount=D(discount_amount), discount_percentage=D(pct), shipping_amount=D(shipping),
                          round_off=D(round_off), tax_date=None, issue_date=None)
    return inv, items


def _before_discount(inv, items):
    from app.modules.billing.services import uk_vat_document as uk
    seller = uk.SellerVat(country_code="GB", vat_number="GB123456789")
    return uk.invoice_facts(None, inv, items, None, seller_vat=seller).no_vat_before_invoice_discount


def test_uk_label_before_invoice_discount_when_the_discount_is_outside_the_lines():
    # flag off: lines 120 + 100 (no VAT), 10% document discount taken off the total -> 198
    inv, items = _uk_inv([("120.00", "20.00", "20"), ("100.00", "0.00", "0")], "198.00", "20.00")
    assert _before_discount(inv, items) is True


def test_uk_label_not_printed_when_the_discount_is_already_in_the_lines():
    # flag on: lines 108 + 90, total 198 (+ 5 shipping) -> the lines already carry the discount
    inv, items = _uk_inv([("108.00", "18.00", "20"), ("90.00", "0.00", "0")], "203.00", "20.00", shipping="5.00")
    assert _before_discount(inv, items) is False
