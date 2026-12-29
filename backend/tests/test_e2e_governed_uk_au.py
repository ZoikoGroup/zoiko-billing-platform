"""Part 5 (14 Dec, tax): end-to-end governed dry run for UK and AU on DRAFT packs, synthetic tenant, test database only.

quote -> invoice issue -> PDF with tax numbers -> partial credit note -> tenant liability report -> simulated VAT return /
BAS preview -> accounting export v2 manifest, asserting the numbers tie out at every step.

The packs are published here by test setup only (never a migration or seed). The rates in this world are FIXTURES
(UK 20 is quoted in the source register; the AU figure is a fixture that engineering could not verify against the ATO
page, which refused automated access): this proves the flow ties out, not that any rate is legally right.
DRAFT - pending Tax Lead review."""
import io
import json
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pypdf import PdfReader

from app.modules.billing.models import CreditNote
from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.billing.services.accounting_export_v2 import ExportV2
from app.modules.billing.services.pdf_service import generate_invoice_pdf
from app.modules.tax import liability_report, pilot_service
from app.modules.tax.certification_models import TaxCertificationScope
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.enums import TaxQuoteStatus
from tests.test_tax_phase3b_packs import au, draft, issue, quote, uk, w  # noqa: F401  (fixtures and helpers)

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

D = Decimal


def _pdf_text(inv, customer, db):
    pdf = generate_invoice_pdf(inv, customer, list(inv.items), db=db)
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def _scope(db, entity, code, pack):
    s = TaxCertificationScope(scope_key=f"E2E-{code}", title=f"E2E {code}", seller_ref=entity.entity_code, seller_entity_id=entity.id,
                              jurisdiction_code=code, scenario="domestic services", tax_route="native", payment_model="none",
                              pack_version=pack, created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc))
    db.add(s)
    db.commit()
    return s


def _run_market(w, *, entity, buyer, currency, pack, code, net_lines, expect_tax, expect_total, boxes, tax_box_key):
    db, org = w["db"], w["org"].id
    inv = draft(w, [(w["svc"], n, 1) for n in net_lines], entity=entity, buyer=buyer, currency=currency)
    q = quote(w, inv)
    assert q.status == TaxQuoteStatus.QUOTED, (q.refusal_code, q.refusal_reason)
    assert q.engine_name == pack and q.tax_amount == expect_tax and q.total_amount == expect_total
    issue(w, inv)
    db.refresh(inv)
    assert (inv.tax_amount, inv.total_amount) == (expect_tax, expect_total) and inv.tax_quote_id == q.id

    text = _pdf_text(inv, buyer, db)                                    # the PDF carries the stored numbers
    assert f"{expect_tax:.2f}" in text and f"{expect_total:.2f}" in text, text[:400]

    credits = GovernedCreditService(db)
    note = credits.create(org, w["maker"].id, inv.id, reason="Price corrected",
                          lines=[{"invoice_item_id": i.id, "fraction": D("0.4")} for i in inv.items])
    db.refresh(inv)
    assert note.tax_amount > 0 and note.tax_amount < inv.tax_amount
    assert note.status.name == "DRAFT"                       # a credit note is not a liability reduction until it is issued
    cns = CreditNoteService(db)
    cns.approve_credit_note(note.id, org, w["checker"].id, reason="Checked and agreed")  # separation of duties: a different person approves
    cns.issue_credit_note(note.id, org, w["maker"].id)
    db.refresh(note)
    assert note.status.name == "ISSUED"
    credit_tax, credit_net = note.tax_amount, note.subtotal

    rep = liability_report.liabilities(db, org, date(2026, 1, 1), date(2026, 12, 31))
    row = next(r for r in rep["rows"] if r["currency"] == currency)
    assert D(row["tax_collected"]) == expect_tax and D(row["tax_credited"]) == credit_tax
    assert D(row["net_liability"]) == expect_tax - credit_tax                              # the report ties to the documents

    scope = _scope(db, entity, code, pack)
    start = min(inv.issue_date, note.issue_date)
    prev = pilot_service.filing_preview(db, scope.id, start, max(inv.issue_date, note.issue_date))
    assert prev["submitted"] is False and prev["box_mapping"]["status"] == pilot_service.PENDING_BOX_MAPPING
    cur = prev["by_currency"][currency]
    assert cur["invoices"] == 1 and cur["credit_notes"] == 1
    assert D(cur["boxes"][tax_box_key]) == expect_tax - credit_tax

    out = ExportV2(db).build(org, w["maker"].id, start, max(inv.issue_date, note.issue_date))
    assert out["nothing_to_export"] is False
    docs = {r["record_type"]: r for r in __import__("csv").DictReader(io.StringIO(out["files"]["documents.csv"].decode()))
            if r["currency"] == currency}
    assert D(docs["invoice"]["tax"]) == expect_tax and D(docs["credit_note"]["tax"]) == credit_tax
    comps = list(__import__("csv").DictReader(io.StringIO(out["files"]["tax_components.csv"].decode())))
    inv_comp = sum(D(c["amount"]) for c in comps if c["document_type"] == "invoice" and c["document_id"] == str(inv.id))
    cn_comp = sum(D(c["amount"]) for c in comps if c["document_type"] == "credit_note" and c["document_id"] == str(note.id))
    assert inv_comp == expect_tax and abs(cn_comp) == credit_tax                           # components tie to the headers
    assert out["manifest"]["counts"]["documents"] >= 2 and out["manifest"]["posted_to_zoikosuite"] is False
    return {"tax": expect_tax, "credit_tax": credit_tax, "net_liability": expect_tax - credit_tax, "credit_net": credit_net}


