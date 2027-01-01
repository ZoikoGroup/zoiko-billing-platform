"""Item 380 (31 Dec 2026): every reason box has a suggestion. Each registered text is built here from a real row, only who may do the
action gets it, another organization's row is a 404, and the audit records its use for every name a request gives the reason."""
import re
from datetime import date, datetime

import pytest
from sqlalchemy import Boolean, Date, DateTime, Enum, Integer, JSON, Numeric, String

from app.core import smart_reason
from app.modules.auth.models import PlatformRole, User, UserPlatformRole, UserRole
from app.modules.billing import models as bill
from app.modules.commercial import models as com
from app.modules.organizations.models import Organization
from app.modules.super_admin import models as sup
from app.modules.tax import certification_models as cert, models as tax, policy_models as pol, provider_models as prov, reason_help_rest as rest, source_monitor_models as mon
from app.modules.tax.approval_thresholds import APPROVED, ApprovalLimit
from app.modules.tax.registry_models import TaxLegalSourceRevision
from app.modules.tax.remediation_models import TaxRemediationBatch
from app.modules.tax.shadow_models import TaxShadowEnrolment
from app.modules.tax.tenant_period_close import TenantPeriodClose
from app.modules.zoikosuite.models import ZoikoSuiteException
from tests.conftest import make_organization
from tests.test_rollout_controls import _admin

HELP, STAFF_HELP, H = "/api/v1/reason-help", "/api/v1/super-admin/reason-help", smart_reason.HEADER
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.")


def put(db, Model, **given):
    """A row with only what matters here; the other required columns get a plain value of their type."""
    row = Model(**given)
    for c in Model.__table__.columns:
        if c.key in given or c.primary_key or c.nullable or c.default is not None or c.server_default is not None:
            continue
        t, kinds = c.type, getattr(c.type, "enum_class", None)
        t = getattr(t, "impl_instance", t)
        value = list(kinds)[0] if kinds else t.enums[0] if isinstance(t, Enum) else False if isinstance(t, Boolean) else 1 if isinstance(t, (Integer, Numeric)) else \
            datetime(2026, 12, 1) if isinstance(t, DateTime) else date(2026, 12, 1) if isinstance(t, Date) else {} if isinstance(t, JSON) else f"x{c.key}"[:t.length or 20] if isinstance(t, String) else None
        if value is not None:
            setattr(row, c.key, value)
    db.add(row)
    db.flush()
    return row


