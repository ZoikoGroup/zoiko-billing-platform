"""UK Part A (23 Dec 2026): UK VAT invoices and credit notes carry the fields of VAT Notice 700 paras 16.3.1, 16.5,
18.2.3 and 18.2.5, and every other seller's documents stay exactly as they were.

Printing only: every figure on the documents comes from stored data. All data here is synthetic.
Ready for the tax adviser's review; nothing here is a statement that the documents are compliant."""
import io
import json
import os
import re
from datetime import datetime, date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from pypdf import PdfReader

from app.modules.billing.models import BillingConfiguration, InvoiceStatus
from app.modules.billing.services.pdf_service import (
    generate_credit_note_pdf, generate_invoice_pdf, generate_quote_pdf,
)
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import (
    make_customer, make_invoice, make_invoice_item, make_organization, make_quotation, make_quotation_item,
)

D = Decimal
SNAPSHOT = Path(__file__).resolve().parent / "fixtures" / "uk_vat_documents" / "non_uk_before.json"

@pytest.fixture(autouse=True)
def issued_before_item_397(monkeypatch):
    """This file checks the layout of invoices issued before item 397. They keep it; the new one has its own tests
    (test_vat_invoice_design_397)."""
    monkeypatch.setattr("app.modules.billing.services.vat_invoice._design", lambda db, invoice: (False, False))


def _text(pdf: bytes) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def _config(db, org_id, **fields) -> BillingConfiguration:
    BillingConfigurationService(db).get_configuration(org_id)
    cfg = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == org_id).one()
    for k, v in fields.items():
        setattr(cfg, k, v)
    db.commit()
    return cfg


# ── Non-UK documents: captured BEFORE the UK change, compared after it (test 18) ─────────────────────────────────

NON_UK = {
    "IN": dict(config=dict(company_name="Bharat Soft Pvt Ltd", country="India", address_line1="12 MG Road", city="Bengaluru",
                           state="Karnataka", postal_code="560001", gst_number="29ABCDE1234F1Z5"),
               customer=dict(billing_address="5 Park Street, Kolkata", billing_country="India", gst_number="19AAAPL1234C1ZV"),
               currency="INR", rate="18"),
    "IN_PREFS": dict(config=dict(company_name="Bharat Prefs Pvt Ltd", country="India", address_line1="1 Ring Road", city="Delhi",
                                 gst_number="07ABCDE1234F1Z5", document_prefs_applied=True, tax_label="GST",
                                 tax_id_label="GSTIN", tax_number="07ABCDE1234F1Z5", show_tax_on_invoice=False,
                                 show_tax_breakdown=False),
                     customer=dict(billing_address="9 Lake Road", billing_country="India", vat_number="07AAAPL1234C1ZV"),
                     currency="INR", rate="18"),
    # Australia left this list on 28 Dec 2026: its documents have their own layout (test_au_tax_invoice.py).
    "US": dict(config=dict(company_name="Liberty Cloud Inc", country="United States", address_line1="1 Main St",
                           city="Austin", state="TX", postal_code="73301"),
               customer=dict(billing_address="5 Broadway, New York", billing_country="United States",
                             vat_number="US-VAT-0001"),
               currency="USD", rate="8.25"),
    "LEGACY": dict(config=dict(company_name="Legacy Co", gst_number="29ABCDE1234F1Z5", vat_number="GB123456789",
                               business_registration_number="CRN-0099"),
                   customer=dict(billing_address="Somewhere", vat_number="DE811234567"),
                   currency="USD", rate="20"),
}


def _non_uk_world(db, key):
    spec = NON_UK[key]
    org = make_organization(db, code=f"NUK{key}", name=f"{key} Org")
    cfg = _config(db, org.id, **spec["config"])
    cust = make_customer(db, org.id, code=f"NUK{key}C", currency=spec["currency"])
    for k, v in spec["customer"].items():
        setattr(cust, k, v)
    rate = D(spec["rate"])
    inv = make_invoice(db, org.id, cust.id, status=InvoiceStatus.SENT, currency=spec["currency"],
                       invoice_number=f"NUK-{key}-1", total_amount="0")
    inv.issue_date, inv.due_date, inv.tax_date = date(2026, 11, 2), date(2026, 12, 2), date(2026, 10, 31)
    items = []
    for n, (desc, net) in enumerate((("Consulting services", D("1000.00")), ("Support plan", D("250.00"))), start=1):
        tax = (net * rate / 100).quantize(D("0.01"))
        it = make_invoice_item(db, org.id, inv.id, line_number=n, description=desc, unit_price=str(net),
                               total=str(net + tax), tax_percentage=str(rate))
        it.tax_amount = tax
        items.append(it)
    net = sum(D(str(i.unit_price)) for i in items)
    tax = sum(i.tax_amount for i in items)
    inv.subtotal, inv.tax_amount, inv.total_amount = net, tax, net + tax
    inv.paid_amount, inv.balance_due = D("0"), net + tax
    db.commit()
    return {"org": org, "config": cfg, "customer": cust, "invoice": inv, "items": items}


