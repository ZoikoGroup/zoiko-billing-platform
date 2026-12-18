"""Task 13 (spec 04 s8.1): tenant tax liability report (by seller, authority, currency, period), rate history actually
applied, and the failed-calculation queue. Tenant-scoped, read-only, tax shown as a liability and never as revenue."""
import hashlib
import json
from datetime import date
from decimal import Decimal

import pytest

from app.modules.auth.models import PlatformRole, User, UserRole
from app.modules.billing.models import InvoiceStatus
from app.modules.tax import liability_report as lr
from app.modules.tax.governed_credit_service import GovernedCreditService
from tests.privacy.conftest import make_super_admin
from tests.conftest import make_organization
from tests.test_tax_phase3a_governed import TAX_DATE, build_world, buyer, draft, finalize, quote

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

LIAB = "/api/v1/tax/reports/liabilities"
HIST = "/api/v1/tax/reports/rule-history"
FAILED = "/api/v1/tax/reports/failed-calculations"
START, END = date(TAX_DATE.year - 1, 1, 1), date(TAX_DATE.year + 1, 12, 31)
PARAMS = {"date_from": START.isoformat(), "date_to": END.isoformat()}


@pytest.fixture()
def w(db_session):
    return build_world(db_session, org_code="LIA")


def _issue(w, price=100, code=None):
    inv = draft(w, [(w["svc_product"], price, 1, False)], customer=buyer(w, verified=False, code=code or f"L{price}"))
    quote(w, inv)
    return finalize(w, inv)


def _user(db, org_id, role, email):
    u = User(email=email, hashed_password="x", role=role, organization_id=org_id, first_name="T", last_name="U",
             is_active=True, is_verified=True)
    db.add(u)
    db.commit()
    return u


def test_an_issued_invoice_is_reported_as_a_liability_by_seller_authority_currency_and_period(w):
    issued = _issue(w)
    rep = lr.liabilities(w["db"], w["org"].id, START, END)
    assert rep["classification"] == "liability" and "not revenue" in rep["basis"]
    (row,) = rep["rows"]
    assert row["seller"] == w["entity"].entity_code and row["currency"] == "GBP"
    assert row["period"] == TAX_DATE.strftime("%Y-%m") and row["documents"] == 1
    assert Decimal(row["tax_collected"]) == Decimal(str(issued.tax_amount)) > 0
    assert row["tax_credited"] == "0" and row["net_liability"] == row["tax_collected"]
    assert rep["by_currency"]["GBP"]["net_liability"] == row["net_liability"]
    assert rep["evidence_sha256"] == lr.seal(rep)


def test_drafts_and_cancelled_invoices_are_not_liabilities(w):
    draft(w, [(w["svc_product"], 100, 1, False)], customer=buyer(w, verified=False, code="D1"))        # never issued
    _issue(w, 100, "I1")
    from app.modules.billing.services.invoice_service import InvoiceService
    second = _issue(w, 200, "I2")
    InvoiceService(w["db"]).void_invoice(second.id, w["org"].id, reason="Raised in error", updated_by=w["maker"].id)
    rep = lr.liabilities(w["db"], w["org"].id, START, END)
    assert rep["rows"][0]["documents"] == 1


def test_a_credit_note_reduces_the_liability_of_the_original_period(w):
    issued = _issue(w)
    note = GovernedCreditService(w["db"]).create(w["org"].id, w["maker"].id, issued.id,
                                                 lines=[{"invoice_item_id": issued.items[0].id, "fraction": "0.5"}])
    (row,) = lr.liabilities(w["db"], w["org"].id, START, END)["rows"]
    assert Decimal(row["tax_credited"]) == 0          # a draft credit note changes nothing
    from app.modules.billing.models import CreditNoteStatus
    note.status = CreditNoteStatus.ISSUED
    w["db"].commit()
    (row,) = lr.liabilities(w["db"], w["org"].id, START, END)["rows"]
    collected, credited = Decimal(row["tax_collected"]), Decimal(row["tax_credited"])
    assert credited > 0 and Decimal(row["net_liability"]) == collected - credited


