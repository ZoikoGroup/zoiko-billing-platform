"""Part C: pilot readiness (UK, AU), pilot tenant allow-list, daily pilot reconciliation, simulated filing preview."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.modules.billing.models import Invoice, InvoiceStatus
from app.modules.tax import certification_resolver as res
from app.modules.tax import pilot_service as ps
from app.modules.tax.certification_models import (
    ScopeState, TaxCertificationScope, TaxPilotReconciliation, TaxPilotTenant,
)
from tests.conftest import make_customer, make_organization
from tests.privacy.test_tax_certification_register import (  # noqa: F401  (fixtures)
    B, _no_step_up, _seller_entity, _SELLER, new_scope, people,
)


def _scope(client_for, people, **kw):
    return new_scope(client_for(people["a"]), **kw)


def _pilot(db_session, people, client_for, scope_id, org_id):
    r = client_for(people["a"]).post(f"{B}/scopes/{scope_id}/pilot-tenants",
                                     json={"organization_id": org_id, "reason": "Named UK pilot customer"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _activate(client_for, people, pid):
    assert client_for(people["pub"]).post(f"{B}/pilot-tenants/{pid}/sign-publisher", json={}).status_code == 200
    r = client_for(people["b"]).post(f"{B}/pilot-tenants/{pid}/sign-signatory", json={})
    assert r.status_code == 200, r.text
    return r.json()


# ── readiness ────────────────────────────────────────────────────────────

def test_readiness_lists_every_precondition_and_approves_nothing(client_for, people):
    _scope(client_for, people)
    out = client_for(people["aud"]).get(f"{B}/pilot/UK/readiness").json()
    (item,) = out["items"]
    keys = [p["key"] for p in item["preconditions"]]
    assert keys == ["seller_registration", "approved_pack", "golden_fixtures", "fx_source", "invoice_fields",
                    "authority_validation", "flags_modes", "evidence_bundle", "pilot_tenants"]
    assert all(p["owner_role"] for p in item["preconditions"])
    assert item["ready"] is False and item["met"] == 0
    assert "approves nothing" in out["notice"]


def test_readiness_for_a_country_without_a_scope_and_for_an_unknown_country(client_for, people):
    au = client_for(people["aud"]).get(f"{B}/pilot/AU/readiness").json()
    assert au["items"] == [] and "No AU scope" in au["no_scope"]
    assert client_for(people["aud"]).get(f"{B}/pilot/FR/readiness").status_code == 400


# ── allow-list ───────────────────────────────────────────────────────────

def test_pilot_tenant_needs_two_different_signatures_and_activation_follows(client_for, people, db_session):
    s = _scope(client_for, people)
    org = make_organization(db_session, code="PLT1", name="Pilot One")
    db_session.commit()
    pid = _pilot(db_session, people, client_for, s["id"], org.id)
    assert not ps.is_active_pilot_tenant(db_session, s["id"], org.id)
    # a release signatory cannot give the publisher's signature; the publisher cannot give the signatory's
    assert client_for(people["b"]).post(f"{B}/pilot-tenants/{pid}/sign-publisher", json={}).status_code == 403
    assert client_for(people["pub"]).post(f"{B}/pilot-tenants/{pid}/sign-signatory", json={}).status_code == 403
    # a release signatory without G8 cannot sign
    assert client_for(people["c"]).post(f"{B}/pilot-tenants/{pid}/sign-signatory", json={}).status_code == 403
    assert _activate(client_for, people, pid)["status"] == "ACTIVE"
    db_session.expire_all()
    assert ps.is_active_pilot_tenant(db_session, s["id"], org.id)
    # the auditor and the publisher cannot add tenants
    r = client_for(people["aud"]).post(f"{B}/scopes/{s['id']}/pilot-tenants",
                                       json={"organization_id": org.id, "reason": "Should be refused"})
    assert r.status_code == 403
    # revoke
    assert client_for(people["a"]).post(f"{B}/pilot-tenants/{pid}/revoke", json={"reason": "pilot ended"}).status_code == 200
    db_session.expire_all()
    assert not ps.is_active_pilot_tenant(db_session, s["id"], org.id)


def test_scope_activation_only_for_allow_listed_tenants(client_for, people, db_session):
    s = _scope(client_for, people)
    scope = db_session.get(TaxCertificationScope, s["id"])
    allowed = res.ScopeDecision(res.Verdict.ALLOWED, None, scope.id)
    in_org = make_organization(db_session, code="PLTIN", name="In")
    out_org = make_organization(db_session, code="PLTOUT", name="Out")
    db_session.commit()
    # no allow-list: unchanged, whatever the tenant
    scope.state = ScopeState.PILOT_LIVE
    db_session.commit()
    assert res._pilot_filter(db_session, scope, allowed, out_org.id).allowed
    # an allow-list exists: only the active tenant passes; None fails closed
    pid = _pilot(db_session, people, client_for, s["id"], in_org.id)
    _activate(client_for, people, pid)
    db_session.expire_all()
    scope = db_session.get(TaxCertificationScope, s["id"])
    assert res._pilot_filter(db_session, scope, allowed, in_org.id).allowed
    blocked = res._pilot_filter(db_session, scope, allowed, out_org.id)
    assert not blocked.allowed and blocked.reason_code == res.CERT_NOT_PILOT_TENANT
    assert not res._pilot_filter(db_session, scope, allowed, None).allowed
    # a scope that is not PILOT_LIVE is not touched by the allow-list
    scope.state = ScopeState.LIVE
    db_session.commit()
    assert res._pilot_filter(db_session, scope, allowed, out_org.id).allowed


# ── daily reconciliation ─────────────────────────────────────────────────

def _invoice(db, org, cust, entity_id, number, day, tax, currency="GBP", status=InvoiceStatus.SENT):
    inv = Invoice(organization_id=org.id, customer_id=cust.id, seller_entity_id=entity_id, invoice_number=number,
                  status=status, issue_date=day, due_date=day, subtotal="100.00", tax_amount=tax,
                  total_amount=str(Decimal("100.00") + Decimal(tax)), paid_amount="0.00", balance_due="0.00",
                  currency=currency)
    db.add(inv)
    db.flush()
    return inv


def test_daily_reconciliation_is_off_without_pilot_tenants_then_records_exceptions(client_for, people, db_session):
    s = _scope(client_for, people)
    yesterday = date.today() - timedelta(days=1)
    assert ps.run_daily_reconciliation(db_session)["scopes"] == []
    assert db_session.query(TaxPilotReconciliation).count() == 0
    org = db_session.get(TaxCertificationScope, s["id"]) and make_organization(db_session, code="PLT2", name="Pilot Two")
    cust = make_customer(db_session, org.id)
    _invoice(db_session, org, cust, _SELLER["id"], "PLT2-1", yesterday, "20.00")
    _invoice(db_session, org, cust, _SELLER["id"], "PLT2-DRAFT", yesterday, "5.00", status=InvoiceStatus.DRAFT)
    db_session.commit()
    pid = _pilot(db_session, people, client_for, s["id"], org.id)
    _activate(client_for, people, pid)
    db_session.expire_all()
    out = ps.run_daily_reconciliation(db_session)
    (row,) = out["scopes"]
    assert row["status"] == "EXCEPTIONS"
    rec = db_session.query(TaxPilotReconciliation).one()
    codes = {e["code"] for e in rec.exceptions}
    assert {"TAX_WITHOUT_TAX_LINES", "EXPORT_MISSING"} <= codes          # tax with no lines, nothing exported
    for e in rec.exceptions:
        assert e["owner"] and e["severity"] in ("HIGH", "MEDIUM")
    assert rec.totals["invoices"] == 1                                    # the draft is not an issued document
    # idempotent per scope and day
    ps.run_daily_reconciliation(db_session)
    assert db_session.query(TaxPilotReconciliation).count() == 1
    shown = client_for(people["aud"]).get(f"{B}/pilot/reconciliations").json()["items"]
    assert shown[0]["status"] == "EXCEPTIONS"


def test_reconciliation_ignores_other_tenants(client_for, people, db_session):
    s = _scope(client_for, people)
    yesterday = date.today() - timedelta(days=1)
    pilot_org = make_organization(db_session, code="PLT3", name="Pilot Three")
    other = make_organization(db_session, code="PLT4", name="Other")
    cust = make_customer(db_session, other.id)
    _invoice(db_session, other, cust, _SELLER["id"], "OTH-1", yesterday, "20.00")
    db_session.commit()
    _activate(client_for, people, _pilot(db_session, people, client_for, s["id"], pilot_org.id))
    db_session.expire_all()
    ps.run_daily_reconciliation(db_session)
    assert db_session.query(TaxPilotReconciliation).one().totals["invoices"] == 0


def test_the_job_is_scheduled_daily():
    from app.core.scheduler import get_job_definitions

    jobs = {d[2]: d for d in get_job_definitions()}
    assert jobs["tax_pilot_reconciliation_job"][1] == 1440


# ── simulated filing preview ─────────────────────────────────────────────

def test_filing_preview_is_a_labelled_simulation_from_issued_documents_only(client_for, people, db_session):
    s = _scope(client_for, people)
    org = make_organization(db_session, code="PLT5", name="Pilot Five")
    cust = make_customer(db_session, org.id)
    d = date(2026, 11, 10)
    _invoice(db_session, org, cust, _SELLER["id"], "FP-1", d, "20.00")
    _invoice(db_session, org, cust, _SELLER["id"], "FP-2", d, "10.00")
    _invoice(db_session, org, cust, _SELLER["id"], "FP-D", d, "99.00", status=InvoiceStatus.DRAFT)
    _invoice(db_session, org, cust, _SELLER["id"], "FP-OUT", date(2026, 12, 1), "50.00")
    db_session.commit()
    r = client_for(people["aud"]).get(f"{B}/scopes/{s['id']}/filing-preview",
                                      params={"period_start": "2026-11-01", "period_end": "2026-11-30"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["label"] == "Simulation — not a filing, not submitted" and out["submitted"] is False
    assert out["box_mapping"]["status"] == "pending Tax Lead confirmation"
    gbp = out["by_currency"]["GBP"]
    assert gbp["invoices"] == 2 and gbp["boxes"]["box1"] == "30.00" and gbp["boxes"]["box6"] == "200.00"
    assert gbp["boxes"]["box4"] is None                                   # no purchase ledger


def test_filing_preview_has_no_submission_code():
    import inspect

    src = inspect.getsource(ps)
    for word in ("requests.", "httpx", "urllib", "post_entries", "submit_return"):
        assert word not in src


def test_filing_preview_refuses_other_countries_and_bad_periods(client_for, people):
    s = _scope(client_for, people, jurisdiction_code="FR", title="France scope", pack_version="fr-v1")
    r = client_for(people["aud"]).get(f"{B}/scopes/{s['id']}/filing-preview",
                                      params={"period_start": "2026-11-01", "period_end": "2026-11-30"})
    assert r.status_code == 400
    g = _scope(client_for, people, title="UK 2", pack_version="gb-vat-v2", scenario="b2b_services")
    r = client_for(people["aud"]).get(f"{B}/scopes/{g['id']}/filing-preview",
                                      params={"period_start": "2026-11-30", "period_end": "2026-11-01"})
    assert r.status_code == 400


# ── item 229 (29 Dec 2026): name and remove a pilot company, and see it in My actions ───────────────────────────

def test_a_pilot_company_is_listed_by_name_and_waits_for_the_people_who_may_sign(client_for, people, db_session):
    from app.modules.tax.certification_models import TaxCertificationEvent as Event

    s = _scope(client_for, people)
    org = make_organization(db_session, code="PLT9", name="Pilot Nine")
    db_session.commit()
    names = client_for(people["a"]).get(f"{B}/pilot/organizations")
    assert (org.id, "PLT9") in {(o["id"], o["code"]) for o in names.json()["items"]}
    assert client_for(people["pub"]).get(f"{B}/pilot/organizations").status_code == 403      # they can't name one
    pid = _pilot(db_session, people, client_for, s["id"], org.id)
    listed = lambda: client_for(people["a"]).get(f"{B}/pilot/tenants").json()["items"]  # noqa: E731
    (row,) = listed()
    assert row["organization_name"] == "Pilot Nine" and row["country"] == "UK" and row["scope_title"] and row["created_by_label"]
    mine = lambda who: {r["key"]: r["group"] for r in client_for(people[who]).get("/api/super-admin/my-actions").json()["items"]}  # noqa: E731
    assert mine("pub")[f"pilot:{pid}"] == "decide" and mine("b")[f"pilot:{pid}"] == "decide"
    assert mine("c")[f"pilot:{pid}"] == "waiting"                                  # a signatory without G8
    _activate(client_for, people, pid)
    assert f"pilot:{pid}" not in mine("pub") and listed()[0]["publisher_label"]
    assert client_for(people["a"]).post(f"{B}/pilot-tenants/{pid}/revoke", json={"reason": ""}).status_code == 422
    assert client_for(people["a"]).post(f"{B}/pilot-tenants/{pid}/revoke", json={"reason": "The pilot ended"}).status_code == 200
    assert listed() == [] and db_session.query(Event).filter(Event.scope_id == s["id"]).count() >= 3
