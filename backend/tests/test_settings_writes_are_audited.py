"""Every settings write leaves an audit entry: configuration saves and resets,
organization profile saves (country, currency...), and every exchange-rate
refresh (manual, scheduled, and the automatic live-rate cache). The 2026-12-01
org-27 configuration write with no audit row was an unaudited exchange-rate
cache write; the organization save path had no audit at all."""

from types import SimpleNamespace

import pytest

from app.modules.billing.models import BillingAuditAction, BillingAuditLog, BillingConfiguration
from app.modules.billing.services.exchange_rate_service import ExchangeRateService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.organizations.router import update_my_organization
from app.modules.organizations.schemas import OrganizationUpdate
from tests.conftest import make_organization


def _rows(db, org_id, entity_type):
    db.expire_all()
    return (db.query(BillingAuditLog)
            .filter(BillingAuditLog.organization_id == org_id, BillingAuditLog.entity_type == entity_type)
            .order_by(BillingAuditLog.id).all())


def _org(db, code):
    org = make_organization(db, code=code)
    org.country, org.currency = "India", "INR"
    db.commit()
    BillingConfigurationService(db).get_configuration(org.id)
    return org


def test_configuration_save_and_reset_are_audited(db_session):
    org = _org(db_session, "AUD1")
    svc = BillingConfigurationService(db_session)
    before = len(_rows(db_session, org.id, "BillingConfiguration"))
    svc.update_configuration(org.id, 7, invoice_prefix="ZZ-")
    rows = _rows(db_session, org.id, "BillingConfiguration")
    assert len(rows) == before + 1 and rows[-1].actor_id == 7 and rows[-1].action == BillingAuditAction.UPDATE
    assert rows[-1].new_values["invoice_prefix"] == "ZZ-"
    svc.reset_configuration(org.id, 7)
    assert len(_rows(db_session, org.id, "BillingConfiguration")) == before + 2


def test_organization_profile_save_is_audited_and_country_reaches_the_billing_configuration(db_session):
    org = _org(db_session, "AUD2")
    user = SimpleNamespace(id=11, organization_id=org.id, role="org_admin")
    update_my_organization(OrganizationUpdate(country="United Kingdom"), current_user=user, db=db_session)

    org_rows = _rows(db_session, org.id, "Organization")
    assert len(org_rows) == 1 and org_rows[0].actor_id == 11
    assert org_rows[0].old_values == {"country": "India"} and org_rows[0].new_values == {"country": "United Kingdom"}

    db_session.expire_all()
    config = db_session.query(BillingConfiguration).filter_by(organization_id=org.id).one()
    assert config.country == "United Kingdom"                                   # one country, not two that disagree
    cfg_rows = _rows(db_session, org.id, "BillingConfiguration")
    assert any((r.new_values or {}).get("country") == "United Kingdom" and r.actor_id == 11 for r in cfg_rows)

    update_my_organization(OrganizationUpdate(country="United Kingdom"), current_user=user, db=db_session)
    assert len(_rows(db_session, org.id, "Organization")) == 1                  # a save that changes nothing adds no noise


def test_currency_change_is_audited_on_both_records(db_session):
    org = _org(db_session, "AUD3")
    user = SimpleNamespace(id=12, organization_id=org.id, role="org_admin")
    update_my_organization(OrganizationUpdate(currency="GBP"), current_user=user, db=db_session)
    assert _rows(db_session, org.id, "Organization")[-1].new_values == {"currency": "GBP"}
    cfg = _rows(db_session, org.id, "BillingConfiguration")
    assert any((r.new_values or {}).get("base_currency") == "GBP" and r.actor_id == 12 for r in cfg)


def test_exchange_rate_refresh_manual_and_scheduled_are_audited(db_session, monkeypatch):
    org = _org(db_session, "AUD4")
    monkeypatch.setattr(ExchangeRateService, "_fetch_all_rates",
                        lambda self, base: ({"INR": 1.0, "USD": 0.012, "GBP": 0.0095}, {}))
    svc = ExchangeRateService(db_session)
    svc.refresh_rates(org.id, actor_id=21)
    svc.refresh_rates(org.id, trigger="scheduled")
    db_session.commit()
    refreshes = [r for r in _rows(db_session, org.id, "BillingConfiguration") if "exchange_rate_refresh" in (r.new_values or {})]
    assert [(r.actor_id, r.new_values["exchange_rate_refresh"]["trigger"]) for r in refreshes] == [(21, "manual"), (None, "scheduled")]
    assert refreshes[0].new_values["exchange_rate_refresh"]["currencies"] == 3


def test_automatic_live_rate_cache_write_is_audited(db_session, monkeypatch, real_fx_methods):
    org = _org(db_session, "AUD5")
    config = db_session.query(BillingConfiguration).filter_by(organization_id=org.id).one()

    class FakeResponse:
        def raise_for_status(self): pass
        def json(self): return {"result": "success", "base_code": "INR", "rates": {"INR": 1.0, "USD": 0.012}}

    class FakeClient:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def get(self, url): return FakeResponse()

    monkeypatch.setattr("app.modules.billing.services.exchange_rate_service.httpx.Client", FakeClient)
    rate, source, _ = ExchangeRateService(db_session)._fetch_live_rate(config, "INR", "USD")
    db_session.commit()
    assert source == "live_api" and rate is not None
    rows = [r for r in _rows(db_session, org.id, "BillingConfiguration") if "exchange_rate_refresh" in (r.new_values or {})]
    assert len(rows) == 1 and rows[0].new_values["exchange_rate_refresh"]["trigger"] == "live_lookup"