def test_uk_flow_ties_out(uk):
    r = _run_market(uk, entity=uk["uk"], buyer=uk["gb_consumer"], currency="GBP", pack="GB-VAT-DOMESTIC-SERVICES", code="GB",
                    net_lines=["33.33", "33.33", "33.34"], expect_tax=D("20.01"), expect_total=D("120.00") + D("0.01"),
                    boxes=None, tax_box_key="box1")
    assert r["net_liability"] == r["tax"] - r["credit_tax"]


def test_au_flow_ties_out(au):
    au["au"].primary_tax_id = "51824753556"          # an Australian tax invoice needs the seller's ABN (28 Dec 2026)
    au["db"].commit()
    r = _run_market(au, entity=au["au"], buyer=au["au_buyer"], currency="AUD", pack="AU-GST-DOMESTIC-SERVICES", code="AU",
                    net_lines=["33.33", "33.33", "33.33"], expect_tax=D("10.00"), expect_total=D("109.99"),
                    boxes=None, tax_box_key="1A")
    assert r["net_liability"] == r["tax"] - r["credit_tax"]


def test_nothing_in_the_flow_is_a_migration_or_seed():
    import pathlib
    for p in (pathlib.Path(__file__).resolve().parent.parent / "alembic" / "versions").glob("*.py"):
        assert "DRAFT-UK" not in p.read_text(encoding="utf-8", errors="ignore")


# ── the two fixtures reserved for this run (DRAFT-UK-002 and DRAFT-UK-008) ──
from pathlib import Path  # noqa: E402
from tests.test_golden_draft_uk_au import FIXTURES  # noqa: E402
from tests.test_tax_phase3b_packs import NOW, published_rate  # noqa: E402


def test_draft_uk_002_inclusive_price_extracts_the_tax(uk):
    fx, db = FIXTURES["DRAFT-UK-002"], uk["db"]
    inv = draft(uk, [(uk["svc"], fx["e2e"]["gross"], 1)])
    for item in inv.items:
        item.is_tax_inclusive = True
    db.commit()
    q = quote(uk, inv)
    assert q.status == TaxQuoteStatus.QUOTED, (q.refusal_code, q.refusal_reason)
    exp = fx["expected"]
    assert (q.subtotal, q.tax_amount, q.total_amount) == (D(exp["net"]), D(exp["tax"]), D(exp["gross"]))


def test_draft_uk_008_credit_uses_the_original_basis_after_a_rate_change(uk):
    fx, db = FIXTURES["DRAFT-UK-008"], uk["db"]
    inv = draft(uk, [(uk["svc"], fx["e2e"]["invoice_net"], 1)], buyer=uk["gb_consumer"])
    quote(uk, inv)
    issue(uk, inv)
    old = uk["gb"]["rate"]
    old.status, old.superseded_at = "SUPERSEDED", NOW
    db.flush()
    published_rate(db, uk["gb"]["component"], uk["gb"]["source"], "21", date(2011, 1, 4))       # SYNTHETIC later rate
    db.commit()
    net_fraction = D(fx["e2e"]["credit_net"]) / D(fx["e2e"]["invoice_net"])
    note = GovernedCreditService(db).create(uk["org"].id, uk["maker"].id, inv.id,
                                            lines=[{"invoice_item_id": inv.items[0].id, "fraction": net_fraction}])
    assert note.tax_amount == abs(D(fx["expected"]["credit_tax"]))        # 8.00 (20% of 40.00), not 8.40
