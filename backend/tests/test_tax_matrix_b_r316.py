"""Acceptance-matrix gap closers (8 Dec 2026, Task 2). SQLite, service level, TEST-ONLY rule pack.

D03-T10 / ARCH-T19 / C04-T10-stale   every relevant input change makes the quote unusable at finalize
D03-T19 / C04-T24                    a credit note keeps the original tax basis after a rate change, and names it
D03-T20 / C04-T30                    a committed invoice's tax record reads back identically after the rules move on
C04-T25                              the tax point, not the payment date, fixes the tax
D03-R01 (all six flags)              an adjacent seller / market / scenario / pack / route is a new scope for every flag
D03-T02 (unknown status held)        an authority answer of UNAVAILABLE on a buyer tax id is held, never zero-rated
"""
import hashlib
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.modules.billing.models import InvoiceStatus
from app.modules.tax import certification_resolver as resolver
from app.modules.tax.certification_models import (
    FLAG_COLUMNS,
    CapabilityFlag,
    GateResult,
    ReleaseGate,
    ScopeState,
    TaxCertificationGate,
    TaxCertificationScope,
)
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.determination_service import view_quote
from app.modules.tax.enums import AddressRole, TaxQuoteStatus, VerificationStatus
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.issuance_gate import TaxIssuanceBlocked
from app.modules.tax.quote_models import CreditNoteTaxLine, TaxQuote
from tests.conftest import make_customer, make_payment
from tests.test_tax_phase3a_governed import (
    NOW,
    build_world,
    buyer,
    draft,
    finalize,
    quote,
    registry_rate,
)

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")


@pytest.fixture()
def w(db_session):
    return build_world(db_session, org_code="MB316")


# ── D03-T10 / ARCH-T19: every relevant change makes the quote stale ─────────────────────────────

def _change_address(w, inv):
    cust = inv.customer if hasattr(inv, "customer") and inv.customer is not None else w["customer"]
    BuyerEvidenceService(w["db"]).record_address(w["org"].id, w["maker"].id, w["customer"].id, role=AddressRole.BILLING,
                                                 country_code="GB", subdivision_code="SCT")


def _change_discount(w, inv):
    inv.discount_percentage = Decimal("10")
    w["db"].commit()


def _change_tax_date(w, inv):
    inv.tax_date = date(2026, 6, 2)
    w["db"].commit()


def _change_price(w, inv):
    inv.items[0].unit_price = Decimal("150")
    w["db"].commit()


def _change_inclusive_flag(w, inv):
    inv.items[0].is_tax_inclusive = True
    w["db"].commit()


def _verification_outcome_changes(w, inv):
    tid = w["customer"].id
    row = BuyerEvidenceService(w["db"]).list_tax_ids(w["org"].id, tid)[0] if hasattr(BuyerEvidenceService, "list_tax_ids") else None
    from app.modules.tax.models import CustomerTaxId
    row = w["db"].query(CustomerTaxId).filter(CustomerTaxId.customer_id == tid).first()
    BuyerEvidenceService(w["db"]).record_verification(w["org"].id, w["maker"].id, row.id,
                                                      status=VerificationStatus.NOT_VALID, method="fixture",
                                                      response={"valid": False})


TRIGGERS = [
    ("buyer address changes", _change_address),
    ("document discount changes", _change_discount),
    ("tax date changes", _change_tax_date),
    ("unit price changes", _change_price),
    ("inclusive flag changes", _change_inclusive_flag),
    ("buyer tax id verification outcome changes", _verification_outcome_changes),
]


@pytest.mark.parametrize("name,change", TRIGGERS, ids=[t[0] for t in TRIGGERS])
def test_d03_t10_a_changed_relevant_input_makes_the_quote_unusable_at_finalize(w, name, change):
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    q = quote(w, inv)
    change(w, inv)
    with pytest.raises(TaxIssuanceBlocked):
        finalize(w, inv)
    assert inv.status == InvoiceStatus.DRAFT, "a stale quote must not issue the invoice"
    w["db"].refresh(q)
    assert q.status != TaxQuoteStatus.COMMITTED and not q.committed_at


def test_d03_t10_a_fresh_quote_after_the_change_issues_and_the_old_one_is_never_reused(w):
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    old = quote(w, inv)
    inv.discount_percentage = Decimal("10")
    w["db"].commit()
    with pytest.raises(TaxIssuanceBlocked):
        finalize(w, inv)
    fresh = quote(w, inv)
    assert fresh.id != old.id
    finalize(w, inv)
    w["db"].refresh(old)
    assert inv.status == InvoiceStatus.SENT and old.committed_at is None and fresh.committed_at is not None
    assert fresh.subtotal - fresh.discount_amount != old.subtotal - old.discount_amount     # the new facts were used