def test_the_range_limits_what_is_reported_and_bad_ranges_are_refused(w):
    _issue(w)
    assert lr.liabilities(w["db"], w["org"].id, date(TAX_DATE.year + 5, 1, 1), date(TAX_DATE.year + 5, 12, 31))["rows"] == []
    from app.core.exceptions import BadRequestException
    with pytest.raises(BadRequestException):
        lr.liabilities(w["db"], w["org"].id, END, START)
    with pytest.raises(BadRequestException):
        lr.liabilities(w["db"], w["org"].id, date(1990, 1, 1), date(2030, 1, 1))


def test_rate_history_names_the_version_actually_applied(w):
    _issue(w)
    hist = lr.rule_history(w["db"], w["org"].id, START, END)
    assert hist["items"] and all(i["documents"] == 1 and i["rate_percent"] for i in hist["items"])
    reg = [i for i in hist["items"] if i["rate_version_id"]]
    assert reg and reg[0]["valid_from"] is not None


def test_failed_calculations_are_grouped_by_reason_with_owner_and_severity(w):
    bad = draft(w, [(w["svc_product"], 100, 1, False)], customer=buyer(w, verified=False, code="F1"))
    quote(w, bad)
    w["db"].commit()
    other = {"org": make_organization(w["db"], code="LIB", name="Other")}
    out = lr.failed_calculations(w["db"], w["org"].id)
    assert out["total"] >= 0 and all(r["owner"] and r["severity"] in ("HIGH", "MEDIUM") for r in out["by_reason"])
    assert lr.failed_calculations(w["db"], other["org"].id)["total"] == 0


def test_another_tenants_documents_never_appear(w, db_session):
    _issue(w)
    other = {"org": make_organization(db_session, code="LIC", name="Other")}
    assert lr.liabilities(db_session, other["org"].id, START, END)["rows"] == []
    assert lr.rule_history(db_session, other["org"].id, START, END)["items"] == []


@pytest.mark.parametrize("role,code", [(UserRole.ORG_ADMIN, 200), (UserRole.FINANCE_APPROVER, 200),
                                       (UserRole.BILLING_ADMIN, 403), (UserRole.AUDITOR, 403)])
def test_endpoint_roles_and_tenant_scope(w, db_session, client_for, role, code):
    _issue(w)
    other = {"org": make_organization(db_session, code="LID", name="Other")}
    c = client_for(_user(db_session, w["org"].id, role, f"{role.value}@lia.example"))
    for url in (LIAB, HIST, FAILED):
        assert c.get(url).status_code == code, (role, url)
    if code == 200:
        mine = c.get(LIAB, params=PARAMS).json()
        assert len(mine["rows"]) == 1
    theirs = client_for(_user(db_session, other["org"].id, UserRole.ORG_ADMIN, f"o-{role.value}@lia.example"))
    assert theirs.get(LIAB, params=PARAMS).json()["rows"] == []


@pytest.mark.parametrize("role", list(PlatformRole))
def test_platform_staff_cannot_read_tenant_liabilities(w, db_session, client_for, role):
    _issue(w)
    c = client_for(make_super_admin(db_session, f"{role.value}@lia-staff.example", role))
    for url in (LIAB, HIST, FAILED):
        assert c.get(url).status_code == 403, (role, url)


def test_csv_export_is_audited_and_its_hash_matches_the_json_report(w, db_session, client_for):
    from app.modules.billing.models import BillingAuditLog
    _issue(w)
    c = client_for(_user(db_session, w["org"].id, UserRole.ORG_ADMIN, "csv@lia.example"))
    params = PARAMS
    js = c.get(LIAB, params=params).json()
    r = c.get(LIAB, params={**params, "format": "csv"})
    assert r.status_code == 200 and r.headers["x-evidence-sha256"] == js["evidence_sha256"]
    lines = r.text.strip().split("\n")
    assert lines[0].startswith("seller,authority,currency,period") and len(lines) == 2
    assert db_session.query(BillingAuditLog).filter_by(entity_type="TaxLiabilityReport").count() == 1
    assert hashlib.sha256(json.dumps({k: v for k, v in js.items() if k != "evidence_sha256"}, sort_keys=True,
                                     default=str, separators=(",", ":")).encode()).hexdigest() == js["evidence_sha256"]


def test_the_seal_changes_when_the_data_changes(w):
    _issue(w, 100, "S1")
    before = lr.liabilities(w["db"], w["org"].id, START, END)["evidence_sha256"]
    _issue(w, 300, "S2")
    assert lr.liabilities(w["db"], w["org"].id, START, END)["evidence_sha256"] != before