@pytest.fixture()
def world(db_session):
    db, w = db_session, {}
    org, other = make_organization(db, code="ZO3"), make_organization(db, code="OTHER3")
    org.organization_name = "Demo Mobile"
    person = put(db, User, email="mia.private@example.com", first_name="Mia", last_name="Maker", role=UserRole.ORG_ADMIN, organization_id=org.id, is_active=True)
    mine = dict(organization_id=org.id)
    e = put(db, tax.SellerLegalEntity, **mine, legal_name="Demo Mobile Ltd", entity_code="DM-1")
    cust = put(db, bill.BillingCustomer, **mine, company_name="Private Person", email="hidden@example.com")
    inv = put(db, bill.Invoice, **mine, customer_id=cust.id, invoice_number="INV-7", currency="GBP")
    contract = put(db, bill.Contract, **mine, customer_id=cust.id, contract_number="CT-1", contract_version=1, start_date=date(2026, 1, 1), end_date=date(2026, 12, 31), value=1200, currency="GBP")
    refund = put(db, bill.Refund, **mine, customer_id=cust.id, refund_number="RF-1", amount=25, currency="GBP")
    wo = put(db, bill.WriteOff, **mine, invoice_id=inv.id, customer_id=cust.id, write_off_number="WO-1", amount=10, currency="GBP")
    product = put(db, bill.Product, **mine, name="SIM plan")
    close = put(db, TenantPeriodClose, **mine, seller_entity_id=e.id, period_start=date(2026, 11, 1))
    put(db, ApprovalLimit, **mine, currency="GBP", amount=50, state=APPROVED)
    suite = put(db, ZoikoSuiteException, **mine)
    csv = put(db, pol.TaxCodeSetVersion)
    code = put(db, pol.TaxCode, name="Standard goods", code="GDS")
    address = put(db, tax.TaxAddressResolution, **mine, address_id=71)
    reg = put(db, tax.EntityTaxRegistration, **mine, registration_number="GB123456789", valid_from=date(2026, 1, 1))
    conn = put(db, prov.TaxProviderConnection, **mine, provider_name="Taxco", environment="sandbox", mode="SAFE")
    batch, enrol = put(db, TaxRemediationBatch, **mine, invoice_ids=[inv.id]), put(db, TaxShadowEnrolment, **mine, seller_entity_id=e.id)
    plan = put(db, com.CommercialPlan, plan_code="pro380", plan_name="Professional", price_amount=149, currency="GBP")
    acct = put(db, com.CommercialAccount, **mine)
    quote = put(db, com.CommercialQuote, commercial_account_id=acct.id, quote_number="Q-1", subtotal=1000, currency="GBP")
    pinv = put(db, com.PlatformInvoice, commercial_account_id=acct.id, invoice_number="PI-1", total_amount=149, currency="GBP", paid_amount=0)
    definition = put(db, com.EntitlementDefinition, key="api_access")
    alert, job = put(db, sup.AttentionItem, organization_id=org.id), put(db, sup.JobRunLog, job_name="dunning", display_name="Dunning", status="failed")
    scope = put(db, cert.TaxCertificationScope, title="UK VAT")
    pilot = put(db, cert.TaxPilotTenant, **mine, scope_id=scope.id)
    monitor = put(db, mon.TaxSourceMonitor, title="VAT notice 700", risk_tier="HIGH")
    review, due = put(db, mon.TaxSourceReview, monitor_id=monitor.id), put(db, mon.TaxReviewDue, label="UK VAT rates")
    source = put(db, TaxLegalSourceRevision, title="VAT Act 1994")
    put(db, prov.TaxProviderCircuit, provider_name="Taxco")
    db.commit()
    w.update(db=db, org=org, other=other, person=person, entity=e)
    T, S = {}, {}
    T["request:period_reopen"] = [close.id]
    T["request:approval_limit"] = ([], "75", "GBP")
    T["request:contract_end"] = T["request:contract_amendment"] = [contract.id]
    T["request:refund_failed"], T["request:write_off_reversal"], T["request:suite_redrive"] = [refund.id], [wo.id], [suite.id]
    T["request:regime_change"] = ([e.id], "GOVERNED")
    T["request:product_classification"], T["request:manual_resolution"] = [product.id, code.id], [address.address_id]
    T["request:certificate_replace"], T["request:mfa_reset"] = [reg.id], [person.id]
    T["request:provider_mode"] = T["request:credential_revoke"] = [conn.id]
    T["request:remediation"], T["request:remediation_reversal"] = ([inv.id], "DUPLICATE_ROWS"), [batch.id]
    T["request:shadow"], T["request:shadow_end"] = [e.id], [enrol.id]
    S["request:classification"], S["request:lifecycle"] = ([org.id], "sandbox"), ([org.id], "suspended")
    S["request:organization_delete"], S["request:setup_copy"] = [org.id], [org.id, other.id]
    S["request:complimentary"], S["request:plan_assignment"], S["request:contract_feature"] = [org.id, plan.id], ([org.id, plan.id], "pending"), [org.id, definition.id]
    S["request:email_release"] = S["request:user_status"] = [person.id]
    S["request:membership"], S["request:platform_roles"] = [person.id, other.id], None
    S["request:quote_discount"], S["request:platform_invoice_void"] = ([quote.id], "100"), [pinv.id]
    S["request:support_access"] = S["request:break_glass"] = [org.id]
    S["request:email_template"], S["request:alert_snooze"] = ([], None, "ZB-ONB-011"), [alert.id]
    S["request:invoice_stop"], S["request:charging_switch"], S["request:thresholds"] = ([], "pause"), ([], "off"), ([], "1.5", "4")
    S["request:job_retry"], S["request:certification_mode"] = ([], None, "dunning"), ([], "audit", None)
    S["request:pilot_company"], S["revoke:pilot_company"], S["request:scope_identity"] = [org.id, scope.id], [pilot.id], [scope.id, org.id]
    S["request:monitor_change"], S["request:source_review"], S["request:source_reviewed"] = ([monitor.id], "LOWER_TIER"), ([review.id], "DISMISSED"), [due.id]
    S["request:source_retire"], S["request:provider_stop"], S["request:pause_drill"] = [source.id], ([], None, "Taxco"), ([org.id], "start")
    w.update(T=T, S=S)
    return w


#: Built from rows only a whole flow makes. Their screens' own tests open them; here only the 404 and the 403 are checked.
ELSEWHERE = {"withdraw:staged_rate", "withdraw:tax_code_set", "withdraw:rule_pack", "withdraw:market_availability", "request:shadow_pack", "request:fixture_signing",
             "request:manifest_aside", "request:policy_reversal", "request:gate_go", "request:owner_approval"}


def _params(key, said):
    ids, mode, flag = (*said, None, None)[:3] if isinstance(said, tuple) else (said, None, None)
    action, type_ = key.split(":")
    return {k: v for k, v in dict(action=action, type=type_, id=ids, mode=mode, flag=flag).items() if v not in (None, [])}


def _fine(key, text):
    assert text and text.endswith(".") and 15 < len(text) < 420, (key, text)
    assert not EMAIL.search(text) and "Private" not in text and "None" not in text and "  " not in text, (key, text)