# ── D03-T19 / C04-T24: credit note after a rate change ──────────────────────────────────────────

def test_d03_t19_credit_names_the_original_quote_and_components_after_a_rate_change(w):
    unverified = buyer(w, verified=False, code="T19")
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=unverified)
    q = quote(w, inv)
    finalize(w, inv)
    qv_before = view_quote(q)
    w["rate"].status = "SUPERSEDED"
    w["rate"].superseded_at = NOW
    registry_rate(w["db"], w["component"], "25", date(2011, 1, 4))
    w["db"].commit()
    note = GovernedCreditService(w["db"]).create(w["org"].id, w["maker"].id, inv.id,
                                                 lines=[{"invoice_item_id": inv.items[0].id, "fraction": "0.5"}])
    rows = w["db"].query(CreditNoteTaxLine).filter(CreditNoteTaxLine.credit_note_id == note.id).all()
    assert rows, "a governed credit note records a tax line per credited component"
    for r in rows:
        assert r.tax_quote_id == q.id and r.invoice_id == inv.id                      # the lawful basis is the ORIGINAL quote
    assert note.tax_amount == Decimal("10.00"), "half of the original 20.00 tax, not 25% of the new rate"
    assert -sum(r.credited_tax for r in rows) == note.tax_amount
    w["db"].refresh(q)
    assert view_quote(q) == qv_before, "crediting never changes the original quote"


def test_d03_t19_a_refund_is_recorded_separately_and_does_not_change_the_credit_tax(w):
    unverified = buyer(w, verified=False, code="T19R")
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=unverified)
    quote(w, inv)
    finalize(w, inv)
    note = GovernedCreditService(w["db"]).create(w["org"].id, w["maker"].id, inv.id,
                                                 lines=[{"invoice_item_id": inv.items[0].id, "fraction": "0.5"}])
    tax_before = note.tax_amount
    pay = make_payment(w["db"], w["org"].id, unverified.id, amount="120.00", payment_number="PAY-T19", currency="GBP")
    w["db"].commit()
    assert pay.id is not None and note.tax_amount == tax_before         # a payment/refund row has no path to the credit's tax


# ── D03-T20 / C04-T30: historical record reads back identically ─────────────────────────────────

def test_d03_t20_a_committed_invoice_reads_back_identically_after_rate_pack_and_provider_updates(w):
    unverified = buyer(w, verified=False, code="T20")
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=unverified)
    q = quote(w, inv)
    finalize(w, inv)
    before = (view_quote(q), inv.tax_amount, inv.total_amount, inv.tax_quote_id)
    # the world moves on: a new rate version, the old one superseded, a new quote for another document
    w["rate"].status = "SUPERSEDED"
    w["rate"].superseded_at = NOW
    registry_rate(w["db"], w["component"], "25", date(2011, 1, 4))
    w["db"].commit()
    other = draft(w, [(w["svc_product"], 100, 1, False)], customer=unverified, tax_date=date(2026, 6, 1))
    q_other = quote(w, other)
    assert q_other.tax_amount != q.tax_amount, "the new rate really applies to NEW documents"
    w["db"].refresh(q)
    w["db"].refresh(inv)
    after = (view_quote(q), inv.tax_amount, inv.total_amount, inv.tax_quote_id)
    assert after == before


def test_d03_t20_the_tax_record_has_no_dependence_on_a_later_registry_state(w):
    """The persisted quote stores the rate it used (percent, source, version id); a reader needs no registry lookup."""
    unverified = buyer(w, verified=False, code="T20B")
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=unverified)
    q = quote(w, inv)
    comp = q.lines[0].components[0]
    assert comp.rate_percent == Decimal("20") and comp.rate_source and comp.rate_version_id is not None
    assert q.context_fingerprint and q.document_hash


# ── C04-T25: tax point, not payment date ────────────────────────────────────────────────────────

