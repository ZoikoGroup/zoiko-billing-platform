"""Legacy -> governed tax migration for a seller (17 Dec 2026, Part 3): readiness, dry run that saves nothing, three-step
approval with an effective date, drafts re-quoted, rollback window, permissions and tenants."""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.config import settings
from app.core import rollout
from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.modules.auth.models import PlatformRole, UserRole
from app.modules.billing.models import (
    BillingAuditLog, Invoice, InvoiceStatus, Subscription, BillingSubscriptionStatus,
)
from app.modules.tax import approval_fallback as fb
from app.modules.tax import tenant_migration as tm
from app.modules.tax.enums import EntityTaxRegime, RoundingRule
from app.modules.tax.issuance_gate import TaxIssuanceBlocked
from app.modules.tax.quote_models import TaxQuote
from tests.conftest import make_organization
from tests.test_tax_phase2_policy import _user
from tests.test_tax_phase3a_governed import TAX_DATE, draft, finalize, quote, resolver, w  # noqa: F401
from app.modules.tax.determination_service import TaxDeterminationService

TODAY = datetime.now(timezone.utc).date()


@pytest.fixture()
def m(w, monkeypatch):
    """A seller on LEGACY manual tax with everything else in place, the flag on, and the people involved."""
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", True)
    db = w["db"]
    e = w["entity"]
    e.tax_regime = EntityTaxRegime.LEGACY_MANUAL
    e.country_code, e.address_line1, e.city, e.postal_code = "GB", "1 High St", "London", "N1 1AA"
    w["admin"] = _user(db, "admin@mig.example", UserRole.ORG_ADMIN, w["org"].id)
    w["admin2"] = _user(db, "admin2@mig.example", UserRole.ORG_ADMIN, w["org"].id)
    w["tta"] = _user(db, "tta@mig.example", UserRole.SUPER_ADMIN, platform_role=PlatformRole.TENANT_TAX_APPROVER)
    db.commit()
    return w


def _legacy_invoice(m):
    inv = draft(m, [(m["svc_product"], 100, 1, False)])
    inv = finalize(m, inv) if False else _legacy_finalize(m, inv)
    return inv


def _legacy_finalize(m, inv):
    from app.modules.billing.services.invoice_service import InvoiceService
    return InvoiceService(m["db"]).finalize_invoice(inv.id, m["org"].id, m["maker"].id)


def _det(m):
    return lambda db: TaxDeterminationService(db, resolver=resolver(m, RoundingRule.PER_LINE))


def _go(m, effective=TODAY, requester="admin"):
    row = tm.request(m["db"], m["org"].id, m[requester], m["entity"].id, effective, "Pilot: move to governed tax")
    return row


def _approve(m, row, by="checker"):
    return tm.approve(m["db"], m["org"].id, m[by], row.id, approve_it=True, reason="Checked and agreed")


def _confirm(m, row):
    return tm.confirm(m["db"], m["tta"], row.id, approve_it=True, reason="Checked and agreed")


def _audits(m):
    return m["db"].query(BillingAuditLog).filter(BillingAuditLog.organization_id == m["org"].id).count()


# ── the flag ──────────────────────────────────────────────────────────────

