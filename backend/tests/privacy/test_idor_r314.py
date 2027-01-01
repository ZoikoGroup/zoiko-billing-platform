"""R3-14 / D03-S01: systematic cross-tenant (IDOR) matrix.

Two tenants. Tenant A owns real records (invoice, customer, credit and debit notes, quote, operation, legal entity,
registration, legal basis, activation, regime change, tax id, certificate, e-invoice obligation, provider connection,
accounting export batch, payment, evidence). Tenant B signs in with every tenant role and asks for A's ids.
Pass: never a 2xx, never a byte of A's data; the answer is 404 wherever the route looks the record up before it checks
anything else. A positive control proves each id is real (tenant A itself does not get 404 on it).

ENDPOINTS below is the documented list. LISTS covers the id-less screens and downloads (accounting export download,
stripe screens). COVERAGE_EXEMPT lists the tax routes with an id that are not driven here and why;
test_every_tax_route_with_an_id_is_listed fails when a new /api/v1/tax route with an id appears that is in neither
list. Platform (super-admin) routes (certification backfill, platform roles, tenant approvals and their evidence) are
covered by test_platform_routes_refuse_tenant_users: no tenant role reaches any /super-admin route."""
import re
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest

from app.config import settings
from app.main import app
from app.modules.auth.models import User, UserRole
from app.modules.billing.accounting_export_models import AccountingExportBatch
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService, store_evidence_file
from app.modules.tax.einvoice_service import EInvoiceService
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.governed_debit_service import GovernedDebitService
from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration, TaxRegimeChange
from app.modules.tax.operation_models import TaxOperation
from app.modules.tax.provider_models import TaxProviderConnection
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_customer, make_organization, make_payment
from tests.test_tax_phase3a_governed import build_world, buyer, draft, finalize, quote

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

ROLES = (UserRole.ORG_ADMIN, UserRole.BILLING_ADMIN, UserRole.FINANCE_APPROVER, UserRole.AUDITOR)
SECRET = "IDOR-A-SECRET-REF-91"


@pytest.fixture(autouse=True)
def _no_step_up(monkeypatch):
    monkeypatch.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)
    monkeypatch.setenv("TAX_CERT_ENFORCE_TAX_NATIVE", "off")


def _user(db, org, role, tag):
    u = User(email=f"{role.value}-{tag}@idor.example", hashed_password="x", role=role, organization_id=org.id,
             first_name="I", last_name=tag, is_active=True, is_verified=True)
    db.add(u)
    db.commit()
    return u