def _non_uk_texts(db) -> dict:
    out = {}
    for key in NON_UK:
        w = _non_uk_world(db, key)
        inv = w["invoice"]
        out[f"{key}:invoice"] = _text(generate_invoice_pdf(inv, w["customer"], w["items"], w["config"], db))
        note = SimpleNamespace(
            id=900000 + inv.id, organization_id=w["org"].id, invoice_id=inv.id, currency=inv.currency,
            credit_note_type="adjustment", status="issued", issue_date=date(2026, 11, 20), reason="Goodwill",
            subtotal=D("100.00"), tax_amount=D("10.00"), discount_amount=D("0.00"), total_amount=D("110.00"),
            credit_note_number=f"CN-NUK-{key}", seller_entity_id=None)
        out[f"{key}:credit_note"] = re.sub(re.escape(inv.invoice_number) + r" dated [^\n]+", "#<invoice id>",      # since item 100
                                           _text(generate_credit_note_pdf(note, w["customer"], w["config"], db=db)))
        q = make_quotation(db, w["org"].id, w["customer"].id, currency=inv.currency, quote_number=f"QUO-NUK-{key}")
        q.issue_date, q.valid_until = date(2026, 11, 2), date(2026, 12, 2)
        q.created_at = datetime(2026, 12, 23, 12, 0, 0)   # the PDF's Issue Date; fixed so the snapshot never ages
        qi = make_quotation_item(db, w["org"].id, q.id, description="Consulting services", unit_price="1000.00",
                                 total_amount="1000.00")
        db.commit()
        out[f"{key}:quote"] = _text(generate_quote_pdf(q, w["customer"], [qi], w["config"], db))
    return out


