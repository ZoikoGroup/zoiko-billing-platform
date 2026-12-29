"""Decision 3 (14 Dec): the tenant liability report and the simulated VAT/BAS preview must both count ISSUED credit notes
only. A DRAFT or APPROVED-but-unissued credit note reduces neither figure. DRAFT - pending Tax Lead review."""
from datetime import date, datetime, timezone
from decimal import Decimal

from app.modules.billing.services.credit_note_service import CreditNoteService
from app.modules.tax import liability_report, pilot_service
from app.modules.tax.certification_models import TaxCertificationScope
from app.modules.tax.governed_credit_service import GovernedCreditService
from tests.test_tax_phase3b_packs import draft, issue, quote, uk, w  # noqa: F401  (fixtures and helpers)
import pytest

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

D = Decimal


def _both(db, org, scope_id, inv, note_day):
    rep = liability_report.liabilities(db, org, date(2026, 1, 1), date(2026, 12, 31))
    row = next(r for r in rep["rows"] if r["currency"] == "GBP")
    start, end = min(inv.issue_date, note_day), max(inv.issue_date, note_day)
    cur = pilot_service.filing_preview(db, scope_id, start, end)["by_currency"]["GBP"]
    return D(row["tax_credited"]), D(row["net_liability"]), cur["credit_notes"], D(cur["boxes"]["box1"])


def test_report_and_preview_agree_credit_notes_count_only_once_issued(uk):
    db, org = uk["db"], uk["org"].id
    inv = draft(uk, [(uk["svc"], "100.00", 1)], entity=uk["uk"], buyer=uk["gb_consumer"], currency="GBP")
    quote(uk, inv)
    issue(uk, inv)
    db.refresh(inv)
    tax = D(inv.tax_amount)
    now = datetime.now(timezone.utc)
    scope = TaxCertificationScope(scope_key="AGREE-GB", title="agree", seller_ref=uk["uk"].entity_code, seller_entity_id=uk["uk"].id,
                                  jurisdiction_code="GB", scenario="domestic services", tax_route="native", payment_model="none",
                                  pack_version="GB-VAT-DOMESTIC-SERVICES", created_at=now, updated_at=now)
    db.add(scope)
    db.commit()

    note = GovernedCreditService(db).create(org, uk["maker"].id, inv.id,
                                            lines=[{"invoice_item_id": i.id, "fraction": D("0.5")} for i in inv.items])
    assert note.status.name == "DRAFT"
    cns = CreditNoteService(db)

    # DRAFT: neither counts it.
    credited, net, n_prev, box1 = _both(db, org, scope.id, inv, note.issue_date or inv.issue_date)
    assert (credited, net, n_prev, box1) == (D("0"), tax, 0, tax)

    # APPROVED but not issued: still neither (this is the disagreement the dry run found).
    cns.approve_credit_note(note.id, org, uk["checker"].id, reason="Checked and agreed")
    db.refresh(note)
    assert note.status.name == "APPROVED"
    credited, net, n_prev, box1 = _both(db, org, scope.id, inv, note.issue_date or inv.issue_date)
    assert (credited, net, n_prev, box1) == (D("0"), tax, 0, tax)

    # ISSUED: both count it, and they agree.
    cns.issue_credit_note(note.id, org, uk["maker"].id)
    db.refresh(note)
    assert note.status.name == "ISSUED" and note.tax_amount > 0
    credited, net, n_prev, box1 = _both(db, org, scope.id, inv, note.issue_date)
    assert credited == D(note.tax_amount) and net == tax - D(note.tax_amount)
    assert n_prev == 1 and box1 == net