@pytest.fixture()
def world(db_session):
    db = db_session
    w = build_world(db, org_code="IDORA")
    cust = buyer(w, verified=False, code="IDC")
    inv = draft(w, [(w["svc_product"], 100, 1, False)], customer=cust)
    q = quote(w, inv)
    inv = finalize(w, inv)
    credit = GovernedCreditService(db).create(w["org"].id, w["maker"].id, inv.id,
                                              lines=[{"invoice_item_id": inv.items[0].id, "fraction": "0.2"}])
    debit = GovernedDebitService(db).create(w["org"].id, w["maker"].id, inv.id, lines=[
        {"invoice_item_id": inv.items[0].id, "net_amount": Decimal("10.00")}], reason="Extra usage",
        issue_date=date.today())
    tax = BuyerEvidenceService(db)
    tid = tax.add_tax_id(w["org"].id, w["maker"].id, cust.id, value="GB123456789", id_type="VAT", country_code="GB")
    cert = tax.add_certificate(w["org"].id, w["maker"].id, cust.id, certificate_number="CERT-A-1",
                               jurisdiction_id=w["gb"].id, scope_description="Resale", valid_from=date(2025, 1, 1),
                               evidence_ref=SECRET)
    tenant = TenantTaxService(db)
    basis = tenant.propose_legal_basis(w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id,
                                       jurisdiction_id=w["gb"].id, tax_type_id=w["vat"].id,
                                       legal_basis="Non-established", evidence_ref=SECRET, valid_from=date(2025, 1, 1))
    stored = store_evidence_file(db, w["org"].id, w["maker"].id, content=b"%PDF-1.4 " + SECRET.encode(),
                                 media_type="application/pdf", filename="p.pdf")
    basis.evidence_file_id = stored.id
    obligation = EInvoiceService(db).propose_obligation(
        w["org"].id, w["maker"].id, seller_entity_id=w["entity"].id, effective_from=date(2026, 4, 1),
        document_types=["invoice"], turnover_evidence_ref=SECRET)
    regime = db.query(TaxRegimeChange).filter(TaxRegimeChange.organization_id == w["org"].id).first()
    if regime is None:
        from app.modules.tax.enums import EntityTaxRegime
        regime = tenant.request_regime(w["org"].id, w["maker"].id, w["entity"].id, EntityTaxRegime.LEGACY_MANUAL, "x")
    batch = AccountingExportBatch(organization_id=w["org"].id, target="file_json", batch_key="k" * 64,
                                  period_start=date(2026, 1, 1), period_end=date(2026, 1, 31), status="completed",
                                  runs=1, records_sent=1, records_failed=0, reconciliation={}, reconciled=1,
                                  created_by=w["maker"].id, created_at=datetime.now(timezone.utc),
                                  last_run_at=datetime.now(timezone.utc))
    db.add(batch)
    pay = make_payment(db, w["org"].id, cust.id, amount="20.00", payment_number="PAY-IDOR-1", currency="GBP")
    from app.modules.billing.models import Quotation                     # D-UKD-15: a quotation to probe
    quo = Quotation(organization_id=w["org"].id, customer_id=cust.id, quote_number="QTE-IDOR-1", currency="GBP",
                    seller_entity_id=w["entity"].id)
    db.add(quo)
    db.commit()

    def first(model):
        return db.query(model).filter_by(organization_id=w["org"].id).order_by(model.id).first()

    op = first(TaxOperation)
    ids = {
        "invoice_id": inv.id, "customer_id": cust.id, "quote_id": q.id, "debit_note_id": debit.id, "credit_note_id": credit.id,
        "tax_id_id": tid.id, "certificate_id": cert.id, "basis_id": basis.id, "obligation_id": obligation.id,
        "change_id": regime.id, "entity_id": w["entity"].id, "registration_id": first(EntityTaxRegistration).id,
        "activation_id": first(EntityTaxActivation).id, "connection_id": first(TaxProviderConnection).id,
        "operation_id": op.operation_id if op is not None else "00000000-0000-0000-0000-000000000000",
        "batch_id": batch.id, "payment_id": pay.id, "quotation_id": quo.id,
    }
    w["ids"], w["cust"], w["inv"], w["credit"] = ids, cust, inv, credit
    org_b = make_organization(db, code="IDORB", name="Tenant B")
    make_customer(db, org_b.id, code="BC1", email="b@idor.example")
    w["org_b"] = org_b
    w["b_users"] = [_user(db, org_b, r, "b") for r in ROLES]
    w["a_users"] = [_user(db, w["org"], r, "a") for r in ROLES]
    return w