def test_18_non_uk_documents_are_identical_before_and_after(db_session):
    """Recorded again on 29 Dec 2026: one date format, the name once in the footer, no internal reason (items 132, 135, 136)."""
    texts = _non_uk_texts(db_session)
    if os.environ.get("UK_VAT_CAPTURE_BEFORE") == "1":            # run once on the code BEFORE the UK change
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(json.dumps(texts, indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        pytest.skip("captured the 'before' text")
    before = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    assert set(before) == set(texts)
    for key in sorted(before):
        assert texts[key] == before[key], key


# ── UK worlds ────────────────────────────────────────────────────────────────────────────────────────────────────
import logging  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

from app.modules.billing.models import CreditNote, CreditNoteStatus, CreditNoteType, Invoice  # noqa: E402
from app.modules.billing.services.invoice_service import InvoiceService  # noqa: E402
from app.modules.tax.enums import RemoteCommitState, TaxOutcome, TaxQuoteStatus  # noqa: E402
from app.modules.tax.governed_credit_service import GovernedCreditService  # noqa: E402
from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuote, TaxQuoteComponent, TaxQuoteLine  # noqa: E402
from app.modules.billing.services import uk_vat_document as ukdoc  # noqa: E402
from tests.test_tax_phase3b_packs import (  # noqa: E402,F401
    NOW, build_world, draft, issue, published_rate, quote, uk,
)

SELLER_VAT = "GB987654321"
NOW_TS = datetime(2026, 12, 1, tzinfo=timezone.utc)


@pytest.fixture()
def w(db_session):
    """The seller here is registered with its own number, so it never reads the same as the buyer's (item 381)."""
    return build_world(db_session, uk_vat=SELLER_VAT)


def _money(label: str, text: str) -> list:
    """Every amount printed right after a label, e.g. _money('Total excluding VAT', text) -> ['100.00']."""
    words = r"\s+".join(re.escape(w) for w in label.split())         # a long label may wrap onto two lines
    return re.findall(r"(?m)^\s*" + words + r"\s*\n\s*GBP\s?([\d,]+\.\d{2})", text)


def _uk_seller(w, *, vat=SELLER_VAT, entity_address=True, **config):
    db, e = w["db"], w["uk"]
    e.primary_tax_id = vat
    e.primary_tax_id_type = "VAT Registration Number" if vat else None
    w["org"].tax_no = None                              # filled from the approved registration (item 319); each case sets its own
    e.legal_name = "Albion Cloud Services Limited"
    if entity_address:
        e.address_line1, e.city, e.postal_code = "10 Fleet Street", "London", "EC4Y 1AA"
    else:
        e.address_line1 = e.address_line2 = e.city = e.postal_code = None
    base = dict(company_name="Albion Cloud", country="United Kingdom", address_line1="1 Config Road", city="Leeds",
                postal_code="LS1 1AA", base_currency="GBP", gst_number=None, vat_number=None,
                business_registration_number=None)
    base.update(config)
    cfg = _config(db, w["org"].id, **base)
    db.commit()
    return cfg


def _pdf(w, inv, cfg, buyer=None):
    w["db"].refresh(inv)
    return _text(generate_invoice_pdf(inv, buyer or w["gb_consumer"], inv.items, cfg, w["db"]))


def _governed_invoice(w, lines, buyer=None, **fields):
    inv = draft(w, lines, buyer=buyer)
    for k, v in fields.items():
        setattr(inv, k, v)
    w["db"].commit()
    q = quote(w, inv)
    assert q.status == TaxQuoteStatus.QUOTED, (q.refusal_code, q.refusal_reason)
    issue(w, inv)
    w["db"].refresh(inv)
    return inv


def _synthetic_quote(db, org_id, inv, specs):
    """A stored governed snapshot for outcomes the fixture market cannot produce (5%, zero-rated, exempt).
    specs: [(item, TaxOutcome, rate)]. Synthetic data, inserted once: the tenant record guard freezes it."""
    q = TaxQuote(organization_id=org_id, document_type="invoice", document_id=inv.id, status=TaxQuoteStatus.COMMITTED,
                 context_fingerprint="f" * 64, document_hash="d" * 64, request_hash="r" * 64,
                 remote_commit_state=RemoteCommitState.NOT_APPLICABLE, created_at=NOW_TS)
    db.add(q)
    db.flush()
    out = []
    for n, (item, outcome, rate) in enumerate(specs, start=1):
        base = D(str(item.total)) - D(str(item.tax_amount))
        line = TaxQuoteLine(organization_id=org_id, tax_quote_id=q.id, document_line_id=item.id, line_number=n,
                            outcome=outcome, explanation_code="SYNTHETIC", is_tax_inclusive=False,
                            quantity=item.quantity, gross_unrounded=base, line_discount_unrounded=0,
                            document_discount_unrounded=0, taxable_base_unrounded=base,
                            tax_unrounded=item.tax_amount, effective_rate=D(rate), taxable_base=base,
                            tax_amount=item.tax_amount, line_total=item.total)
        db.add(line)
        db.flush()
        comp = TaxQuoteComponent(organization_id=org_id, tax_quote_id=q.id, tax_quote_line_id=line.id,
                                 component_code="GB-VAT", rate_source="REGISTRY", rate_percent=D(rate),
                                 taxable_unrounded=base, tax_unrounded=item.tax_amount, tax_amount=item.tax_amount)
        db.add(comp)
        db.flush()
        out.append((line, comp))
    inv.tax_quote_id = q.id
    db.commit()
    return q, out


def _manual_invoice(w, lines, number, **fields):
    """lines: [(description, net, rate)] -> stored figures as a manual (non-governed) invoice keeps them."""
    db, org = w["db"], w["org"]
    inv = make_invoice(db, org.id, w["gb_consumer"].id, status=InvoiceStatus.SENT, currency="GBP",
                       invoice_number=number, total_amount="0")
    inv.seller_entity_id = w["uk"].id
    inv.issue_date = inv.tax_date = date(2026, 6, 1)
    for n, (desc, net, rate) in enumerate(lines, start=1):
        net, rate = D(str(net)), D(str(rate))
        tax = (net * rate / 100).quantize(D("0.01"))
        it = make_invoice_item(db, org.id, inv.id, line_number=n, description=desc, unit_price=str(net),
                               total=str(net + tax), tax_percentage=str(rate))
        it.tax_amount = tax
    db.flush()
    db.refresh(inv)
    net = sum(D(str(i.total)) - i.tax_amount for i in inv.items)
    tax = sum(i.tax_amount for i in inv.items)
    inv.subtotal, inv.tax_amount, inv.total_amount = net, tax, net + tax
    inv.paid_amount, inv.balance_due = D("0"), net + tax
    for k, v in fields.items():
        setattr(inv, k, v)
    db.commit()
    return inv


def _uk_note(w, inv, number="CN-UK-1", **fields):
    db = w["db"]
    note = CreditNote(organization_id=w["org"].id, customer_id=inv.customer_id, invoice_id=inv.id, currency="GBP",
                      credit_note_number=number, credit_note_type=CreditNoteType.PARTIAL_CREDIT,
                      status=CreditNoteStatus.ISSUED, issue_date=date(2026, 7, 1), reason="Service credit",
                      subtotal=D("50.00"), tax_amount=D("10.00"), discount_amount=D("0"), total_amount=D("60.00"),
                      remaining_amount=D("60.00"), exchange_rate=D("1"), seller_entity_id=w["uk"].id)
    for k, v in fields.items():
        setattr(note, k, v)
    db.add(note)
    db.commit()
    return note


def _note_pdf(w, note, cfg, buyer=None):
    return _text(generate_credit_note_pdf(note, buyer or w["gb_consumer"], cfg, db=w["db"]))


# ── Invoice ──────────────────────────────────────────────────────────────────────────────────────────────────────

def test_01_governed_one_line_shows_rate_net_vat_and_total_excluding_vat(uk):
    cfg = _uk_seller(uk)
    inv = _governed_invoice(uk, [(uk["svc"], 100, 1)])
    t = _pdf(uk, inv, cfg)
    for header in ("Description", "Qty", "Unit price", "VAT rate", "Net amount", "VAT", "Total"):
        assert header in t
    assert "20%" in t and "HSN/SAC" not in t
    assert _money("Total excluding VAT", t) == ["100.00"]
    assert _money("VAT", t)[-1] == "20.00" and _money("Total", t)[-1] == "120.00"
    assert inv.invoice_number in t and "Albion Cloud" in t


def test_02_mixed_rates_label_each_line_and_total_zero_rated_and_exempt_separately(uk):
    cfg = _uk_seller(uk)
    inv = _manual_invoice(uk, [("Standard support", 100, 20), ("Energy saving", 200, 5), ("Printed manual", 30, 0),
                               ("Training course", 40, 0)], "UK-MIX-1")
    items = sorted(inv.items, key=lambda i: i.line_number)
    _synthetic_quote(uk["db"], uk["org"].id, inv, [(items[0], TaxOutcome.STANDARD, "20"),
                                                    (items[1], TaxOutcome.REDUCED, "5"),
                                                    (items[2], TaxOutcome.ZERO_RATED, "0"),
                                                    (items[3], TaxOutcome.EXEMPT, "0")])
    t = _pdf(uk, inv, cfg)
    flat = " ".join(t.split())
    assert "20%" in flat and "5%" in flat and "0% (zero-rated)" in flat and " Exempt " in flat
    assert _money("Zero-rated supplies (excluding VAT)", t) == ["30.00"]
    assert _money("Exempt supplies (excluding VAT)", t) == ["40.00"]
    assert _money("Total excluding VAT", t) == ["370.00"] and _money("VAT", t)[-1] == "30.00"


def test_02b_manual_invoice_has_one_no_vat_row(uk):
    cfg = _uk_seller(uk)
    inv = _manual_invoice(uk, [("Standard support", 100, 20), ("Printed manual", 30, 0)], "UK-MAN-1")
    t = _pdf(uk, inv, cfg)
    assert _money("Supplies with no VAT charged", t) == ["30.00"]
    assert "Zero-rated supplies" not in t and "Exempt supplies" not in t and "0%" in t


def test_03_tax_inclusive_line_shows_net_and_vat(uk):
    cfg = _uk_seller(uk)
    inv = draft(uk, [(uk["svc"], 120, 1)])
    for item in inv.items:
        item.is_tax_inclusive = True
    uk["db"].commit()
    q = quote(uk, inv)
    assert q.status == TaxQuoteStatus.QUOTED, (q.refusal_code, q.refusal_reason)
    issue(uk, inv)
    t = _pdf(uk, inv, cfg)
    assert _money("Total excluding VAT", t) == ["100.00"] and _money("VAT", t)[-1] == "20.00"
    assert "incl. VAT" in t and "GBP 100.00" in t


def _sum_check(t):
    total_ex = D(_money("Total excluding VAT", t)[0].replace(",", ""))
    vat = D(_money("VAT", t)[-1].replace(",", ""))
    ro = _money("Round off", t)
    total = D(_money("Total", t)[-1].replace(",", ""))
    assert total_ex + vat + (D(ro[0].replace(",", "")) if ro else 0) == total, (total_ex, vat, ro, total)
    return total_ex, vat


def test_04_line_and_invoice_discount_add_up_on_the_governed_path(uk):
    cfg = _uk_seller(uk)
    inv = draft(uk, [(uk["svc"], D("33.33"), 3), (uk["svc"], D("19.99"), 1)])
    for item in inv.items:
        item.discount_percentage = D("5")
    inv.discount_percentage = D("10")
    uk["db"].commit()
    q = quote(uk, inv)
    assert q.status == TaxQuoteStatus.QUOTED, (q.refusal_code, q.refusal_reason)
    issue(uk, inv)
    uk["db"].refresh(inv)
    t = _pdf(uk, inv, cfg)
    total_ex, vat = _sum_check(t)
    assert vat == inv.tax_amount and total_ex == inv.total_amount - inv.tax_amount - (inv.round_off or 0)
    if inv.discount_amount:
        assert "Discount (10%)" in t


def test_04b_line_and_invoice_discount_add_up_on_the_manual_path(uk):
    cfg = _uk_seller(uk)
    svc = InvoiceService(uk["db"])
    inv = svc.create_invoice(uk["org"].id, uk["maker"].id, uk["gb_consumer"].id, "UK-DISC-1", currency="GBP",
                             issue_date=date(2026, 6, 1), discount_percentage=D("10"), round_off=D("0.01"),
                             seller_entity_id=uk["uk"].id)
    svc.add_item(inv.id, uk["org"].id, description="Consulting", quantity=D("3"), unit_price=D("33.33"),
                 discount_percentage=D("5"), tax_percentage=D("20"))
    svc.add_item(inv.id, uk["org"].id, description="Books", quantity=D("1"), unit_price=D("19.99"),
                 tax_percentage=D("0"))
    svc.recalculate_invoice(inv.id, uk["org"].id)
    uk["db"].commit()
    t = _pdf(uk, inv, cfg)
    _sum_check(t)
    assert "Round off" in t
    assert _money("Supplies with no VAT charged before invoice discount", t) == ["19.99"]


@pytest.mark.parametrize("tax_date,shown", [(date(2026, 5, 28), True), ("same", False), (None, False)])
def test_05_tax_point_printed_only_when_it_differs_from_the_issue_date(uk, tax_date, shown):
    cfg = _uk_seller(uk)
    inv = _manual_invoice(uk, [("Support", 100, 20)], f"UK-TP-{shown}-{tax_date}")
    inv.issue_date = date(2026, 6, 1)
    inv.tax_date = inv.issue_date if tax_date == "same" else tax_date
    uk["db"].commit()
    t = _pdf(uk, inv, cfg)
    assert ("Tax point (time of supply)" in t) is shown
    if shown:
        assert "28 May 2026" in t


def test_06_customer_uk_vat_number_is_labelled_vat_and_gstin_appears_nowhere(uk):
    cfg = _uk_seller(uk)
    buyer = uk["gb_business"]
    buyer.vat_number = "GB 123 4567 89"
    buyer.billing_address = "1 Synthetic Street, London"    # reg 14(1)(e): required to issue to a VAT-registered buyer
    uk["db"].commit()
    inv = _governed_invoice(uk, [(uk["svc"], 100, 1)], buyer=buyer)
    t = _pdf(uk, inv, cfg, buyer=buyer)
    assert "VAT No. GB 123 4567 89" in t
    assert "GSTIN" not in t
    assert t.count("4567") == 1                     # the registry copy (GB123456789) is the same number: printed once


def test_06b_registry_numbers_are_labelled_by_their_type_and_country_never_gstin(uk):
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService

    cfg = _uk_seller(uk)
    typed = make_customer(uk["db"], uk["org"].id, code="GBTYPED", email="typed@buyer.example")
    BuyerEvidenceService(uk["db"]).add_tax_id(uk["org"].id, uk["maker"].id, typed.id, value="GB111222333",
                                              id_type="VAT", country_code="GB")
    uk["db"].commit()
    inv = _manual_invoice(uk, [("Support", 100, 20)], "UK-REG-1")
    t = _pdf(uk, inv, cfg, buyer=typed)
    assert "VAT No. GB111222333" in t and "GSTIN" not in t and t.count("111222333") == 1

    untyped = uk["gb_business"]                     # registry row with no id_type and no country: neutral label
    t = _pdf(uk, _governed_invoice(uk, [(uk["svc"], 100, 1)], buyer=untyped), cfg, buyer=untyped)
    assert "Tax ID: GB123456789" in t and "GSTIN" not in t and t.count("123456789") == 1


@pytest.mark.parametrize("applied", [True, False])
def test_07_seller_vat_number_is_in_the_heading_and_the_footer_with_and_without_document_prefs(uk, applied):
    extra = dict(document_prefs_applied=True, tax_label="VAT", tax_id_label="VAT Registration Number",
                 tax_number=SELLER_VAT, vat_number=SELLER_VAT) if applied else dict(vat_number=SELLER_VAT)
    cfg = _uk_seller(uk, **extra)
    inv = _governed_invoice(uk, [(uk["svc"], 100, 1)])
    t = _pdf(uk, inv, cfg)
    assert t.count("987654321") == 2 and f"VAT No. {SELLER_VAT}" in t and "GSTIN" not in t


def test_08_seller_with_only_a_company_number_gets_no_vat_or_gstin_label_and_no_uk_layout(uk):
    cfg = _uk_seller(uk, vat=None, business_registration_number="09876543")
    inv = _manual_invoice(uk, [("Support", 100, 20)], "UK-CRN-1")
    t = _pdf(uk, inv, cfg)
    assert "Company registration no. 09876543" in t
    assert "GSTIN" not in t and "VAT No." not in t and "Total excluding VAT" not in t and "HSN/SAC" in t


def test_09_seller_entity_legal_name_and_address_are_printed(uk):
    cfg = _uk_seller(uk)
    t = _pdf(uk, _manual_invoice(uk, [("Support", 100, 20)], "UK-ENT-1"), cfg)
    assert "Albion Cloud Services Limited" in t and "10 Fleet Street" in t and "EC4Y 1AA" in t
    assert "1 Config Road" not in t


def test_09b_entity_without_address_falls_back_to_the_configuration_address(uk, caplog):
    cfg = _uk_seller(uk, entity_address=False)
    with caplog.at_level(logging.WARNING):
        t = _pdf(uk, _manual_invoice(uk, [("Support", 100, 20)], "UK-ENT-2"), cfg)
    assert "1 Config Road" in t and "Leeds" in t and "10 Fleet Street" not in t
    assert "Albion Cloud Services Limited" in t
    assert f"seller entity {uk['uk'].id} has no address" in caplog.text


def test_10_hide_tax_settings_and_compact_template_keep_every_uk_field(uk):
    cfg = _uk_seller(uk, document_prefs_applied=True, show_tax_on_invoice=False, show_tax_breakdown=False,
                     show_discount=False, invoice_template="compact", vat_number=SELLER_VAT)
    inv = _manual_invoice(uk, [("Support", 100, 20), ("Manual", 10, 0)], "UK-HIDE-1", discount_amount=D("0"))
    inv.tax_date = date(2026, 5, 30)
    uk["db"].commit()
    t = _pdf(uk, inv, cfg)
    for field in ("VAT rate", "Net amount", "Total excluding VAT", "Supplies with no VAT charged",
                  "Tax point (time of supply)", f"VAT No. {SELLER_VAT}", "UK-HIDE-1"):
        assert field in t, field
    assert _money("VAT", t)[-1] == "20.00"


def test_11_forty_lines_over_several_pages_repeat_the_header(uk):
    cfg = _uk_seller(uk)
    lines = [(f"Line {n}: managed hosting, monitoring and on-call support for production cluster {n} "
              f"including weekend cover and quarterly reviews", 123456 + n, 20 if n % 3 else 0) for n in range(40)]
    inv = _manual_invoice(uk, lines, "UK-LONG-1")
    pdf = generate_invoice_pdf(inv, uk["gb_consumer"], inv.items, cfg, uk["db"])
    pages = PdfReader(io.BytesIO(pdf)).pages
    assert len(pages) > 1
    for page in pages[:-1]:
        assert "VAT rate" in (page.extract_text() or "")
    t = _text(pdf)
    assert "Line 39" in t and _sum_check(t)


# ── Credit note ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_12_credit_note_prints_the_original_invoice_number_and_date_not_the_id(uk):
    cfg = _uk_seller(uk)
    inv = _manual_invoice(uk, [("Support", 100, 20)], "UK-ORIG-12")
    t = _note_pdf(uk, _uk_note(uk, inv), cfg)
    assert "Against invoice UK-ORIG-12 dated" in " ".join(t.split())
    assert "dated 1 June 2026" in " ".join(t.split())
    assert f"#{inv.id}" not in t and "Against Invoice" not in t


def test_12b_credit_note_prints_its_own_number_date_supplier_and_customer(uk):
    """Part A leftover (UK Part B brief): the credit note's own identifying fields, not only the original invoice's."""
    cfg = _uk_seller(uk)
    inv = _manual_invoice(uk, [("Support", 100, 20)], "UK-ORIG-12B")
    t = _note_pdf(uk, _uk_note(uk, inv, number="CN-UK-12B"), cfg)
    assert "CN-UK-12B" in t                                                  # its own number
    assert "1 July 2026" in t                          # its own issue date
    assert "Albion Cloud Services Limited" in t and "10 Fleet Street" in t and "EC4Y 1AA" in t   # supplier
    assert f"VAT No. {SELLER_VAT}" in t                                       # supplier VAT number
    assert "Test Customer" in t                                               # customer


def test_13_governed_partial_credit_after_a_rate_change_shows_the_original_rate(uk):
    cfg = _uk_seller(uk)
    db = uk["db"]
    inv = _governed_invoice(uk, [(uk["svc"], 100, 1)])
    old = uk["gb"]["rate"]
    old.status, old.superseded_at = "SUPERSEDED", NOW
    db.flush()
    published_rate(db, uk["gb"]["component"], uk["gb"]["source"], "21", date(2011, 1, 4))   # SYNTHETIC later rate
    db.commit()
    note = GovernedCreditService(db).create(uk["org"].id, uk["maker"].id, inv.id,
                                            lines=[{"invoice_item_id": inv.items[0].id, "fraction": D("0.4")}])
    t = _note_pdf(uk, note, cfg)
    assert "20%" in t and "21%" not in t
    assert _money("Total credited excluding VAT", t) == ["40.00"] and _money("VAT credited", t) == ["8.00"]


def test_14_governed_credit_across_two_rates_has_one_row_per_line_adding_up(uk):
    cfg = _uk_seller(uk)
    db, org = uk["db"], uk["org"]
    inv = _manual_invoice(uk, [("Standard support", 100, 20), ("Energy saving", 200, 5)], "UK-TWO-1")
    items = sorted(inv.items, key=lambda i: i.line_number)
    q, rows = _synthetic_quote(db, org.id, inv, [(items[0], TaxOutcome.STANDARD, "20"),
                                                 (items[1], TaxOutcome.REDUCED, "5")])
    note = _uk_note(uk, inv, "CN-TWO-1", subtotal=D("100.00"), tax_amount=D("12.50"), total_amount=D("112.50"))
    for (line, comp), base, tax in zip(rows, ("-50.00", "-50.00"), ("-10.00", "-2.50")):
        db.add(CreditNoteTaxLine(organization_id=org.id, credit_note_id=note.id, invoice_id=inv.id,
                                 tax_quote_id=q.id, tax_quote_line_id=line.id, tax_quote_component_id=comp.id,
                                 credited_base_unrounded=D(base), credited_tax_unrounded=D(tax),
                                 credited_base=D(base), credited_tax=D(tax), created_at=NOW_TS))
    db.commit()
    t = _note_pdf(uk, note, cfg)
    assert "Standard support" in t and "Energy saving" in t and "20%" in t and "5%" in t
    facts = ukdoc.credit_note_facts(db, note, cfg)
    assert len(facts.rows) == 2
    assert sum(r.net for r in facts.rows) == D("100.00") and sum(r.vat for r in facts.rows) == D("12.50")
    assert _money("Total credited excluding VAT", t) == ["100.00"] and _money("VAT credited", t) == ["12.50"]


def test_14b_rows_that_do_not_add_up_raise_under_tests(uk):
    cfg = _uk_seller(uk)
    db, org = uk["db"], uk["org"]
    inv = _manual_invoice(uk, [("Standard support", 100, 20)], "UK-BAD-1")
    q, rows = _synthetic_quote(db, org.id, inv, [(inv.items[0], TaxOutcome.STANDARD, "20")])
    note = _uk_note(uk, inv, "CN-BAD-1")                  # stored 50.00 / 10.00
    line, comp = rows[0]
    db.add(CreditNoteTaxLine(organization_id=org.id, credit_note_id=note.id, invoice_id=inv.id, tax_quote_id=q.id,
                             tax_quote_line_id=line.id, tax_quote_component_id=comp.id,
                             credited_base_unrounded=D("-40"), credited_tax_unrounded=D("-8"),
                             credited_base=D("-40.00"), credited_tax=D("-8.00"), created_at=NOW_TS))
    db.commit()
    with pytest.raises(ukdoc.UkVatDocumentError):
        _note_pdf(uk, note, cfg)


def test_15_manual_note_shows_the_single_rate_and_no_rate_for_mixed_rates(uk):
    cfg = _uk_seller(uk)
    single = _manual_invoice(uk, [("Support", 100, 20), ("Hosting", 50, 20)], "UK-ONE-RATE")
    t = _note_pdf(uk, _uk_note(uk, single, "CN-ONE"), cfg)
    assert "20%" in t and "see original invoice" not in t
    mixed = _manual_invoice(uk, [("Support", 100, 20), ("Books", 50, 0)], "UK-MIXED-RATE")
    t = _note_pdf(uk, _uk_note(uk, mixed, "CN-MIX"), cfg)
    assert "VAT rate: see original invoice" in t and "20%" not in t and "0%" not in t


def test_16_note_without_vat_against_an_invoice_with_vat_says_so(uk):
    cfg = _uk_seller(uk)
    inv = _manual_invoice(uk, [("Support", 100, 20)], "UK-NOVAT-1")
    note = _uk_note(uk, inv, "CN-NOVAT", subtotal=D("30.00"), tax_amount=D("0"), total_amount=D("30.00"))
    assert "This is not a credit note for VAT" in _note_pdf(uk, note, cfg)
    with_vat = _uk_note(uk, inv, "CN-VAT")
    assert "This is not a credit note for VAT" not in _note_pdf(uk, with_vat, cfg)


# ── Safety ───────────────────────────────────────────────────────────────────────────────────────────────────────

def test_17_credit_note_pointing_at_another_organizations_invoice_prints_nothing_from_it(uk):
    cfg = _uk_seller(uk)
    db = uk["db"]
    other = make_organization(db, code="OTHERUK", name="Other")
    other_cust = make_customer(db, other.id, code="OTHC", currency="GBP")
    foreign = make_invoice(db, other.id, other_cust.id, status=InvoiceStatus.SENT, currency="GBP",
                           invoice_number="OTHER-ORG-INV-77", total_amount="999.00")
    foreign.issue_date = date(2020, 2, 2)
    db.commit()
    own = _manual_invoice(uk, [("Support", 100, 20)], "UK-OWN-1")
    note = _uk_note(uk, own, "CN-X-ORG")
    note.invoice_id = foreign.id
    db.commit()
    t = _note_pdf(uk, note, cfg)
    assert "OTHER-ORG-INV-77" not in t and "2020" not in t and f"#{foreign.id}" not in t
    assert "Against invoice" not in t


def test_19_public_payload_keeps_every_key_and_flags_the_uk_layout(uk, db_session):
    cfg = _uk_seller(uk)
    svc = InvoiceService(uk["db"])
    inv = _governed_invoice(uk, [(uk["svc"], 100, 1)])
    data = svc.get_public_invoice(svc._public_invoice_token(inv))
    assert data["uk_vat_layout"] is True and data["seller_vat_number"] == SELLER_VAT
    assert data["total_excluding_tax"].endswith("100.00") and data["items"][0]["tax_rate_label"] == "20%"
    assert data["items"][0]["net_amount"].endswith("100.00")

    nuk = _non_uk_world(db_session, "IN")
    public = svc.get_public_invoice(svc._public_invoice_token(nuk["invoice"]))
    assert public["uk_vat_layout"] is False
    assert public["tax_point"] is None and public["total_excluding_tax"] is None and public["seller_vat_number"] is None
    keys = {"id", "invoice_number", "invoice_type", "status", "issue_date", "due_date", "paid_at", "currency",
            "subtotal", "discount_percentage", "discount_amount", "tax_amount", "shipping_amount", "round_off",
            "total_amount", "paid_amount", "balance_due", "notes", "payment_notes", "display", "seller_registration",
            "po_number", "payment_terms", "customer", "items", "company", "payment"}
    item_keys = {"line_number", "item_type", "description", "quantity", "unit_price", "discount_percentage",
                 "discount_amount", "tax_percentage", "tax_amount", "total_amount"}
    for payload in (data, public):
        assert keys <= set(payload)
        assert all(item_keys <= set(i) for i in payload["items"])


def test_20_no_tax_number_is_logged(uk, caplog):
    cfg = _uk_seller(uk, entity_address=False, vat_number=SELLER_VAT)
    buyer = uk["gb_business"]
    buyer.vat_number = "GB555666777"
    buyer.billing_address = "1 Synthetic Street, London"    # reg 14(1)(e): required to issue to a VAT-registered buyer
    uk["db"].commit()
    with caplog.at_level(logging.DEBUG):
        inv = _governed_invoice(uk, [(uk["svc"], 100, 1)], buyer=buyer)
        caplog.clear()
        _pdf(uk, inv, cfg, buyer=buyer)
        _note_pdf(uk, _uk_note(uk, inv, "CN-LOG", invoice_id=999999), cfg, buyer=buyer)
        cfg_no_vat = _uk_seller(uk, vat=None, business_registration_number="CRN-LOG-1")
        _pdf(uk, _manual_invoice(uk, [("x", 1, 20)], "UK-LOG-2"), cfg_no_vat)
    assert caplog.records, "the warnings above must have been logged"
    for secret in ("987654321", "555666777", "123456789", "CRN-LOG-1"):
        assert secret not in caplog.text