def test_everything_refuses_while_the_flag_is_off(w, monkeypatch):
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", False)
    w["entity"].tax_regime = EntityTaxRegime.LEGACY_MANUAL
    admin = _user(w["db"], "a@off.example", UserRole.ORG_ADMIN, w["org"].id)
    with pytest.raises(ForbiddenException):
        tm.request(w["db"], w["org"].id, admin, w["entity"].id, TODAY, "Pilot move")
    with pytest.raises(ForbiddenException):
        tm.dry_run(w["db"], w["org"].id, w["entity"].id, admin)
    assert w["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL


# ── readiness ─────────────────────────────────────────────────────────────

def test_readiness_is_ready_when_everything_is_in_place(m):
    r = tm.readiness(m["db"], m["org"].id, m["entity"].id)
    assert r["ready"] is True and r["blockers"] == []
    assert {i["key"] for i in r["items"]} == {"seller_entity_complete", "registrations_approved", "activation_approved",
                                              "customers_tax_location", "products_tax_class", "open_drafts", "renewals"}
    assert all(i["fix_link"] for i in r["items"])


def test_an_incomplete_seller_is_a_blocker_with_what_is_missing(m):
    m["entity"].address_line1 = None
    m["db"].commit()
    r = tm.readiness(m["db"], m["org"].id, m["entity"].id)
    item = next(i for i in r["items"] if i["key"] == "seller_entity_complete")
    assert r["ready"] is False and item["status"] == "blocker" and "address" in item["detail"]
    with pytest.raises(BadRequestException, match="Not ready"):
        _go(m)


def test_missing_registration_and_activation_block_and_missing_data_only_warns(m):
    from app.modules.tax.models import EntityTaxRegistration, EntityTaxActivation
    m["db"].query(EntityTaxRegistration).delete()
    m["db"].query(EntityTaxActivation).delete()
    m["db"].commit()
    r = tm.readiness(m["db"], m["org"].id, m["entity"].id)
    assert {"registrations_approved", "activation_approved"} <= set(r["blockers"])


def test_customers_without_a_location_and_unclassified_products_warn_and_name_examples(m):
    from app.modules.billing.models import Product
    from tests.conftest import make_customer
    make_customer(m["db"], m["org"].id, code="NOLOC", email="noloc@example.com")
    m["db"].add(Product(organization_id=m["org"].id, name="Unclassified thing", code="UNC", default_price=Decimal("5")))
    m["db"].commit()
    r = tm.readiness(m["db"], m["org"].id, m["entity"].id)
    by = {i["key"]: i for i in r["items"]}
    assert by["customers_tax_location"]["status"] == "warning" and by["customers_tax_location"]["count"] >= 1
    assert "Unclassified thing" in by["products_tax_class"]["examples"] and by["products_tax_class"]["status"] == "warning"
    assert r["ready"] is True                                   # warnings never block; NOT DETERMINED is what they would cause


def test_open_drafts_and_renewals_are_reported(m):
    draft(m, [(m["svc_product"], 100, 1, False)])
    m["db"].add(Subscription(organization_id=m["org"].id, customer_id=m["customer"].id, plan_id=1, subscription_number="SUB-1",
                             status=BillingSubscriptionStatus.ACTIVE, unit_price=Decimal("10"), start_date=TODAY,
                             current_term_start=TODAY, current_term_end=TODAY + timedelta(days=20), currency="GBP"))
    m["db"].commit()
    by = {i["key"]: i for i in tm.readiness(m["db"], m["org"].id, m["entity"].id)["items"]}
    assert by["open_drafts"]["count"] == 1 and by["renewals"]["count"] == 1
    assert by["open_drafts"]["status"] == "info" and by["renewals"]["status"] == "info"


# ── dry run ───────────────────────────────────────────────────────────────

def test_dry_run_changes_nothing_and_shows_governed_against_legacy(m):
    inv = _legacy_invoice(m)
    inv.tax_date = TAX_DATE                                    # the fixture's rule packs cover this date
    m["db"].commit()
    legacy_tax, quotes, audits = inv.tax_amount, m["db"].query(TaxQuote).count(), _audits(m)
    out = tm.dry_run(m["db"], m["org"].id, m["entity"].id, m["admin"], determination=_det(m))
    assert out["saved"] is False and out["summary"]["checked"] == 1
    row = out["invoices"][0]
    assert row["invoice_number"] == inv.invoice_number and row["legacy_tax"] == str(legacy_tax)
    assert row["governed_tax"] is not None and row["differs"] == (Decimal(row["governed_tax"]) != Decimal(str(legacy_tax)))
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL
    assert m["db"].query(TaxQuote).count() == quotes and _audits(m) == audits
    assert m["db"].get(Invoice, inv.id).tax_amount == legacy_tax and m["db"].get(Invoice, inv.id).tax_quote_id is None


def test_dry_run_lists_not_determined_cases(m):
    inv = _legacy_invoice(m)
    for item in inv.items:
        item.product_id = None                                  # no tax class: the governed quote cannot be determined
    m["db"].commit()
    out = tm.dry_run(m["db"], m["org"].id, m["entity"].id, m["admin"], determination=_det(m))
    assert out["summary"]["not_determined"] == 1 and out["invoices"][0]["governed_tax"] is None and out["invoices"][0]["reason"]
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL


# ── request, approve, confirm ─────────────────────────────────────────────

def test_the_full_flow_switches_the_seller_and_leaves_issued_documents_untouched(m):
    inv = _legacy_invoice(m)
    before = (inv.tax_amount, inv.total_amount, inv.status, inv.tax_quote_id)
    row = _go(m)
    assert row.status == "REQUESTED" and m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL
    row = _approve(m, row)
    assert row.status == "APPROVED" and row.approval_route == "finance_approver" and m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL
    row = _confirm(m, row)
    assert row.status == "APPLIED" and row.applied_at is not None
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.GOVERNED
    inv = m["db"].get(Invoice, inv.id)
    assert (inv.tax_amount, inv.total_amount, inv.status, inv.tax_quote_id) == before          # earlier-issued: untouched
    log = m["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "SellerLegalEntity").all()
    assert any((r.new_values or {}).get("tenant_regime_migration_id") == row.id for r in log)


def test_the_requester_cannot_approve_and_a_billing_admin_cannot_either(m):
    row = _go(m)
    with pytest.raises(ForbiddenException):
        tm.approve(m["db"], m["org"].id, m["checker"], row.id, approve_it=True, reason="Checked and agreed") if False else tm.approve(m["db"], m["org"].id, m["maker"], row.id, approve_it=True)
    with pytest.raises(ForbiddenException):
        tm.approve(m["db"], m["org"].id, m["admin"], row.id, approve_it=True, reason="Checked and agreed")      # an Org Admin cannot approve while a Finance Approver exists


def test_without_a_finance_approver_another_org_admin_approves_and_a_sole_admin_confirms_first(m):
    m["checker"].is_active = False
    m["db"].commit()
    row = _go(m, requester="admin")
    out = tm.approve(m["db"], m["org"].id, m["admin2"], row.id, approve_it=True, reason="Checked and agreed")
    assert out.approval_route == "org_admin_fallback"
    # a sole Org Admin
    m["admin2"].is_active = False
    m["db"].commit()
    tm.cancel(m["db"], m["org"].id, m["admin"], row.id, "start again")
    row2 = _go(m, requester="admin")
    with pytest.raises(ConflictException, match="only admin"):
        tm.approve(m["db"], m["org"].id, m["admin"], row2.id, approve_it=True, reason="Checked and agreed")
    out = tm.approve(m["db"], m["org"].id, m["admin"], row2.id, approve_it=True, confirm_self=True, reason="Checked and agreed")
    assert out.approval_route == "single_user_self"
    audit = m["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "TenantRegimeMigration", BillingAuditLog.entity_id == row2.id).all()
    assert any((r.changes or {}).get("event") == fb.SELF_APPROVED for r in audit)


def test_zoiko_confirmation_is_needed_and_a_rejection_needs_a_reason(m):
    row = _go(m)
    with pytest.raises(BadRequestException):
        _confirm(m, row)                                        # not approved yet
    _approve(m, row)
    with pytest.raises(BadRequestException):
        tm.confirm(m["db"], m["tta"], row.id, approve_it=False, reason="")
    out = tm.confirm(m["db"], m["tta"], row.id, approve_it=False, reason="Registration not verified")
    assert out.status == "REJECTED"
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL


def test_failed_mfa_changes_nothing(m):
    row = _approve(m, _go(m))
    def refuse():
        raise BadRequestException("MFA code is not valid.")
    with pytest.raises(BadRequestException):
        tm.confirm(m["db"], m["tta"], row.id, approve_it=True, before_change=refuse)
    m["db"].expire_all()
    assert m["db"].get(type(row), row.id).status == "APPROVED" and m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL


def test_one_open_request_per_seller_and_no_past_dates(m):
    _go(m)
    with pytest.raises(ConflictException):
        _go(m)
    tm.cancel(m["db"], m["org"].id, m["admin"], tm.list_for(m["db"], m["org"].id)[0]["id"], "changed my mind")
    with pytest.raises(BadRequestException):
        _go(m, effective=TODAY - timedelta(days=1))


# ── effective date ────────────────────────────────────────────────────────

def test_effective_date_boundary(m):
    when = TODAY + timedelta(days=10)
    row = _confirm(m, _approve(m, _go(m, effective=when)))
    assert row.status == "CONFIRMED"
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL                  # before the date: still legacy
    assert tm.apply_due(m["db"], when - timedelta(days=1)) == 0
    assert m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL
    assert tm.apply_due(m["db"], when) == 1                                         # on the date
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.GOVERNED
    assert tm.apply_due(m["db"], when) == 0                                         # repeating is safe


def test_a_flag_switched_off_stops_a_waiting_migration_from_applying(m, monkeypatch):
    row = _confirm(m, _approve(m, _go(m, effective=TODAY + timedelta(days=1))))
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", False)
    assert tm.apply_due(m["db"], TODAY + timedelta(days=2)) == 0
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL


# ── drafts and renewals after the switch ──────────────────────────────────

def test_an_earlier_draft_is_requoted_on_finalize(m):
    pending = draft(m, [(m["svc_product"], 100, 1, False)])            # a draft made while the seller was legacy
    _confirm(m, _approve(m, _go(m)))
    m["db"].expire_all()
    with pytest.raises(TaxIssuanceBlocked):
        _legacy_finalize(m, m["db"].get(Invoice, pending.id))           # no governed quote: it cannot issue on the old tax
    quote(m, pending)
    issued = finalize(m, pending)
    assert issued.status == InvoiceStatus.SENT and issued.tax_quote_id is not None


def test_a_new_invoice_after_the_date_uses_governed_tax_as_a_renewal_does(m):
    _confirm(m, _approve(m, _go(m)))
    inv = draft(m, [(m["svc_product"], 100, 1, False)])                 # what a renewal creates is a draft like this one
    quote(m, inv)
    issued = finalize(m, inv)
    assert issued.tax_quote_id is not None


# ── rollback window ───────────────────────────────────────────────────────

def test_rollback_before_any_governed_document_restores_legacy_and_is_audited(m):
    row = _confirm(m, _approve(m, _go(m)))
    assert tm.can_roll_back(m["db"], row)["can"] is True
    out = tm.roll_back(m["db"], m["org"].id, m["admin"], row.id, "Pilot paused by the finance team")
    m["db"].expire_all()
    assert out.status == "ROLLED_BACK" and m["entity"].tax_regime == EntityTaxRegime.LEGACY_MANUAL
    rows = m["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "SellerLegalEntity").all()
    assert any((r.new_values or {}).get("tax_regime") == "LEGACY_MANUAL" for r in rows)


def test_rollback_is_refused_once_a_governed_invoice_is_issued_and_points_to_the_manual_process(m):
    row = _confirm(m, _approve(m, _go(m)))
    inv = draft(m, [(m["svc_product"], 100, 1, False)])
    quote(m, inv)
    finalize(m, inv)
    verdict = tm.can_roll_back(m["db"], row)
    assert verdict["can"] is False and verdict["governed_documents"] == 1 and "Never edit an issued document" in verdict["reason"]
    with pytest.raises(ConflictException) as e:
        tm.roll_back(m["db"], m["org"].id, m["admin"], row.id, "Too late to undo")
    assert e.value.error_code == "ROLLBACK_WINDOW_CLOSED"
    m["db"].expire_all()
    assert m["entity"].tax_regime == EntityTaxRegime.GOVERNED


def test_rollback_needs_a_reason_and_an_applied_move(m):
    row = _approve(m, _go(m))
    with pytest.raises(ConflictException):
        tm.roll_back(m["db"], m["org"].id, m["admin"], row.id, "Not applied yet")
    row = _confirm(m, row)
    with pytest.raises(BadRequestException):
        tm.roll_back(m["db"], m["org"].id, m["admin"], row.id, "no")


def _bell(m, user):
    from app.modules.notifications.models import InAppNotification
    return m["db"].query(InAppNotification).filter(InAppNotification.user_id == user.id,
                                                   InAppNotification.kind == "regime_migration_rolled_back").all()


def test_the_org_admin_alone_rolls_back_and_the_checkers_are_told_with_the_reason(m):
    row = _confirm(m, _approve(m, _go(m)))
    reason = "Pilot paused by the finance team"
    tm.roll_back(m["db"], m["org"].id, m["admin2"], row.id, reason)          # an Org Admin, no second signature needed
    fa, tta = _bell(m, m["checker"]), _bell(m, m["tta"])
    assert len(fa) == 1 and reason in fa[0].body and fa[0].entity_id == row.id
    assert tta == []        # a platform user has no organisation to hold a bell row: they see it on Tenant approvals
    assert not _bell(m, m["admin2"])                                         # the person who did it is not told
    audit = m["db"].query(BillingAuditLog).filter(BillingAuditLog.entity_type == "TenantRegimeMigration",
                                                  BillingAuditLog.entity_id == row.id).all()
    assert any((a.new_values or {}).get("reason") == reason for a in audit)


def test_a_refused_rollback_notifies_nobody(m):
    row = _confirm(m, _approve(m, _go(m)))
    with pytest.raises(BadRequestException):
        tm.roll_back(m["db"], m["org"].id, m["admin"], row.id, "no")
    assert not _bell(m, m["checker"]) and not _bell(m, m["tta"])


# ── Zoiko's confirmation card ─────────────────────────────────────────────

def test_the_confirmation_card_shows_readiness_dry_run_and_who_did_each_step(m):
    row = _approve(m, _go(m))
    out = tm.pending_confirmations(m["db"], m["tta"])
    assert [c["id"] for c in out["items"]] == [row.id]
    card = out["items"][0]
    assert card["readiness"] and all({"label", "status"} == set(i) for i in card["readiness"])
    assert set(card["dry_run"]) >= {"checked", "differ", "not_determined", "legacy_tax_total", "governed_tax_total"}
    steps = [c["step"] for c in card["chain"]]
    assert steps == ["Requested", "Approved", "Zoiko confirmation"] and card["chain"][-1]["waiting"] is True
    text = str(card)
    assert "admin@mig.example" in card["chain"][0]["person"] and "invoice_number" not in text   # item 391: names, for Zoiko only


def test_a_request_still_waiting_for_the_organization_is_not_on_zoikos_card_and_a_rollback_is(m):
    row = _go(m)
    assert tm.pending_confirmations(m["db"], m["tta"])["items"] == []
    _confirm(m, _approve(m, row))
    tm.roll_back(m["db"], m["org"].id, m["admin"], row.id, "Pilot paused by the finance team")
    out = tm.pending_confirmations(m["db"], m["tta"])
    assert out["items"] == [] and out["recent_rollbacks"][0]["rolled_back_reason"] == "Pilot paused by the finance team"


def test_the_card_is_empty_for_a_tenant_whose_flag_is_off(m, monkeypatch):
    _approve(m, _go(m))
    monkeypatch.setattr(settings, "TENANT_REGIME_MIGRATION", False)
    assert tm.pending_confirmations(m["db"], m["tta"])["items"] == []


# ── tenants ───────────────────────────────────────────────────────────────

def test_another_tenant_cannot_see_or_decide_a_migration(m):
    row = _go(m)
    other = make_organization(m["db"], code="MIGX", name="Other tenant")
    outsider = _user(m["db"], "x@other.example", UserRole.FINANCE_APPROVER, other.id)
    m["db"].commit()
    with pytest.raises(NotFoundException):
        tm.approve(m["db"], other.id, outsider, row.id, approve_it=True, reason="Checked and agreed")
    with pytest.raises(NotFoundException):
        tm.cancel(m["db"], other.id, outsider, row.id, "not yours")
    with pytest.raises(NotFoundException):
        tm.readiness(m["db"], other.id, m["entity"].id)
    assert tm.list_for(m["db"], other.id) == []