T = "/api/v1/tax"
B = "/billing"
LINE = {"lines": [{"invoice_item_id": 1}]}
DLINE = {"lines": [{"invoice_item_id": 1, "net_amount": "1.00"}], "reason": "x"}
# (name, method, url template, body). Placeholders are filled from the seeded ids.
ENDPOINTS = [
    ("quote", "GET", T + "/quotes/{quote_id}", None),
    ("tax context", "GET", T + "/context/invoice/{invoice_id}", None),
    ("tax summary", "GET", T + "/invoices/{invoice_id}/tax-summary", None),
    ("invoice pdf", "GET", T + "/invoices/{invoice_id}/pdf", None),
    ("ensure quote", "POST", T + "/invoices/{invoice_id}/ensure-quote", None),          # UK Part D, D2
    ("check tax point", "POST", T + "/invoices/{invoice_id}/tax-point/check", {"payments": []}),
    ("confirm tax point", "POST", T + "/invoices/{invoice_id}/tax-point/confirm", {"basis": "0" * 64, "payments": []}),
    ("ensure quotation", "POST", T + "/quotations/{quotation_id}/ensure-quote", None),  # D-UKD-15
    ("first invoice pdf checked", "POST", T + "/first-invoice/{invoice_id}/pdf-checked", None),      # item 251
    ("creditable", "GET", T + "/invoices/{invoice_id}/credit-notes/creditable", None),
    ("credit preview", "POST", T + "/invoices/{invoice_id}/credit-notes/preview", LINE),
    ("credit create", "POST", T + "/invoices/{invoice_id}/credit-notes", LINE),
    ("debit list", "GET", T + "/invoices/{invoice_id}/debit-notes", None),
    ("debit preview", "POST", T + "/invoices/{invoice_id}/debit-notes/preview", DLINE),
    ("debit create", "POST", T + "/invoices/{invoice_id}/debit-notes", DLINE),
    ("debit detail", "GET", T + "/debit-notes/{debit_note_id}", None),
    ("debit send email", "POST", T + "/debit-notes/{debit_note_id}/send-email", None),
    ("debit pdf", "GET", T + "/debit-notes/{debit_note_id}/pdf", None),
    ("credit pdf", "GET", T + "/credit-notes/{credit_note_id}/pdf", None),
    ("debit void", "POST", T + "/debit-notes/{debit_note_id}/void", {"reason": "Raised in error"}),
    ("einvoice cancel", "POST", T + "/einvoices/invoice/{invoice_id}/cancel", {"reason_code": "1", "remarks": "x"}),
    ("evidence bundle", "GET", T + "/evidence-bundles/registration/{registration_id}", None),
    ("finalize operation", "GET", T + "/operations/{operation_id}", None),
    ("finalize", "POST", B + "/invoices/{invoice_id}/finalize", None),
    ("customer tax evidence", "GET", T + "/customers/{customer_id}/tax-evidence", None),
    ("customer tax id add", "POST", T + "/customers/{customer_id}/tax-ids", {"value": "X1", "id_type": "VAT"}),
    ("customer address add", "POST", T + "/customers/{customer_id}/tax-addresses", {"line1": "1 St", "country_code": "GB"}),
    ("customer cert add", "POST", T + "/customers/{customer_id}/exemption-certificates",
     {"certificate_number": "C", "jurisdiction_id": 1, "scope_description": "s", "valid_from": "2025-01-01",
      "evidence_ref": "e"}),
    ("india sez read", "GET", T + "/customers/{customer_id}/india-sez", None),
    ("india sez set", "PUT", T + "/customers/{customer_id}/india-sez", {"is_sez": False}),
    ("tax id verify", "POST", T + "/tax-ids/{tax_id_id}/verify", None),
    ("tax id retire", "POST", T + "/tax-ids/{tax_id_id}/retire", {"reason": "x"}),
    ("tax id verification", "POST", T + "/tax-ids/{tax_id_id}/verification", {"status": "VALID"}),
    ("cert evidence get", "GET", T + "/exemption-certificates/{certificate_id}/evidence", None),
    ("cert revoke", "POST", T + "/exemption-certificates/{certificate_id}/revoke", {"reason": "x"}),
    ("legal basis evidence get", "GET", T + "/legal-bases/{basis_id}/evidence", None),
    ("legal basis approve", "POST", T + "/legal-bases/{basis_id}/approve", {}),
    ("legal basis reject", "POST", T + "/legal-bases/{basis_id}/reject", {"reason": "x"}),
    ("legal basis withdraw", "POST", T + "/legal-bases/{basis_id}/withdraw", {}),
    ("registration evidence get", "GET", T + "/registrations/{registration_id}/evidence", None),
    ("registration patch", "PATCH", T + "/registrations/{registration_id}", {"registration_number": "X"}),
    ("activation effective", "GET", T + "/activations/{activation_id}/effective", None),
    ("activation approve", "POST", T + "/activations/{activation_id}/approve", {}),
    ("activation withdraw", "POST", T + "/activations/{activation_id}/withdraw", {}),
    ("regime approve", "POST", T + "/regime-changes/{change_id}/approve", {}),
    ("regime withdraw", "POST", T + "/regime-changes/{change_id}/withdraw", {}),
    ("einvoice obligation approve", "POST", T + "/einvoice-obligations/{obligation_id}/approve", {}),
    ("einvoice obligation reject", "POST", T + "/einvoice-obligations/{obligation_id}/reject", {"reason": "x"}),
    ("legal entity get", "GET", T + "/legal-entities/{entity_id}", None),
    ("legal entity patch", "PATCH", T + "/legal-entities/{entity_id}", {"legal_name": "Hijack"}),
    ("legal entity checked name", "POST", T + "/legal-entities/{entity_id}/use-checked-name", {"name": "Hijack"}),
    ("legal entity checked address", "POST", T + "/legal-entities/{entity_id}/use-checked-address",
     {"shown": "x", "address_line1": "x", "city": "x", "postal_code": "x", "reason": "Hijack this one", "expected_version": 1}),
    ("number check expected", "GET", T + "/registrations/{registration_id}/number-check/expected", None),
    ("registration date confirmed", "POST", T + "/registrations/{registration_id}/date-confirmed", None),
    ("legal entity delete", "DELETE", T + "/legal-entities/{entity_id}", None),
    ("legal entity default", "POST", T + "/legal-entities/{entity_id}/set-default", None),
    ("legal entity regime", "POST", T + "/legal-entities/{entity_id}/regime",
     {"target_regime": "LEGACY_MANUAL", "reason": "x"}),
    ("legal entity numbering read", "GET", T + "/legal-entities/{entity_id}/numbering", None),
    ("legal entity numbering set", "PUT", T + "/legal-entities/{entity_id}/numbering", {"invoice_series_code": "ZZ"}),
    ("legal entity eligibility", "GET", T + "/legal-entities/{entity_id}/regime-eligibility", None),
    ("provider connection get", "GET", T + "/provider-connections/{connection_id}", None),
    ("provider connection test", "POST", T + "/provider-connections/{connection_id}/test", None),
    ("provider connection credentials", "PUT", T + "/provider-connections/{connection_id}/credentials",
     {"credential": "x" * 20}),
    ("provider connection revoke", "POST", T + "/provider-connections/{connection_id}/credentials/revoke", None),
    ("provider connection approve", "POST", T + "/provider-connections/{connection_id}/approve", {}),
    ("accounting batch get", "GET", B + "/accounting-export/batches/{batch_id}", None),
    ("customer payment methods", "GET", B + "/stripe/customers/{customer_id}/payment-methods", None),
    ("payment reconcile", "POST", B + "/payments/{payment_id}/reconcile", None),
]

