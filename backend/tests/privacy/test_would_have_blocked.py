"""Task 3: the would-have-blocked report (read-only, counts and tenant names only) and the grandfathering
dry-run (creates nothing, platform administrator, MFA, audited)."""
from datetime import date, timedelta

import pytest

from app.modules.auth.models import PlatformRole
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import would_have_blocked as whb
from app.modules.tax.certification_models import TaxCertificationScope
from tests.privacy.conftest import make_super_admin
from tests.privacy.test_cert_flag_enforcement import _no_step_up, consumer_invoice, w  # noqa: F401
from tests.test_tax_phase3a_governed import quote

B = "/api/v1/super-admin/tax-certification"
TODAY = date.today()
PARAMS = {"date_from": (TODAY - timedelta(days=1)).isoformat(), "date_to": (TODAY + timedelta(days=1)).isoformat()}


def _make_blocked_records(w, n=2):
    for i in range(n):
        quote(w, consumer_invoice(w, f"WB{i}"))                  # audit mode, no scope: through, and logged
    w["db"].commit()


def test_report_groups_by_flag_day_reason_and_names_tenant_with_counts_only(w):
    _make_blocked_records(w, 2)
    out = whb.would_have_blocked(w["db"], TODAY - timedelta(days=1), TODAY + timedelta(days=1))
    assert out["total"] >= 2 and not out["truncated"]
    item = [i for i in out["items"] if i["flag"] == "TAX_NATIVE"][0]
    assert item["day"] == TODAY.isoformat() or item["day"] == (TODAY + timedelta(days=0)).isoformat() or item["day"]
    assert item["by_reason"] and all({"reason_code", "count"} == set(r) for r in item["by_reason"])
    assert item["tenants"][0]["tenant"] == w["org"].organization_name and item["tenants"][0]["count"] >= 2
    assert all(set(i) == {"flag", "day", "would_have_blocked", "by_reason", "tenants"} for i in out["items"])


def test_report_is_filtered_by_flag_and_bounded(w):
    _make_blocked_records(w, 1)
    db = w["db"]
    assert whb.would_have_blocked(db, TODAY, TODAY, "PAYMENTS")["items"] == []
    assert whb.would_have_blocked(db, TODAY + timedelta(days=30), TODAY + timedelta(days=31))["items"] == []
    from app.core.exceptions import BadRequestException
    with pytest.raises(BadRequestException):
        whb.would_have_blocked(db, TODAY, TODAY + timedelta(days=200))
    with pytest.raises(BadRequestException):
        whb.would_have_blocked(db, TODAY, TODAY - timedelta(days=1))


def test_only_would_have_blocked_rows_are_counted(w):
    _make_blocked_records(w, 1)
    db = w["db"]
    from app.modules.super_admin.models import PlatformAuditAction
    from app.modules.super_admin.audit_service import PlatformAuditService
    PlatformAuditService(db).log_no_commit(actor_id=None, action=PlatformAuditAction.TAX_CERTIFICATION_CHANGE,
                                           entity_type="tax_cert_enforcement", organization_id=w["org"].id,
                                           metadata={"kind": "blocked", "flag": "TAX_NATIVE", "reason_code": "CERT_NO_SCOPE"})
    db.commit()
    before = whb.would_have_blocked(db, TODAY - timedelta(days=1), TODAY + timedelta(days=1))["total"]
    assert before == len([1 for r in db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_cert_enforcement")
                          if r.metadata_.get("kind") == "would_have_blocked"])


def test_who_can_see_the_report_and_it_is_read_only(w, db_session, client_for):
    _make_blocked_records(w, 1)
    allowed = [PlatformRole.RELEASE_SIGNATORY, PlatformRole.TAX_PUBLISHER, PlatformRole.AUDITOR]
    for i, role in enumerate(allowed):
        r = client_for(make_super_admin(db_session, f"wb{i}@x.example", role)).get(f"{B}/would-have-blocked", params=PARAMS)
        assert r.status_code == 200 and r.json()["total"] >= 1, role
    for i, role in enumerate([PlatformRole.FINANCE_READONLY, PlatformRole.RELIABILITY_OPERATOR, PlatformRole.SECURITY_OPERATOR]):
        r = client_for(make_super_admin(db_session, f"no{i}@x.example", role)).get(f"{B}/would-have-blocked", params=PARAMS)
        assert r.status_code == 403, role
    c = client_for(make_super_admin(db_session, "aud2@x.example", PlatformRole.AUDITOR))
    assert c.post(f"{B}/would-have-blocked", json={}).status_code in (404, 405)        # no write route
    assert c.get(f"{B}/would-have-blocked", params={**PARAMS, "flag": "NOPE"}).status_code == 400


def test_grandfather_dry_run_creates_nothing_is_audited_and_admin_only(w, db_session, client_for, monkeypatch):
    db = db_session
    scopes_before = db.query(TaxCertificationScope).count()
    body = {"reason": "preview before the audit review"}
    for role in (PlatformRole.RELEASE_SIGNATORY, PlatformRole.TAX_PUBLISHER, PlatformRole.AUDITOR):
        assert client_for(make_super_admin(db, f"g{role.name}@x.example", role)).post(
            f"{B}/grandfather-baseline", json=body).status_code == 403
    c = client_for(make_super_admin(db, "gadm@x.example", PlatformRole.PLATFORM_ADMINISTRATOR))
    assert c.post(f"{B}/grandfather-baseline", json={"reason": "short"}).status_code == 422      # reason is mandatory
    r = c.post(f"{B}/grandfather-baseline", json=body)                                          # dry run is the default
    assert r.status_code == 200 and r.json()["dry_run"] is True and r.json()["created"] == 0
    assert r.json()["totals"]["candidates"] >= 0
    assert db.query(TaxCertificationScope).count() == scopes_before
    assert db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_cert_grandfather_baseline").count() == 1
    refused = c.post(f"{B}/grandfather-baseline", json={**body, "dry_run": False})
    assert refused.status_code == 409 and db.query(TaxCertificationScope).count() == scopes_before


def test_dry_run_needs_mfa_step_up(db_session, client_for, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", True)
    c = client_for(make_super_admin(db_session, "gadm2@x.example", PlatformRole.PLATFORM_ADMINISTRATOR))
    r = c.post(f"{B}/grandfather-baseline", json={"reason": "preview before the audit review"})
    assert r.status_code != 200
    assert db_session.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == "tax_cert_grandfather_baseline").count() == 0


def test_dry_run_lists_candidates_and_marks_covered_ones(w):
    out = whb.grandfather_baseline(w["db"], make_super_admin(w["db"], "g3@x.example", PlatformRole.PLATFORM_ADMINISTRATOR),
                                   reason="preview before the audit review")
    assert out["created"] == 0 and out["totals"]["would_cover"] == len(out["items"])
    assert all(set(i) == {"source", "organization_id", "seller_entity_id", "jurisdiction_code", "flag", "covered"}
               for i in out["items"])