def test_every_tenant_text_and_another_organizations_row_is_not_found(world, client_for):
    db = world["db"]
    assert set(world["T"]) == set(rest.TENANT)                        # a new box needs its row here
    stranger = put(db, User, email="s@example.com", role=UserRole.ORG_ADMIN, organization_id=world["other"].id, is_active=True)
    db.commit()
    texts = {}
    client = client_for(world["person"])
    for key, said in world["T"].items():
        r = client.get(HELP, params=_params(key, said))
        assert r.status_code == 200, (key, r.text)
        texts[key] = r.json()["suggestion"]
        _fine(key, texts[key])
    assert texts["request:contract_end"] == "End contract CT-1 (version 1), from 1 Jan 2026 to 31 Dec 2026, worth GBP 1,200.00, before its term is over."
    assert "(now GBP 50.00)" in texts["request:approval_limit"] and "••••6789" in texts["request:certificate_replace"]
    client = client_for(stranger)
    for key, said in world["T"].items():
        if key != "request:approval_limit":
            assert client.get(HELP, params=_params(key, said)).status_code == 404, key


def test_only_who_may_do_it_is_told(world, client_for):
    db = world["db"]
    for role in (UserRole.BILLING_ADMIN, UserRole.FINANCE_APPROVER, UserRole.AUDITOR):
        u = put(db, User, email=f"{role.value}@example.com", role=role, organization_id=world["org"].id, is_active=True)
        db.commit()
        client = client_for(u)
        for key, (roles, _) in rest.TENANT.items():
            assert (client.get(HELP, params=_params(key, world["T"][key])).status_code == 200) == (role.value in roles), (role, key)
    client = client_for(world["person"])
    for key in rest.STAFF:
        assert client.get(STAFF_HELP, params=_params(key, world["S"].get(key) or [1])).status_code == 403, key


def test_every_staff_text(world, client_for):
    db = world["db"]
    assert set(world["S"]) | ELSEWHERE == set(rest.STAFF)
    from app.modules.tax.certification_enforcement import CapabilityFlag

    world["S"]["request:certification_mode"] = ([], "audit", next(iter(CapabilityFlag.__members__)))
    texts = {}
    admin = _admin(db, "p380@zoiko.example")
    world["S"]["request:platform_roles"] = [admin.id]
    db.add_all(UserPlatformRole(user_id=admin.id, platform_role=r) for r in PlatformRole if r != PlatformRole.PLATFORM_ADMINISTRATOR)
    db.commit()
    client = client_for(admin)
    for key, said in world["S"].items():
        params = _params(key, said)
        if key == "request:platform_roles":
            params["platform_role"] = [PlatformRole.PLATFORM_ADMINISTRATOR.value]
        r = client.get(STAFF_HELP, params=params)
        assert r.status_code == 200, (key, r.text)
        texts[key] = r.json()["suggestion"]
        _fine(key, texts[key])
    assert texts["request:classification"] == "Change ZO3 from Commercial Standalone to Sandbox: test organisation, no platform charge."
    assert texts["request:complimentary"] == "ZO3 gets Professional without a platform invoice: agreed free of charge."
    assert texts["request:quote_discount"] == "Agreed discount of GBP 100.00 on quote Q-1, 10% of GBP 1,000.00."
    for key in ELSEWHERE - {"request:gate_go", "request:owner_approval"}:
        assert client.get(STAFF_HELP, params=_params(key, [987654])).status_code == 404, key


def test_a_staff_account_without_the_capability_is_refused(world, client_for):
    from app.core.capabilities import has_capability

    db = world["db"]
    reader = _admin(db, "r380@zoiko.example", PlatformRole.FINANCE_READONLY)
    db.commit()
    client, refused = client_for(reader), 0
    for key, (needs, _) in rest.STAFF.items():
        needs = (needs,) if isinstance(needs, str) else needs or ()
        if needs and not any(has_capability(reader, n) for n in needs):
            refused += 1
            assert client.get(STAFF_HELP, params=_params(key, world["S"].get(key) or [1])).status_code == 403, key
    assert refused > 5


@pytest.mark.parametrize("field", smart_reason.FIELDS)
def test_its_use_is_recorded_under_every_name_a_request_gives_the_reason(world, client_for, field):
    """The middleware itself, with a small app behind it that says what an audit entry would hold."""
    from fastapi import Body, FastAPI
    from fastapi.testclient import TestClient

    out = client_for(world["person"]).get(HELP, params=_params("request:contract_end", world["T"]["request:contract_end"])).json()
    app = FastAPI()
    app.add_middleware(smart_reason.SmartReasonMiddleware)

    @app.post("/x")
    def x(body: dict = Body(...)):
        return smart_reason.stamp({}) or {}

    post = lambda text, mark: TestClient(app).post("/x", json={field: text}, headers={H: f"{out['token']}.{mark}"}).json()  # noqa: E731
    assert post(out["suggestion"], "1")[smart_reason.KEY] == {"action": "request:contract_end", "use": "suggested, used as-is", "reason": out["suggestion"]}
    assert post(out["suggestion"] + " Agreed by phone.", "1")[smart_reason.KEY]["use"] == "suggested, edited"
    assert post("My own words", "0")[smart_reason.KEY]["use"] == "typed"