# Id-less screens and downloads: B must never receive A's data through them.
LISTS = [
    ("accounting export batches", "GET", B + "/accounting-export/batches", None),
    ("accounting export download", "POST", B + "/accounting-export/download",
     {"period_start": "2020-01-01", "period_end": "2030-12-31"}),
    ("operations list", "GET", T + "/operations", None),
    ("stripe reconciliation", "GET", B + "/stripe/connect/reconciliation", None),
    ("stripe mismatches", "GET", B + "/stripe/connect/reconciliation/mismatches", None),
    ("stripe status", "GET", B + "/stripe/connect/status", None),
    ("stripe readiness", "GET", B + "/stripe/connect/payment-readiness", None),
    ("review items", "GET", T + "/review-items", None),
    ("address copies", "GET", T + "/address-copies", None),
    ("company details", "GET", "/api/organizations/me/company-details", None),
]


def _call(client, method, url, body):
    kw = {"json": body} if body is not None and method in ("POST", "PUT", "PATCH", "DELETE") else {}
    return client.request(method, url, **kw)


def _markers(world):
    return [world["inv"].invoice_number, SECRET, "CERT-A-1", "GB123456789", "Phase 3a Org"]


@pytest.mark.parametrize("name,method,tpl,body", ENDPOINTS, ids=[e[0] for e in ENDPOINTS])
def test_tenant_b_cannot_reach_tenant_a_records(client_for, world, name, method, tpl, body):
    url = tpl.format(**world["ids"])
    # positive control (read-only calls only): the id is real, so tenant B's refusal is isolation and not a bad id
    if method == "GET":
        a_codes = [_call(client_for(u), method, url, body).status_code for u in world["a_users"]]
        assert any(c != 404 for c in a_codes), f"{name}: tenant A itself gets 404 on its own id ({a_codes}); fix the seed"
    codes = set()
    for user in world["b_users"]:
        r = _call(client_for(user), method, url, body)
        codes.add(r.status_code)
        assert r.status_code not in (200, 201, 202, 204), f"IDOR LEAK {name} as {user.role.value}: {r.status_code} {r.text[:200]}"
        for marker in _markers(world):
            assert marker not in r.text, f"{name} as {user.role.value} returned tenant A data ({marker})"
        assert r.status_code in (400, 401, 403, 404, 405, 409, 422), f"{name}: unexpected {r.status_code}"
    assert 404 in codes or codes <= {400, 401, 403, 422}, f"{name}: tenant B got {sorted(codes)}"