def test_c04_t25_the_tax_point_fixes_the_rate_whatever_the_payment_date(w):
    unverified = buyer(w, verified=False, code="T25")
    # the rate changes on 2026-07-01; the invoice's tax point is 2026-06-01; payment arrives later
    w["rate"].status = "SUPERSEDED"
    w["rate"].superseded_at = NOW
    registry_rate(w["db"], w["component"], "20", date(2011, 1, 4), valid_to=date(2026, 6, 30))
    registry_rate(w["db"], w["component"], "25", date(2026, 7, 1))
    w["db"].commit()
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=unverified, tax_date=date(2026, 6, 1))
    q = quote(w, inv)
    finalize(w, inv)
    pay = make_payment(w["db"], w["org"].id, unverified.id, amount="120.00", payment_number="PAY-T25", currency="GBP")
    pay.payment_date = date(2026, 8, 15)
    w["db"].commit()
    w["db"].refresh(inv)
    assert q.tax_amount == Decimal("20.00") and inv.tax_amount == Decimal("20.00"), "tax at the tax point (20%), not the payment month (25%)"
    later = draft(w, [(w["svc_product"], 100, 1, False)], customer=unverified, tax_date=date(2026, 8, 15))
    assert quote(w, later).tax_amount == Decimal("25.00"), "a document whose tax point is in August uses the new rate"


# ── D03-R01 for every flag ──────────────────────────────────────────────────────────────────────

PARTS = dict(seller_entity_id=7, jurisdiction_code="GB", scenario="b2c_services", tax_route="native_rule_pack",
             fx_policy="none", payment_model="none", document_capability="standard_invoice", pack_version="p@1")

ADJACENT = [
    {"seller_entity_id": 8}, {"jurisdiction_code": "AU"}, {"scenario": "b2b_services"}, {"tax_route": "provider"},
    {"pack_version": "p@2"}, {"payment_model": resolver.PAYMENT_STRIPE_DIRECT},
    {"document_capability": "none"}, {"fx_policy": "policy:3"}, {"registration_entity_id": 99},
]


def _live(db, flag):
    key = hashlib.sha256(str(uuid.uuid4()).encode()).hexdigest()
    now = datetime.now(timezone.utc)
    scope = TaxCertificationScope(scope_key=key, title="r01", seller_ref="••••1234", state=ScopeState.LIVE,
                                  created_at=now, updated_at=now, registration_entity_id=None,
                                  **{k: v for k, v in PARTS.items()}, **{FLAG_COLUMNS[flag.name]: True})
    for gate in ReleaseGate:
        scope.gates.append(TaxCertificationGate(gate=gate, result=GateResult.PASS, evidence_ref=f"EV-{gate.name}",
                                                signed_by=1, signed_at=now, expires_at=now + timedelta(days=60)))
    db.add(scope)
    db.commit()
    return scope


@pytest.mark.parametrize("flag", [f.name for f in CapabilityFlag])
def test_d03_r01_only_the_exact_scope_and_flag_is_allowed_for_every_flag(db_session, flag):
    _live(db_session, CapabilityFlag[flag])
    exact = resolver.resolve_scope(db_session, capability=CapabilityFlag[flag], **PARTS)
    assert exact.allowed, (flag, exact.reason_code)
    for over in ADJACENT:
        d = resolver.resolve_scope(db_session, capability=CapabilityFlag[flag], **{**PARTS, **over})
        assert not d.allowed and d.reason_code == "CERT_NO_SCOPE", (flag, over, d.reason_code)
    for other in CapabilityFlag:                                # a scope certified for one capability grants nothing else
        if other.name != flag:
            d = resolver.resolve_scope(db_session, capability=other, **PARTS)
            assert not d.allowed, (flag, "also allowed", other.name)


# ── D03-T02 (unknown status held) ──────────────────────────────────────────────────────────────

def test_d03_t02_an_unavailable_authority_answer_on_the_buyer_id_is_held_never_zero_rated(w):
    unavailable = make_customer(w["db"], w["org"].id, code="T02U", email="t02u@buyer.example")
    ev = BuyerEvidenceService(w["db"])
    ev.record_address(w["org"].id, w["maker"].id, unavailable.id, role=AddressRole.BILLING, country_code="GB",
                      subdivision_code="ENG")
    tid = ev.add_tax_id(w["org"].id, w["maker"].id, unavailable.id, value="GB123456789")
    ev.record_verification(w["org"].id, w["maker"].id, tid.id, status=VerificationStatus.UNAVAILABLE, method="fixture",
                           response={"error": "timeout"})
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=unavailable)
    q = quote(w, inv)
    # not a zero-rated result and not a silent consumer treatment: either held for review or taxed as the engine's rule
    # allows for an UNVERIFIED id, and the hold reason is recorded.
    assert q.tax_amount != Decimal("0.00") or q.status != TaxQuoteStatus.CALCULATED
    issues = [i.get("code") for i in (q.issues or [])] + [i.get("code") for i in (q.warnings or [])]
    assert "TAX_ID_VERIFICATION_UNAVAILABLE" in issues
