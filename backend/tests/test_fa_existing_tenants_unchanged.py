"""Existing tenants are unaffected (16 Dec 2026, Part 4): with the checker rules switched to enforce, registrations that
were recorded before the switch stay effective, and the tax result of an identical invoice is byte-for-byte the same,
with and without a Finance Approver in the tenant."""
import json

import pytest

from app.config import settings
from tests.test_finance_checker import _fa, _issued
from tests.test_tax_phase3a_governed import w as gw  # noqa: F401

CHECKER_ACTIONS = ("tax_activation.checker", "debit_note.approval", "tax_adjustment.approval",
                   "export_setup.approval")


def _tax_fingerprint(db, inv) -> str:
    from app.modules.tax.quote_models import TaxQuote, TaxQuoteComponent, TaxQuoteLine

    quote = db.get(TaxQuote, inv.tax_quote_id)
    lines = db.query(TaxQuoteLine).filter(TaxQuoteLine.tax_quote_id == quote.id).order_by(TaxQuoteLine.line_number).all()
    comps = db.query(TaxQuoteComponent).filter(TaxQuoteComponent.tax_quote_id == quote.id).order_by(TaxQuoteComponent.id).all()
    return json.dumps({
        "currency": quote.currency, "total": str(inv.total_amount), "tax": str(inv.tax_amount),
        "lines": [[l.line_number, l.outcome, str(l.taxable_base), str(l.tax_amount), str(l.line_total)] for l in lines],
        "components": [[c.component_code, c.rate_source, str(c.rate_percent), str(c.tax_amount)] for c in comps]}, sort_keys=True)


@pytest.mark.parametrize("with_finance_approver", [True, False])
def test_tax_result_is_identical_before_and_after_the_checker_rules_are_enforced(gw, monkeypatch, with_finance_approver):
    _fa(gw, active=with_finance_approver)
    before = _issued(gw)                                        # the registration already exists: recorded before the switch
    fingerprint_before = _tax_fingerprint(gw["db"], before)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {a: "enforce" for a in CHECKER_ACTIONS})
    after = _issued(gw)
    assert _tax_fingerprint(gw["db"], after) == fingerprint_before
    assert json.loads(fingerprint_before)["components"]      # a real tax amount was compared, not two empty results


def test_a_registration_recorded_before_there_was_a_finance_approver_stays_effective(gw):
    """Item 212: only what is recorded or changed from now on waits. The label says that nobody in the organization checked it."""
    from datetime import date

    from app.modules.tax.tenant_approvals import registration_approved_by
    from app.modules.tax.tenant_tax_service import TenantTaxService

    _fa(gw, active=False)
    reg = TenantTaxService(gw["db"]).create_registration(
        gw["org"].id, gw["maker"].id, seller_entity_id=gw["entity"].id, jurisdiction_id=gw["gb"].id, tax_type_id=gw["vat"].id,
        registration_number="GB980780684", valid_from=date(2020, 1, 1))
    _fa(gw)
    assert reg.check_state is None and reg.status.name == "ACTIVE"
    assert TenantTaxService.registration_valid_on(reg, date(2026, 6, 1)) == []
    assert registration_approved_by(reg)["how"] == "no_check" and "No tenant check" in registration_approved_by(reg)["label"]