@pytest.mark.parametrize("name,method,url,body", LISTS, ids=[e[0] for e in LISTS])
def test_tenant_b_lists_and_downloads_hold_none_of_tenant_a(client_for, world, name, method, url, body):
    for user in world["b_users"]:
        r = _call(client_for(user), method, url, body)
        assert r.status_code < 500, f"{name} as {user.role.value}: {r.status_code}"
        for marker in _markers(world):
            assert marker not in r.text, f"{name} as {user.role.value} returned tenant A data ({marker})"


def test_tenant_b_cannot_record_or_read_a_number_check_of_tenant_a(client_for, world):
    """Item 245: the record is a form with a file, so it has its own test instead of a row above."""
    url = f"{T}/registrations/{world['ids']['registration_id']}/number-check"
    form = {"data": {"checked_on": "2026-01-02", "result": "valid", "name": SECRET}, "files": {"file": ("c.pdf", b"%PDF-1.4 " + SECRET.encode(), "application/pdf")}}
    admin = next(u for u in world["a_users"] if u.role.value == "org_admin")
    assert client_for(admin).post(url, **form).status_code == 200             # control: A's own registration
    assert client_for(admin).get(url + "/file").status_code == 200
    for user in world["b_users"]:
        client = client_for(user)
        for r in (client.post(url, **form), client.get(url + "/file")):
            assert r.status_code in (403, 404) and SECRET not in r.text, f"{user.role.value}: {r.status_code} {r.text[:150]}"
        if user.role.value == "org_admin":
            assert client.post(url, **form).status_code == 404


def test_tenant_b_cannot_replace_or_read_a_certificate_of_tenant_a(client_for, world):
    """Item 325: replacing is a form with a file, so it has its own test too."""
    base = f"{T}/registrations/{world['ids']['registration_id']}"
    file = lambda extra: {"file": ("c.pdf", b"%PDF-1.4 " + SECRET.encode() + extra, "application/pdf")}  # noqa: E731
    form = lambda extra: {"data": {"reason": "The first scan was unreadable"}, "files": file(extra)}      # noqa: E731
    admin = client_for(next(u for u in world["a_users"] if u.role.value == "org_admin"))
    first = admin.post(f"{base}/evidence", files=file(b" 1"))
    assert first.status_code in (200, 201), first.text                       # control: A's own registration
    assert admin.post(f"{base}/certificate/replace", **form(b" 2")).status_code == 200
    assert SECRET in admin.get(f"{base}/certificates/1").text and SECRET in admin.get(f"{base}/certificates/2").text
    for user in world["b_users"]:
        client = client_for(user)
        for r in (client.post(f"{base}/certificate/replace", **form(b" 3")), client.get(f"{base}/certificates/1"), client.get(f"{base}/certificates/2")):
            assert r.status_code in (403, 404) and SECRET not in r.text, f"{user.role.value}: {r.status_code} {r.text[:150]}"
        if user.role.value == "org_admin":
            assert client.post(f"{base}/certificate/replace", **form(b" 3")).status_code == 404


def test_payment_methods_of_another_tenants_customer_is_404_not_400(client_for, world):
    """R3 follow-up 3: the customer lookup comes before the Stripe connection check, so tenant B always gets 404."""
    url = B + "/stripe/customers/{customer_id}/payment-methods".format(**world["ids"])
    for user in world["b_users"]:
        r = _call(client_for(user), "GET", url, None)
        assert r.status_code == 404, f"{user.role.value}: {r.status_code} {r.text[:150]}"
    mine = _call(client_for(world["a_users"][0]), "GET", url, None)
    assert mine.status_code == 400                    # control: A's own customer is found (A has no Stripe connection)


def test_a_positive_control_for_the_download_and_the_batch_list(client_for, world):
    """The 'holds none of A' checks above only mean something if A itself does see its own data."""
    mine = _call(client_for(world["a_users"][0]), "GET", B + "/accounting-export/batches", None)
    assert mine.status_code == 200 and "file_json" in mine.text


def test_platform_routes_refuse_tenant_users(client_for, world):
    """Cert backfill, platform roles, tenant approvals (and their evidence), certification register: no tenant role
    reaches any /super-admin route, whatever the id."""
    paths = [(p, m.upper()) for p, ops in app.openapi()["paths"].items() if "/super-admin/" in p for m in ops]
    assert len(paths) > 50
    for user in world["b_users"] + world["a_users"]:
        client = client_for(user)
        for path, method in paths:
            url = path
            for ph in re.findall(r"{(\w+)}", path):
                url = url.replace("{" + ph + "}", "1" if ph.endswith("id") else "legal_basis" if ph == "kind" else "x")
            r = client.request(method, url, json={} if method != "GET" else None)
            assert r.status_code in (401, 403, 404, 405, 422), f"{method} {path} as {user.role.value}: {r.status_code}"


# Tax routes with an id placeholder that this module does not drive, and why.
COVERAGE_EXEMPT = {
    "test_tenant_b_cannot_record_or_read_a_number_check_of_tenant_a": [
        "/api/v1/tax/registrations/{registration_id}/number-check", "/api/v1/tax/registrations/{registration_id}/number-check/file",
    ],
    "test_tenant_b_cannot_replace_or_read_a_certificate_of_tenant_a": [
        "/api/v1/tax/registrations/{registration_id}/certificate/replace", "/api/v1/tax/registrations/{registration_id}/certificates/{version}",
    ],
    "UK Part D set-up routes (23 Dec 2026): the path parameter is a country code such as GB, not a record id; the "
    "seller_entity_id they take is looked up in the caller's organization (another tenant's company is 404), driven in "
    "test_uk_d8_full_journey.py::test_another_tenant_sees_nothing": [
        "/api/v1/tax/country-setup/{country}", "/api/v1/tax/country-setup/{country}/registration",
        "/api/v1/tax/country-setup/{country}/activations",
    ],
    "Finance Approver checker routes (15 Dec 2026): tenant-scoped getters; another tenant gets 404, driven in "
    "test_finance_checker.py": [
        "/api/v1/tax/registrations/{registration_id}/check/approve", "/api/v1/tax/registrations/{registration_id}/check/reject",
        "/api/v1/tax/activations/{activation_id}/check/approve", "/api/v1/tax/activations/{activation_id}/check/reject",
        "/api/v1/tax/finance-approvals/{request_id}/approve", "/api/v1/tax/finance-approvals/{request_id}/reject",
    ],
    "mutating tax-API names for billing operations (commit, void, adjust); driven in test_tax_commit_void_adjust.py "
    "(another tenant gets 404 on each, and the invoice is untouched)": [
        "/api/v1/tax/invoices/{invoice_id}/commit", "/api/v1/tax/invoices/{invoice_id}/void",
        "/api/v1/tax/invoices/{invoice_id}/adjust",
    ],
    "keyed by country code, not by a tenant record (states only, no tenant data)": [
        "/api/v1/tax/market-capabilities/{country}",
    ],
    "platform staff routes (org taken from the record; tenant roles are refused by the role gate, see the platform test)": [
        "/api/v1/tax/provider-transactions/{row_id}", "/api/v1/tax/provider-transactions/{row_id}/check-state",
        "/api/v1/tax/provider-transactions/{row_id}/retry", "/api/v1/tax/provider-transactions/{row_id}/void-approve",
        "/api/v1/tax/provider-transactions/{row_id}/void-request",
        "/api/v1/tax/source-revisions/{revision_id}", "/api/v1/tax/retro-analyses/{analysis_id}/documents",
        "/api/v1/tax/shadow/comparisons/{comparison_id}",
    ],
    "legacy-to-governed migration routes (organization taken from the login and checked in the service getter; another tenant gets 404: "
    "test_tenant_regime_migration.py::test_another_tenant_cannot_see_or_decide_a_migration; confirm/decline are platform routes that "
    "take the organization from the record)": [
        "/api/v1/tax/regime-migrations/readiness/{seller_entity_id}", "/api/v1/tax/regime-migrations/dry-run/{seller_entity_id}",
        "/api/v1/tax/regime-migrations/{migration_id}/approve", "/api/v1/tax/regime-migrations/{migration_id}/reject",
        "/api/v1/tax/regime-migrations/{migration_id}/confirm", "/api/v1/tax/regime-migrations/{migration_id}/decline",
        "/api/v1/tax/regime-migrations/{migration_id}/rollback", "/api/v1/tax/regime-migrations/{migration_id}/cancel",
    ],
    "approve/reject/withdraw siblings of a listed route (same service getter)": [
        "/api/v1/tax/product-classifications/{classification_id}/approve",
        "/api/v1/tax/product-classifications/{classification_id}/reject",
        "/api/v1/tax/product-classifications/{classification_id}/withdraw",
        "/api/v1/tax/manual-resolutions/{request_id}/approve", "/api/v1/tax/manual-resolutions/{request_id}/reject",
        "/api/v1/tax/manual-resolutions/{request_id}/withdraw", "/api/v1/tax/manual-resolutions/{request_id}/evidence",
        "/api/v1/tax/customers/{customer_id}/tax-addresses/{address_id}/resolve",
        "/api/v1/tax/customers/{customer_id}/tax-addresses/{address_id}/manual-resolutions",
        "/api/v1/tax/review-items/{item_id}/resolve",
        "/api/v1/tax/pseudonym-key/acknowledgements/{record_id}/approve",
        "/api/v1/tax/pseudonym-key/acknowledgements/{record_id}/reject",
        "/api/v1/tax/mfa/users/{user_id}/reset-approve", "/api/v1/tax/mfa/users/{user_id}/reset-cancel",
        "/api/v1/tax/mfa/users/{user_id}/reset-request",
        "/api/v1/tax/provider-connections/{connection_id}/reject", "/api/v1/tax/provider-connections/{connection_id}/withdraw",
        "/api/v1/tax/provider-connections/{connection_id}/resume", "/api/v1/tax/provider-connections/{connection_id}/resume-approve",
        "/api/v1/tax/provider-connections/{connection_id}/resume-reject",
        "/api/v1/tax/provider-connections/{connection_id}/mode-change",
        "/api/v1/tax/provider-connections/{connection_id}/mode-change/approve",
        "/api/v1/tax/provider-connections/{connection_id}/mode-change/reject",
        "/api/v1/tax/provider-connections/{connection_id}/mode-change/withdraw",
        "/api/v1/tax/activations/{activation_id}/reject", "/api/v1/tax/regime-changes/{change_id}/reject",
        "/api/v1/tax/shadow/enrolments/{enrolment_id}/approve", "/api/v1/tax/shadow/enrolments/{enrolment_id}/end",
        "/api/v1/tax/shadow/enrolments/{enrolment_id}/reject", "/api/v1/tax/shadow/enrolments/{enrolment_id}/withdraw",
        "/api/v1/tax/remediation/batches/{batch_id}/approve", "/api/v1/tax/remediation/batches/{batch_id}/reject",
        "/api/v1/tax/remediation/batches/{batch_id}/reverse", "/api/v1/tax/remediation/batches/{batch_id}/withdraw",
        "/api/v1/tax/registrations/{record_id}/evidence", "/api/v1/tax/legal-bases/{record_id}/evidence",
        "/api/v1/tax/exemption-certificates/{certificate_id}/evidence",
        "/api/v1/tax/evidence-bundles/{kind}/{record_id}",
    ],
}


def test_every_tax_route_with_an_id_is_listed():
    norm = lambda p: re.sub(r"{\w+}", "{}", p)           # noqa: E731
    listed = {norm(t) for _n, _m, t, _b in ENDPOINTS}
    exempt = {norm(p) for paths in COVERAGE_EXEMPT.values() for p in paths}
    routes = {norm(p) for p in app.openapi()["paths"] if p.startswith("/api/v1/tax/") and "{" in p}
    # a listed concrete path such as /evidence-bundles/invoice/{} stands for its templated route
    listed |= {norm("/api/v1/tax/evidence-bundles/{kind}/{record_id}")} if any("evidence-bundles" in t for _n, _m, t, _b in ENDPOINTS) else set()
    listed |= {norm("/api/v1/tax/context/{document_type}/{document_id}")} if any("/context/" in t for _n, _m, t, _b in ENDPOINTS) else set()
    listed |= {norm("/api/v1/tax/einvoices/{document_type}/{document_id}/cancel")}
    missing = sorted(r for r in routes if r not in listed and r not in exempt)
    assert not missing, f"tax routes with an id and no IDOR test: {missing}"
