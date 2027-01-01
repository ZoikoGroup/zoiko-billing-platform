"""UK VAT, the full check (28 Dec 2026): a governed UK company next to an Indian organization, on PostgreSQL.

The organization's own company (PRIMARY, India) stays on manual tax. UK1 (Zoiko Test UK Ltd) is set up, approved and
switched to governed VAT through the real endpoints: the tenant's Finance Approver first, then a Zoiko Tenant Tax Approver
who did not publish the market. Rule pack GB v3 and the VAT rate are published in the test registry by two other people.

Every test runs on its own copy of a throwaway database next to BILLING_DATABASE_URL (localhost only, see _db_guard). The
rows are never written directly: people act through the API. Emails are caught at the SMTP call, so what is checked is the
exact message and attachment a customer would get. All names, numbers and addresses are made up."""
import io
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from app.config import settings
from app.core.dependencies import get_current_user
from app.database import get_db
from app.main import app
from app.modules.auth.models import PlatformRole, User, UserPlatformRole, UserRole
from app.modules.billing.models import BillingCustomer, Invoice, InvoiceStatus, Product
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax import tenant_migration as tm
from app.modules.tax.enums import EntityTaxRegime, SupplyCategory
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.policy_service import TaxCodeSetService
from tests._db_guard import is_local_database_url
from tests.conftest import make_organization
from tests.privacy.conftest import make_super_admin
from tests.test_tax_phase3b_packs import _source, _user, build_world
from tests.test_uk_b5_digital_pack import DIGITAL, _open_classes, _publish

PG_URL = (settings.BILLING_DATABASE_URL or "").strip()
IS_PG = PG_URL.startswith("postgresql")
pytestmark = [pytest.mark.skipif(not IS_PG, reason="needs a local PostgreSQL in BILLING_DATABASE_URL (CI has one)"),
              pytest.mark.usefixtures("fixed_fx_rate")]

T, CS, MIG = "/api/v1/tax", "/api/v1/tax/country-setup", "/api/v1/tax/regime-migrations"
INV, QUO, PAY, CUS, CN = "/billing/invoices", "/billing/quotations", "/billing/payments", "/billing/customers", "/billing/credit-notes"
TODAY = date.today()
WHY = {"reason": "Checked the certificate and agreed"}
D = Decimal
SELLER = ("Zoiko Test UK Ltd", "10 Example Street", "London", "EC1A 1AA", "GB123456789")
#: Everything that belongs to the organization or its Indian company. None of it may reach UK1's customers.
NOT_UK1 = ("Zoiko Test India", "Zoiko Test Group", "29ABCDE1234F1Z5", "GSTIN", "IFSC", "MG Road", "Bengaluru", "Karnataka",
           "560001", "India", "+91 80 5550 0100", "accounts@india.example.com", "india.example.com")


# ── the world, built once and copied for each test ───────────────────────────────────────────────────────────────

#: Any fixed number: every test process on the same server takes this one lock before it creates or drops a database.
_DB_COPY_LOCK = 118_2026


def _admin_sql(*statements):
    """CREATE / DROP DATABASE, one process at a time.

    Names carry the process id, so runs never share data. But several processes copying a database at the same moment can
    make PostgreSQL on Windows fail with "could not extend file … Bad file descriptor" (it says "Check free disk space";
    the disk was fine). The lock belongs to this connection, so it is let go even if a statement fails."""
    engine = create_engine(PG_URL, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with engine.connect() as c:
            c.execute(text("SELECT pg_advisory_lock(:k)"), {"k": _DB_COPY_LOCK})
            for s in statements:
                c.execute(text(s))
    finally:
        engine.dispose()


def _url(name):
    return make_url(PG_URL).set(database=name)


def _migrate(name):
    """The real schema, triggers included: `alembic upgrade head` on the new database, as the deployment does."""
    env = {**os.environ, "BILLING_DATABASE_URL": _url(name).render_as_string(hide_password=False)}
    run = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr[-2000:]


def _open(name):
    engine = create_engine(_url(name))
    return engine, sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)()


def _patch(mp):
    from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

    mp.setattr(EntitlementEnforcementService, "assert_within_limit", lambda *a, **k: None)   # no plans in the test database
    mp.setattr(settings, "TENANT_REGIME_MIGRATION", True)
    mp.setattr(settings, "TAX_REGISTRY_STEP_UP_REQUIRED", False)                            # MFA: covered elsewhere
    mp.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_activation.checker": "enforce"})


class World:
    """One person acts at a time, through the API."""

    def __init__(self, db):
        self.db = db

    def as_(self, who):
        user = self.db.query(User).filter(User.email == f"{who}@example.com").one()
        app.dependency_overrides[get_db] = lambda: self.db
        app.dependency_overrides[get_current_user] = lambda: user
        return TestClient(app, raise_server_exceptions=False)

    @property
    def org_id(self):
        return self.db.query(User).filter(User.email == "admin@example.com").one().organization_id

    @property
    def uk1(self):
        return self.db.query(SellerLegalEntity).filter_by(organization_id=self.org_id, entity_code="UK1").one()

    def product(self, name):
        return self.db.query(Product).filter_by(organization_id=self.org_id, name=name).one()


def ok(r, code=200):
    assert r.status_code == code, r.text
    return r.json()


def _build(db, mp):
    w = build_world(db, org_code="UKPLAT")                      # the registry, its sources and rate; services market open
    for ref in ("UK-04", "UK-06"):
        _source(w, w["gb"]["component"].authority, ref)
    codes = TaxCodeSetService(db)
    cs = codes.draft(actor_id=w["reviewer"].id)
    for code, name, category in (("DIG-STD", "Digital services, standard rate", SupplyCategory.DIGITAL),
                                 ("SVC-STD", "Services, standard rate", SupplyCategory.SERVICES)):
        codes.upsert_code(actor_id=w["reviewer"].id, version_id=cs.id, code=code, name=name, supply_category=category,
                          registry_product_scope="GENERAL")
    codes.validate(actor_id=w["reviewer"].id, version_id=cs.id)
    codes.submit(actor_id=w["reviewer"].id, version_id=cs.id, reason="UK pilot codes")
    codes.approve(actor_id=w["publisher"].id, version_id=cs.id)
    codes.publish(actor_id=w["publisher"].id, version_id=cs.id)
    db.commit()
    _open_classes(w, DIGITAL)
    _publish(w, "3")
    _patch(mp)                                                  # from here on both approvals are enforced

    org = make_organization(db, code="UKVAT", name="Zoiko Test Group")
    for who, role in (("admin", UserRole.ORG_ADMIN), ("maker", UserRole.BILLING_ADMIN), ("finance", UserRole.FINANCE_APPROVER)):
        _user(db, f"{who}@example.com", role, org.id)
    make_super_admin(db, "zoiko.approver@example.com", PlatformRole.TENANT_TAX_APPROVER)
    w["publisher"].email = "market.publisher@example.com"       # published the market above
    primary = LegalEntityService(db).ensure_default_entity(org.id)
    db.commit()
    x = World(db)
    ok(x.as_("admin").patch(f"{T}/legal-entities/{primary.id}", json={
        "legal_name": "Zoiko Test India Pvt Ltd", "country_code": "IN", "address_line1": "12 MG Road", "city": "Bengaluru",
        "postal_code": "560001"}))
    cfg = BillingConfigurationService(db)
    cfg.get_configuration(org.id)
    cfg.update_configuration(org.id, x.db.query(User).filter_by(email="admin@example.com").one().id,
                             company_name="Zoiko Test India Pvt Ltd", country="India", address_line1="12 MG Road",
                             city="Bengaluru", state="Karnataka", postal_code="560001", gst_number="29ABCDE1234F1Z5",
                             billing_phone="+91 80 5550 0100", phone="+91 80 5550 0100",
                             billing_email="accounts@india.example.com", support_email="accounts@india.example.com",
                             email="accounts@india.example.com", website="https://india.example.com",
                             invoice_watermark=None)

    # UK1: company, VAT number, digital sales, and the move to governed VAT
    eid = ok(x.as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "UK1", "legal_name": "Zoiko Test UK Ltd", "country_code": "GB", "address_line1": "10 Example Street",
        "city": "London", "postal_code": "EC1A 1AA", "timezone": "Europe/London"}), 201)["id"]
    reg = ok(x.as_("admin").post(f"{CS}/GB/registration", json={"seller_entity_id": eid, "registration_number": "GB 123 4567 89",
                                                                "valid_from": "2026-01-01"}))
    ok(x.as_("finance").post(f"{T}/registrations/{reg['registration_id']}/check/approve", json=WHY))
    approve_sales(x, ["B2B_DIGITAL", "B2C_DIGITAL"])
    for name in ("SaaS", "Setup fee"):
        db.add(Product(organization_id=org.id, name=name, code=name.upper().replace(" ", "-"), default_price=100))
    db.commit()
    classify(x, "SaaS", "DIG-STD")
    mig = ok(x.as_("admin").post(MIG, json={"seller_entity_id": eid, "effective_date": TODAY.isoformat(),
                                            "reason": "UK pilot: governed VAT"}), 201)
    ok(x.as_("finance").post(f"{MIG}/{mig['id']}/approve", json=WHY))
    ok(x.as_("zoiko.approver").post(f"{MIG}/{mig['id']}/confirm", json=WHY))
    tm.apply_due(db, TODAY)
    db.commit()


@pytest.fixture(scope="module")
def template():
    assert is_local_database_url(PG_URL)
    name = f"uk_vat_tpl_{os.getpid()}"
    _admin_sql(f"DROP DATABASE IF EXISTS {name}", f"CREATE DATABASE {name}")
    _migrate(name)
    engine, db = _open(name)
    mp = pytest.MonkeyPatch()
    saved = dict(app.dependency_overrides)
    try:
        # Same defaults as every other test (tests/conftest.py), which are not in force yet for a module fixture. The
        # retention gate stays ON: the version published here must be the one listed in retention.json.
        mp.setattr(settings, "TAX_REGRESSION_REQUIRED", False)
        mp.setattr(settings, "TAX_RETRO_PREVIEW_REQUIRED", False)
        mp.setattr(settings, "TAX_RULE_PACK_RETENTION_REQUIRED", True)
        mp.setattr("app.database.email_session", sessionmaker(bind=engine, autoflush=False))
        _build(db, mp)
    finally:
        mp.undo()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(saved)
        db.close()
        engine.dispose()
    yield name
    _admin_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture()
def db_session(template):
    name = template.replace("tpl", "run")
    _admin_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)", f"CREATE DATABASE {name} TEMPLATE {template}")
    engine, db = _open(name)
    try:
        yield db
    finally:
        db.close()
        engine.dispose()
        _admin_sql(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


@pytest.fixture()
def x(db_session, client_for, monkeypatch):
    """UK1 is governed; digital services and the SaaS product are approved; services are not asked for yet."""
    assert db_session.get_bind().dialect.name == "postgresql"
    _patch(monkeypatch)
    w = World(db_session)
    w.mails = []

    def smtp(cfg, msg, sender, to, **kw):
        w.mails.append(_mail(msg))

    monkeypatch.setattr("app.services.email_service._send_with_retry", smtp)
    assert w.uk1.tax_regime == EntityTaxRegime.GOVERNED and not w.uk1.is_default
    primary = LegalEntityService(db_session).get_default_entity(w.org_id)
    assert (primary.entity_code, primary.country_code, primary.tax_regime) == ("PRIMARY", "IN", EntityTaxRegime.LEGACY_MANUAL)
    return w


@pytest.fixture()
def uk(x):
    """The same with all four sale types and the setup fee approved."""
    approve_sales(x, ["B2B_SERVICES", "B2C_SERVICES"])
    classify(x, "Setup fee", "SVC-STD")
    return x


# ── what the people do ───────────────────────────────────────────────────────────────────────────────────────────

def approve_sales(w, types):
    items = ok(w.as_("admin").post(f"{CS}/GB/activations", json={"seller_entity_id": w.uk1.id, "sale_types": types,
                                                                 "effective_from": "2026-01-01"}))["items"]
    assert [i["result"] for i in items] == ["created"] * len(types)
    for i in items:
        ok(w.as_("finance").post(f"{T}/activations/{i['activation_id']}/check/approve", json=WHY))
        ok(w.as_("zoiko.approver").post(f"{T}/activations/{i['activation_id']}/approve", json=WHY))


def classify(w, product, code):
    tc = next(c for c in ok(w.as_("maker").get(f"{CS}/tax-codes"))["items"] if c["code"] == code)
    prop = ok(w.as_("maker").post(f"{CS}/products", json={"items": [{"product_id": w.product(product).id,
                                                                     "tax_code_id": tc["tax_code_id"]}]}))["items"][0]
    assert prop["result"] == "created", prop
    # The approver is told, and the notice opens this request (item 127)
    w.db.expire_all()
    from app.modules.notifications.models import InAppNotification

    assert w.db.query(InAppNotification).filter(
        InAppNotification.link == f"/billing/approvals?open=product_classification:{prop['proposal_id']}").count() == 1
    ok(w.as_("finance").post(f"{T}/product-classifications/{prop['proposal_id']}/approve", json=WHY))


def customer(w, name="Leeds Buyer Ltd", **over):
    body = {"company_name": name, "display_name": name, "currency": "GBP", "customer_type": "business",
            "email": f"{name.lower().replace(' ', '.')}@example.com", "billing_country": "United Kingdom",
            "billing_address": "5 Sample Road, Leeds, LS1 1AA", **over}
    c = ok(w.as_("maker").post(CUS, json=body), 201)
    res = ok(w.as_("maker").post(f"{CS}/customers", json={"items": [{
        "customer_id": c["id"], "country_code": "GB", "subdivision_code": "ENG", "postal_code": "LS1 1AA", "city": "Leeds"}]}))
    assert res["items"][0]["result"] == "created"
    return c


def lines(w, *rows):
    """rows: (product name, unit price, quantity[, extra])"""
    return [{"line_number": n, "product_id": w.product(r[0]).id, "description": r[0], "unit_price": r[1], "quantity": r[2],
             "tax_percentage": "0", "price_source": "negotiated", **(r[3] if len(r) > 3 else {})} for n, r in enumerate(rows, start=1)]


def draft(w, cust, rows, *, currency="GBP", **over):
    c = w.as_("maker")
    inv = ok(c.post(INV, json={"customer_id": cust["id"], "issue_date": TODAY.isoformat(), "tax_date": TODAY.isoformat(),
                               "due_date": (TODAY + timedelta(days=30)).isoformat(), "seller_entity_id": w.uk1.id,
                               "currency": currency, **over}), 201)
    ok(c.put(f"{INV}/{inv['id']}/items", json={"items": lines(w, *rows)}))
    out = ok(c.post(f"{T}/invoices/{inv['id']}/ensure-quote"))            # what the screen does after a save
    return inv["id"], out["quote"]


def sent(w, cust, rows, **over):
    inv_id, q = draft(w, cust, rows, **over)
    assert q["status"] == "QUOTED", q
    ok(w.as_("maker").post(f"{INV}/{inv_id}/send-email"))
    w.db.expire_all()
    assert w.db.get(Invoice, inv_id).status == InvoiceStatus.SENT
    return inv_id


def amounts(doc):
    return tuple(D(str(doc[k])) for k in ("subtotal", "tax_amount", "total_amount"))


def invoice(w, inv_id):
    return ok(w.as_("maker").get(f"{INV}/{inv_id}"))


def line_vat(w, inv_id):
    rows = ok(w.as_("maker").get(f"{INV}/{inv_id}/items"))
    return [(r["description"], D(r["tax_percentage"]), D(r["tax_amount"])) for r in sorted(rows, key=lambda r: r["line_number"])]


def pay(w, cust, inv_id, amount):
    p = ok(w.as_("maker").post(PAY, json={"customer_id": cust["id"], "amount": amount, "currency": "GBP",
                                          "payment_type": "manual", "payment_date": TODAY.isoformat()}), 201)
    ok(w.as_("maker").post(f"{PAY}/{p['id']}/allocate", json={"invoice_id": inv_id, "amount": amount}), 201)
    w.db.expire_all()


# ── what the customer reads ──────────────────────────────────────────────────────────────────────────────────────

def pdf_text(content):
    """The text of a PDF. Amounts print as "GBP 120.00"; written here as £120.00, as in the emails."""
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(content)).pages).replace("GBP ", "£")


def flat(s):
    return re.sub(r"\s+", " ", s)


def _mail(msg):
    html = pdf = None
    for part in msg.walk():
        if part.get_content_type() == "text/html":
            html = part.get_payload(decode=True).decode("utf-8")
        elif part.get_filename() and part.get_filename().endswith(".pdf"):
            pdf = part.get_payload(decode=True)
    from email.header import decode_header, make_header

    head = {k: str(make_header(decode_header(msg.get(k) or ""))) for k in ("From", "Reply-To", "Subject")}
    body = re.sub(r"<style.*?</style>", " ", html or "", flags=re.S)
    return SimpleNamespace(sender=head["From"], reply_to=head["Reply-To"], subject=head["Subject"], html=html,
                           text=flat(re.sub(r"<[^>]+>", " ", body)), pdf=pdf_text(pdf) if pdf else None)


def download(w, kind, doc_id):
    r = w.as_("finance").get(f"{T}/{kind}/{doc_id}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
    return pdf_text(r.content)


def marks(pdf):
    found = {ln.strip() for ln in pdf.splitlines()}
    return [m for m in ("DRAFT", "PAID", "VOID") if m in found]


def seller_is_uk1(content, *, full=True):
    s = flat(content)
    for part in SELLER if full else SELLER[:1]:
        assert part in s, f"missing {part!r} in: {s}"
    for other in NOT_UK1:
        assert other.lower() not in s.lower(), f"{other!r} printed in: {s}"
    assert not re.search(r"\bN/?A\b", s), f"'NA' printed in: {s}"


def mail_is_uk1(mail, *, full=True):
    assert mail.sender.startswith("Zoiko Test UK Ltd"), mail.sender
    seller_is_uk1(mail.text, full=full)
    for other in ("india.example.com", "+91"):
        assert other not in mail.html
    assert mail.reply_to == "accounts@india.example.com"      # not printed, but a customer's reply still reaches somebody
    if mail.pdf:
        seller_is_uk1(mail.pdf)


# ── 1. services sale types ───────────────────────────────────────────────────────────────────────────────────────

def _sale_states(w):
    step = ok(w.as_("admin").get(f"{CS}/GB", params={"seller_entity_id": w.uk1.id}))["steps"]["sale_types"]
    return {i["key"]: (i["state"], i["waiting_for"]) for i in step["items"]}


def test_01_services_are_requested_and_approved_by_two_people_and_never_by_the_market_publisher(x):
    items = ok(x.as_("admin").post(f"{CS}/GB/activations", json={
        "seller_entity_id": x.uk1.id, "sale_types": ["B2B_SERVICES", "B2C_SERVICES"], "effective_from": "2026-01-01"}))["items"]
    ids = [i["activation_id"] for i in items]
    assert _sale_states(x)["B2B_SERVICES"][0] == "waiting"
    # Zoiko cannot go first, the person who asked cannot approve, and a reason is required
    assert x.as_("zoiko.approver").post(f"{T}/activations/{ids[0]}/approve", json=WHY).status_code in (400, 403, 409)
    assert x.as_("admin").post(f"{T}/activations/{ids[0]}/check/approve", json=WHY).status_code in (400, 403)
    assert x.as_("finance").post(f"{T}/activations/{ids[0]}/check/approve", json={"reason": "ok"}).status_code in (400, 422)
    for i in ids:
        ok(x.as_("finance").post(f"{T}/activations/{i}/check/approve", json=WHY))
    assert _sale_states(x)["B2B_SERVICES"] == ("waiting", "Zoiko's Tenant Tax Approver")
    # the publisher of the market is refused: without the approver role, and also when they hold it
    publisher = x.db.query(User).filter_by(email="market.publisher@example.com").one()
    assert x.as_("market.publisher").post(f"{T}/activations/{ids[0]}/approve", json=WHY).status_code == 403
    x.db.add(UserPlatformRole(user_id=publisher.id, platform_role=PlatformRole.TENANT_TAX_APPROVER))
    x.db.commit()
    x.db.expire_all()
    r = x.as_("market.publisher").post(f"{T}/activations/{ids[0]}/approve", json=WHY)
    assert r.status_code == 403 and "published this market" in r.text, r.text
    assert x.as_("zoiko.approver").post(f"{T}/activations/{ids[0]}/approve", json={"reason": "ok"}).status_code in (400, 422)
    for i in ids:
        ok(x.as_("zoiko.approver").post(f"{T}/activations/{i}/approve", json=WHY))
    assert _sale_states(x) == {k: ("approved", None) for k in ("B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL")}


# ── 2. a services product ────────────────────────────────────────────────────────────────────────────────────────

def test_02_a_setup_fee_is_held_until_its_code_and_the_sale_type_are_approved(x):
    cust = customer(x)
    inv_id, q = draft(x, cust, [("Setup fee", "50.00", "1")])

    def held(quote):
        assert quote is None or (quote["status"] not in ("QUOTED", "VALIDATED") and quote.get("tax_amount") is None), quote
        for path in ("finalize", "send-email"):
            assert x.as_("maker").post(f"{INV}/{inv_id}/{path}").status_code == 400
        x.db.expire_all()
        assert x.db.get(Invoice, inv_id).status == InvoiceStatus.DRAFT and x.mails == []
        text_ = download(x, "invoices", inv_id)
        assert "Not worked out yet" in text_ and "0%" not in text_ and marks(text_) == ["DRAFT"]

    held(q)
    classify(x, "Setup fee", "SVC-STD")                                      # the code alone is not enough
    held(ok(x.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"])
    approve_sales(x, ["B2B_SERVICES", "B2C_SERVICES"])
    q = ok(x.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))["quote"]
    assert q["status"] == "QUOTED", q
    ok(x.as_("maker").post(f"{INV}/{inv_id}/finalize"))
    assert amounts(invoice(x, inv_id)) == (D("50"), D("10"), D("60"))
    text_ = flat(download(x, "invoices", inv_id))
    assert "Setup fee" in text_ and "20%" in text_ and "£60.00" in text_


# ── 3. several lines, rounding, discounts ────────────────────────────────────────────────────────────────────────

ROWS = [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1"), ("SaaS", "33.33", "3")]


def test_03_vat_is_rounded_half_up_on_each_line_and_the_lines_add_up(uk):
    """GB v3: PER_LINE, HALF_UP. 3 x 33.33 = 99.99, VAT 19.998 -> 20.00."""
    from app.modules.tax.rule_packs.gb_vat_v3 import UkVatDomesticServicesV3 as Pack

    assert (Pack.rounding_rule.name, Pack.rounding_mode.name) == ("PER_LINE", "HALF_UP")
    inv_id = sent(uk, customer(uk), ROWS)
    assert line_vat(uk, inv_id) == [("SaaS", D("20"), D("20.00")), ("Setup fee", D("20"), D("10.00")), ("SaaS", D("20"), D("20.00"))]
    assert amounts(invoice(uk, inv_id)) == (D("249.99"), D("50.00"), D("299.99"))
    s = flat(download(uk, "invoices", inv_id))
    for part in ("£249.99", "£50.00", "£299.99", "£33.33", "£99.99", "Subtotal excluding VAT £249.99", "Net/unit", "VAT rate"):
        assert part in s, (part, s)


def test_03b_per_line_rounding_is_not_the_same_as_rounding_the_total(uk):
    """Three lines of 0.33: 0.066 -> 0.07 each = 0.21. Rounding the total once would give 0.20."""
    inv_id = sent(uk, customer(uk), [("SaaS", "0.33", "1")] * 3)
    assert amounts(invoice(uk, inv_id)) == (D("0.99"), D("0.21"), D("1.20"))


def test_03c_a_line_discount_reduces_the_vat(uk):
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1", {"discount_percentage": "10"}), ("Setup fee", "50.00", "1")])
    assert [v[2] for v in line_vat(uk, inv_id)] == [D("18.00"), D("10.00")]
    inv = invoice(uk, inv_id)
    assert (D(inv["tax_amount"]), D(inv["total_amount"])) == (D("28.00"), D("168.00"))
    s = flat(download(uk, "invoices", inv_id))
    for part in ("£100.00 less 10% discount", "£90.00", "Subtotal excluding VAT £140.00", "£28.00", "£168.00"):
        assert part in s, (part, s)


def test_03d_an_invoice_discount_reduces_the_vat_on_every_line(uk):
    """10% off 249.99: line VAT 18.00 + 9.00 + 18.00 (89.99 x 20% = 17.998)."""
    inv_id = sent(uk, customer(uk), ROWS, discount_percentage="10")
    inv = invoice(uk, inv_id)
    assert D(inv["tax_amount"]) == D("45.00") and D(inv["total_amount"]) == D("269.99"), inv
    s = flat(download(uk, "invoices", inv_id))
    assert "The invoice discount of 10% is already taken off every line." in s and "£224.99" in s and "£45.00" in s and "£269.99" in s, s


# ── 4, 5. who buys ───────────────────────────────────────────────────────────────────────────────────────────────

def _required_details(w, inv_id, buyer, rows):
    """VAT Regulations 1995 reg 14(1): what a UK VAT invoice states."""
    s = flat(download(w, "invoices", inv_id))
    inv = invoice(w, inv_id)
    assert re.search(r"^\S+/\d{4}/\d+$|^\S+$", inv["invoice_number"]) and inv["invoice_number"] in s
    assert "Invoice date" in s and "VAT tax point" in s and TODAY.strftime("%Y") in s
    seller_is_uk1(s)
    for part in (*buyer, *rows, "20%", "Subtotal excluding VAT", "VAT at 20%", "Total including VAT", "£"):
        assert part in s, (part, s)
    return s


def test_04_a_private_person_pays_20_percent_and_gets_every_required_detail(uk):
    cust = customer(uk, "Jane Sample", customer_type="individual")
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")])
    assert amounts(invoice(uk, inv_id)) == (D("150"), D("30"), D("180"))
    s = _required_details(uk, inv_id, ("Jane Sample", "5 Sample Road, Leeds, LS1 1AA"), ("SaaS", "Setup fee"))
    assert s.count("VAT No:") == 1                                           # the seller's only


def test_05_a_business_customers_vat_number_is_printed(uk):
    cust = customer(uk, "York Trading Ltd", vat_number="GB 987 6543 21")
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")])
    assert amounts(invoice(uk, inv_id)) == (D("150"), D("30"), D("180"))
    s = _required_details(uk, inv_id, ("York Trading Ltd", "5 Sample Road, Leeds, LS1 1AA"), ("SaaS", "Setup fee"))
    assert re.search(r"VAT No: GB ?987 ?6543 ?21", s) and s.count("VAT No:") == 2


def test_05b_a_vat_registered_business_without_an_address_is_not_invoiced(uk):
    cust = customer(uk, "No Street Ltd", vat_number="GB987654321", billing_address=None)
    inv_id, _ = draft(uk, cust, [("SaaS", "100.00", "1")])
    r = uk.as_("maker").post(f"{INV}/{inv_id}/finalize")
    assert r.status_code == 400 and "address" in r.json()["message"]


@pytest.mark.parametrize("bad", ["GB12345", "GB12345678X", "123456789012345", "GB1234567890"])
def test_05c_a_badly_formatted_uk_vat_number_is_rejected(uk, bad):
    body = {"company_name": "Bad Number Ltd", "display_name": "Bad Number Ltd", "email": "bad.number@example.com",
            "billing_country": "United Kingdom", "currency": "GBP", "vat_number": bad}
    r = uk.as_("maker").post(CUS, json=body)
    assert r.status_code in (400, 422) and "9 digits" in r.text, (r.status_code, r.text)
    assert uk.db.query(BillingCustomer).filter_by(company_name="Bad Number Ltd").count() == 0
    good = customer(uk, "Good Number Ltd", vat_number="GB987654321")
    r = uk.as_("maker").put(f"{CUS}/{good['id']}", json={"vat_number": bad})
    assert r.status_code in (400, 422) and "9 digits" in r.text, (r.status_code, r.text)


@pytest.mark.parametrize("number,country", [("GB 123 4567 89", "GB"), ("123456789", "GB"), ("GB123456789001", "GB"), ("GBGD001", "GB"),
                                            ("XI123456789", "GB"), ("DE811234567", "GB"), ("12345", "IN"), ("", "GB"), (None, "GB")])
def test_05d_real_formats_and_other_countries_numbers_are_accepted_as_typed(number, country):
    from app.modules.billing.utils.validators import validate_uk_vat_number

    assert validate_uk_vat_number(number, country) == (number or None)


# ── 6. credit note ───────────────────────────────────────────────────────────────────────────────────────────────

def _credit(w, inv_id, fraction):
    rows = ok(w.as_("maker").get(f"{INV}/{inv_id}/items"))
    note = ok(w.as_("maker").post(f"{T}/invoices/{inv_id}/credit-notes", json={
        "lines": [{"invoice_item_id": r["id"], "fraction": fraction} for r in rows], "reason": "Service cancelled"}), 201)
    assert w.as_("maker").post(f"{CN}/{note['credit_note_id']}/approve").status_code in (400, 403)   # not the maker
    ok(w.as_("finance").post(f"{CN}/{note['credit_note_id']}/approve", params=WHY))
    ok(w.as_("maker").post(f"{CN}/{note['credit_note_id']}/issue"))
    w.db.expire_all()
    return note


@pytest.mark.parametrize("fraction,expected", [("1", ("150", "30", "180")), ("0.5", ("75", "15", "90"))])
def test_06_a_credit_note_reverses_the_vat_and_refers_to_the_invoice(uk, fraction, expected):
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")])
    number = invoice(uk, inv_id)["invoice_number"]
    note = _credit(uk, inv_id, fraction)
    assert amounts(note) == tuple(map(D, expected))
    assert note["credit_note_number"] and note["credit_note_number"] != number
    pdf = download(uk, "credit-notes", note["credit_note_id"])
    s = flat(pdf)
    seller_is_uk1(s)
    for part in ("Credit Note", note["credit_note_number"], "Issue Date", f"Against invoice {number} dated",
                 "Leeds Buyer Ltd", "20%", "VAT credited", *(f"£{D(v):.2f}" for v in expected)):
        assert part in s, (part, s)
    assert marks(pdf) == [] and "Draft" not in s, s
    ok(uk.as_("maker").post(f"{CN}/{note['credit_note_id']}/send-email"))
    mail_is_uk1(uk.mails[-1])
    assert "Credit Note" in uk.mails[-1].pdf and "Draft" not in uk.mails[-1].pdf


# ── 7. payment ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_07_a_part_payment_leaves_a_balance_and_the_rest_marks_it_paid(uk):
    cust = customer(uk)
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")])
    pay(uk, cust, inv_id, "80.00")
    inv = invoice(uk, inv_id)
    assert inv["status"].lower() == "partially_paid" and D(inv["balance_due"]) == D("100.00")
    pdf = download(uk, "invoices", inv_id)
    assert marks(pdf) == [] and "£100.00" in pdf and "£80.00" in pdf
    pay(uk, cust, inv_id, "100.00")
    inv = invoice(uk, inv_id)
    assert inv["status"].lower() == "paid" and D(inv["balance_due"]) == 0 and D(inv["tax_amount"]) == D("30")
    pdf = download(uk, "invoices", inv_id)
    assert marks(pdf) == ["PAID"]
    seller_is_uk1(pdf)


def test_07b_the_payment_receipt_names_the_company_that_was_paid(uk):
    cust = customer(uk)
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1")])
    pay(uk, cust, inv_id, "120.00")
    assert len(uk.mails) == 2
    mail_is_uk1(uk.mails[-1])


def test_07c_a_receipt_never_guesses_between_two_companies(uk):
    """Open invoices from both companies: the customer's "Billed by" company decides; without one, Billing Settings as before."""
    from app.modules.billing.services.issuing_company import payment_issuer_branding

    cust = customer(uk)
    sent(uk, cust, [("SaaS", "100.00", "1")])
    c = uk.as_("maker")
    inv = ok(c.post(INV, json={"customer_id": cust["id"], "issue_date": TODAY.isoformat(), "currency": "GBP"}), 201)
    ok(c.put(f"{INV}/{inv['id']}/items", json={"items": [{"line_number": 1, "description": "Consulting", "quantity": "1",
                                                          "unit_price": "10", "tax_percentage": "0"}]}))
    ok(c.post(f"{INV}/{inv['id']}/finalize"))
    payment = SimpleNamespace(customer_id=cust["id"], currency="GBP")
    assert payment_issuer_branding(uk.db, uk.org_id, payment) == {}
    ok(c.put(f"{CUS}/{cust['id']}", json={"billed_by_entity_id": uk.uk1.id}))
    assert payment_issuer_branding(uk.db, uk.org_id, payment)["company_name"] == "Zoiko Test UK Ltd"


# ── 8. dollars ───────────────────────────────────────────────────────────────────────────────────────────────────

def test_08_an_invoice_in_dollars_is_held_and_never_issued_without_sterling_vat(uk):
    """Gap, on purpose: GB v3 covers GBP only. A UK VAT invoice in another currency must also show the VAT in sterling, so
    until that is built the invoice is held with the reason and nothing reaches the customer."""
    inv_id, q = draft(uk, customer(uk), [("SaaS", "100.00", "1")], currency="USD")
    assert q["status"] not in ("QUOTED", "VALIDATED") and "USD" in str(q), q
    for path in ("finalize", "send-email"):
        assert uk.as_("maker").post(f"{INV}/{inv_id}/{path}").status_code == 400
    assert uk.mails == []
    s = download(uk, "invoices", inv_id)
    assert "Not worked out yet" in s and marks(s) == ["DRAFT"]


# ── 9. quotation to invoice ──────────────────────────────────────────────────────────────────────────────────────

def test_09_a_quotation_becomes_an_invoice_with_the_same_vat(uk):
    cust = customer(uk)
    c = uk.as_("maker")
    q = ok(c.post(QUO, json={"customer_id": cust["id"], "seller_entity_id": uk.uk1.id, "currency": "GBP",
                             "valid_until": (TODAY + timedelta(days=30)).isoformat()}), 201)
    ok(c.post(f"{QUO}/{q['id']}/items/bulk", json={"items": lines(uk, *ROWS)}), 201)
    q = ok(c.post(f"{QUO}/{q['id']}/recalculate"))
    assert amounts(q) == (D("249.99"), D("50.00"), D("299.99"))
    ok(c.post(f"{QUO}/{q['id']}/send"))
    mail = uk.mails[-1]
    mail_is_uk1(mail)
    assert "HSN" not in mail.pdf and "Total incl. VAT £299.99" in flat(mail.pdf), mail.pdf
    assert "£299.99" in mail.pdf and "£50.00" in mail.pdf and marks(mail.pdf) == [] and "Draft" not in mail.pdf, mail.pdf
    ok(c.post(f"{QUO}/{q['id']}/accept"))
    inv = ok(c.post(f"{QUO}/{q['id']}/convert-to-invoice", params={"issue_date": TODAY.isoformat(),
                                                                   "due_date": (TODAY + timedelta(days=30)).isoformat()}))
    assert inv["seller_entity_id"] == uk.uk1.id
    # the tax date is a person's decision, never copied: until it is set the invoice is held, with the reason
    r = c.post(f"{INV}/{inv['id']}/send-email")
    assert r.status_code == 400 and "needs a tax date" in r.json()["message"]
    ok(c.put(f"{INV}/{inv['id']}", json={"tax_date": TODAY.isoformat()}))
    ok(c.post(f"{T}/invoices/{inv['id']}/ensure-quote"))
    assert amounts(invoice(uk, inv["id"])) == amounts(q)
    ok(c.post(f"{INV}/{inv['id']}/send-email"))
    assert amounts(invoice(uk, inv["id"])) == amounts(q)
    assert [v[2] for v in line_vat(uk, inv["id"])] == [D("20.00"), D("10.00"), D("20.00")]
    mail_is_uk1(uk.mails[-1])


# ── 10. who sells, everywhere ────────────────────────────────────────────────────────────────────────────────────

def test_10_every_copy_of_an_invoice_names_uk1_and_only_a_draft_says_draft(uk):
    cust = customer(uk)
    inv_id, _ = draft(uk, cust, [("SaaS", "100.00", "1")])
    pdf = download(uk, "invoices", inv_id)
    assert marks(pdf) == ["DRAFT"]
    seller_is_uk1(pdf)
    ok(uk.as_("maker").post(f"{INV}/{inv_id}/send-email"))
    mail = uk.mails[-1]
    mail_is_uk1(mail)
    assert marks(mail.pdf) == [] and "£120.00" in mail.text
    pdf = download(uk, "invoices", inv_id)
    assert marks(pdf) == []
    seller_is_uk1(pdf)
    link = ok(uk.as_("maker").get(f"{INV}/{inv_id}/public-link"))
    token = re.search(r"/invoice/([^/?\s\"']+)", str(link)).group(1)
    from app.modules.billing.services.invoice_service import InvoiceService

    seller_is_uk1(str(InvoiceService(uk.db).get_public_invoice(token)).replace("None", ""))


def test_10b_the_indian_companys_own_invoice_still_prints_the_organizations_details(uk):
    """The other side of the same rule: hiding them on UK1's documents must not hide them on the company they belong to."""
    primary = LegalEntityService(uk.db).get_default_entity(uk.org_id)
    c = uk.as_("maker")
    cust = customer(uk, "Second Buyer Ltd")
    inv = ok(c.post(INV, json={"customer_id": cust["id"], "issue_date": TODAY.isoformat(), "currency": "INR"}), 201)
    assert inv["seller_entity_id"] == primary.id
    ok(c.put(f"{INV}/{inv['id']}/items", json={"items": [{"line_number": 1, "description": "Consulting", "quantity": "1",
                                                          "unit_price": "1000", "tax_percentage": "18"}]}))
    s = flat(download(uk, "invoices", inv["id"]))
    for part in ("Zoiko Test India Pvt Ltd", "12 MG Road", "29ABCDE1234F1Z5", "+91 80 5550 0100", "accounts@india.example.com"):
        assert part in s, (part, s)
    assert "Zoiko Test UK Ltd" not in s


# ── items 83 to 90: the wizard's estimate, contact details, tax name ─────────────────────────────────────────────

def estimate(w, cust, rows, *, who="maker", seller=None, currency="GBP", code=200, **over):
    items = [{k: i.get(k) for k in ("product_id", "quantity", "unit_price", "discount_percentage", "is_tax_inclusive") if k in i}
             for i in lines(w, *rows)]
    return ok(w.as_(who).post(f"{T}/invoices/estimate", json={
        "customer_id": cust["id"], "seller_entity_id": seller or w.uk1.id, "currency": currency, "tax_date": TODAY.isoformat(),
        "items": items, **over}), code)


def _row_counts(w):
    from app.modules.billing.models import InvoiceItem
    from app.modules.tax.quote_models import TaxQuote

    w.db.expire_all()
    return tuple(w.db.query(m).count() for m in (Invoice, InvoiceItem, TaxQuote))


def test_11_the_estimate_equals_the_saved_invoice_and_stores_nothing(uk):
    cust = customer(uk)
    rows = [("SaaS", "33.33", "3", {"discount_percentage": "10"}), ("Setup fee", "50.55", "1"), ("SaaS", "0.03", "1")]
    before = _row_counts(uk)
    e = estimate(uk, cust, rows, discount_percentage="5")
    assert (e["action"], e["tax_word"], e["reason"]) == ("estimated", "VAT", None)
    assert _row_counts(uk) == before
    inv_id, q = draft(uk, cust, rows, discount_percentage="5")
    worked_out = {k: D(v) for k, v in e["totals"].items()}
    assert worked_out.pop("total_excluding_tax").quantize(D("0.01")) == D("133.54")          # the wizard's extra line (item 394)
    assert worked_out == {k: D(v) for k, v in q["totals"].items()}
    assert [(D(a["rate"]), D(a["tax_amount"]), D(a["line_total"])) for a in e["lines"]] == [
        (D(b["effective_rate"]), D(b["tax_amount"]), D(b["line_total"])) for b in q["lines"]]
    plain = estimate(uk, cust, [("SaaS", "100.00", "1")])
    assert (D(plain["totals"]["tax_amount"]), D(plain["totals"]["total_amount"])) == (D("20"), D("120"))


def test_11b_an_estimate_that_cannot_be_worked_out_says_why_and_is_never_zero(x):
    cust = customer(x)
    e = estimate(x, cust, [("Setup fee", "50.00", "1")])                    # no approved tax code yet
    assert (e["action"], e["totals"], e["lines"]) == ("held", None, []) and e["reason"] and e["next_steps"]
    assert estimate(x, cust, [("SaaS", "10.00", "1")], currency="USD")["action"] == "held"
    primary = LegalEntityService(x.db).get_default_entity(x.org_id)
    manual = estimate(x, cust, [("SaaS", "10.00", "1")], seller=primary.id)
    assert (manual["action"], manual["totals"], manual["tax_word"]) == ("not_governed", None, None)


def test_11d_an_estimate_never_waits_for_the_audit_log_and_writes_nothing_to_it(uk):
    """Item 131: the certification check wrote a "would have blocked" row, which takes the platform-wide audit lock. While
    another transaction held it, the wizard said "Working it out…" until its 30 second timeout."""
    from app.modules.super_admin.models import PlatformAuditLog

    cust = customer(uk)
    rows = uk.db.query(PlatformAuditLog).count()
    uk.db.commit()
    other = create_engine(uk.db.get_bind().url, poolclass=NullPool)
    try:
        with other.connect() as holder:
            holder.execute(text("SELECT pg_advisory_xact_lock(849302751)"))      # audit_service.py: the audit chain's lock
            uk.db.execute(text("SET lock_timeout = '3s'"))
            uk.db.commit()
            e = estimate(uk, cust, [("SaaS", "100.00", "1")])
            holder.rollback()
    finally:
        other.dispose()
    assert (e["action"], D(e["totals"]["tax_amount"]), D(e["totals"]["total_amount"])) == ("estimated", D("20"), D("120"))
    uk.db.expire_all()
    assert uk.db.query(PlatformAuditLog).count() == rows


def test_11c_an_estimate_needs_the_same_permission_as_a_quote_and_stays_inside_the_organization(uk):
    cust = customer(uk)
    other = make_organization(uk.db, code="OTHER", name="Other Org")
    _user(uk.db, "other@example.com", UserRole.BILLING_ADMIN, other.id)
    _user(uk.db, "viewer@example.com", UserRole.AUDITOR, uk.org_id)
    uk.db.commit()
    assert estimate(uk, cust, [("SaaS", "10.00", "1")], who="other")["action"] == "not_governed"
    body = {"customer_id": cust["id"], "seller_entity_id": uk.uk1.id, "currency": "GBP", "tax_date": TODAY.isoformat(),
            "items": [{"quantity": "1", "unit_price": "10"}]}
    assert uk.as_("viewer").post(f"{T}/invoices/estimate", json=body).status_code == 403


def test_12_the_companys_own_contact_details_are_printed_and_can_be_removed(uk):
    uid, c = uk.uk1.id, uk.as_("admin")
    out = ok(c.patch(f"{T}/legal-entities/{uid}", json={"contact_email": " billing@uk.example.com ", "contact_phone": "+44 20 7946 0000"}))
    assert (out["contact_email"], out["contact_phone"]) == ("billing@uk.example.com", "+44 20 7946 0000")
    buyer = customer(uk)
    inv_id = sent(uk, buyer, [("SaaS", "100.00", "1")])
    mail = uk.mails[-1]
    for content in (mail.pdf, download(uk, "invoices", inv_id)):
        seller_is_uk1(content)
        assert "billing@uk.example.com" in content and "+44 20 7946 0000" in content
    seller_is_uk1(mail.text)
    assert "mailto:billing@uk.example.com" in mail.html and "+44 20 7946 0000" in mail.text and mail.reply_to == "billing@uk.example.com"

    c = uk.as_("admin")
    out = ok(c.patch(f"{T}/legal-entities/{uid}", json={"contact_email": None, "contact_phone": ""}))
    assert (out["contact_email"], out["contact_phone"]) == (None, None)
    assert "billing@uk.example.com" in download(uk, "invoices", inv_id)      # an issued invoice keeps its details (item 358)
    pdf = download(uk, "invoices", sent(uk, buyer, [("SaaS", "100.00", "1")]))
    seller_is_uk1(pdf)                                                      # none, not the organization's
    assert "uk.example.com" not in pdf and "7946" not in pdf


@pytest.mark.parametrize("body", [{"contact_email": "not an email"}, {"contact_email": "a@example.com, b@example.com"},
                                  {"contact_phone": "call us"}, {"contact_phone": "<b>1</b>"}])
def test_12b_a_contact_detail_that_is_not_one_is_refused(uk, body):
    assert uk.as_("admin").patch(f"{T}/legal-entities/{uk.uk1.id}", json=body).status_code == 422


def test_13_the_emails_and_the_public_page_use_the_companys_tax_name(uk):
    from app.modules.billing.services.invoice_service import InvoiceService

    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    text = uk.mails[-1].text
    assert "VAT SUMMARY VAT rate Taxable net VAT charged" in flat(text) and re.search(r"VAT at 20%: £20\.00", flat(text)), text
    assert not re.search(r"\bTax\b|\bTAX\b|\bGST\b", text), text
    link = ok(uk.as_("maker").get(f"{INV}/{inv_id}/public-link"))
    token = re.search(r"/invoice/([^/?\s\"']+)", str(link)).group(1)
    assert InvoiceService(uk.db).get_public_invoice(token)["display"]["tax_label"] == "VAT"


def test_13b_the_tax_name_follows_the_companys_country_and_manual_organizations_keep_theirs():
    from app.services.email_service import _render_invoice_totals_html, _render_quote_items_html, _render_quote_totals_html

    for word in ("VAT", "GST"):
        assert f">{word}:<" in _render_invoice_totals_html("1", "2", "", "3", "GBP", tax_label=word)
        assert f">{word}:<" in _render_quote_totals_html("1", "", "2", "3", "GBP", tax_label=word)
        assert f">{word}<" in _render_quote_items_html([], "GBP", word)
    assert ">Tax:<" in _render_invoice_totals_html("1", "2", "", "3", "INR") and ">TAX<" in _render_quote_items_html([], "INR")


def test_14_the_contact_columns_are_optional_and_the_migration_is_the_only_head(uk):
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    from sqlalchemy import inspect

    cols = {c["name"]: c for c in inspect(uk.db.get_bind()).get_columns("seller_legal_entities")}
    assert cols["contact_email"]["nullable"] and cols["contact_phone"]["nullable"]
    assert len(ScriptDirectory.from_config(Config("alembic.ini")).get_heads()) == 1


# ── 15. what the customer reads on a credit note (29 Dec 2026, items 132, 135, 136 and 137) ──────────────────────

def _credited(w, note=None):
    inv_id = sent(w, customer(w), [("SaaS", "100.00", "1")])
    item = ok(w.as_("maker").get(f"{INV}/{inv_id}/items"))[0]
    out = ok(w.as_("maker").post(f"{T}/invoices/{inv_id}/credit-notes", json={
        "lines": [{"invoice_item_id": item["id"], "fraction": "1"}], "reason": "Sales error, see ticket 4411",
        **({"customer_note": note} if note is not None else {})}), 201)
    cn = out["credit_note_id"]
    ok(w.as_("finance").post(f"{CN}/{cn}/approve", params=WHY))
    issued = ok(w.as_("maker").post(f"{CN}/{cn}/issue", params={"apply": True}))
    assert issued["email_delivered"] and "@" in issued["email_sent_to"]                 # the screen says where the email went
    w.db.expire_all()
    return inv_id, cn


@pytest.mark.parametrize("note", [None, "", "Thank you for telling us <today> & sorry"])
def test_15_the_internal_reason_never_reaches_the_customer_and_the_note_does(uk, note):
    _, cn = _credited(uk, note)
    mail = uk.mails[-1]
    for content in (flat(download(uk, "credit-notes", cn)), flat(mail.pdf), mail.html):
        assert "4411" not in content and "Sales error" not in content and "Checked the certificate" not in content, content
    if note:
        assert note in flat(download(uk, "credit-notes", cn)) and "Thank you for telling us &lt;today&gt; &amp; sorry" in mail.html
    else:
        assert "Notes" not in download(uk, "credit-notes", cn) and "Note from" not in mail.text and "Reason" not in mail.text
    detail = ok(uk.as_("maker").get(f"{CN}/{cn}"))                         # the reason stays on the page and in the inbox
    assert detail["tax_name"] == "VAT" and detail["reason"] == "Sales error, see ticket 4411" and detail["customer_note"] == (note or None)


def test_15b_the_footer_names_the_company_once_with_its_address_and_vat_number(uk):
    inv_id, cn = _credited(uk)
    lines = [ln.strip() for ln in download(uk, "credit-notes", cn).splitlines() if ln.strip()]
    assert "Zoiko Test UK Ltd via Zoiko Billing" not in lines
    i = next(n for n, ln in enumerate(lines) if ln.startswith("10 Example Street, London"))
    assert lines[i - 1] == "Zoiko Test UK Ltd" and lines[i - 2] != "Zoiko Test UK Ltd", lines[i - 3:i + 2]
    assert re.fullmatch(r"VAT .*GB123456789", lines[i + 1]), lines[i + 1]
    # the invoice (item 397): address and VAT number once, under Supplier; the footer has the name only
    text = flat(download(uk, "invoices", inv_id))
    assert text.count("SUPPLIER Zoiko Test UK Ltd 10 Example Street") == 1 and text.count("VAT No: GB123456789") == 1, text
    assert re.search(r"Zoiko Test UK Ltd \S Powered by Zoiko Billing", text), text


def test_15c_one_date_format_and_the_seller_leads_the_email(uk):
    inv_id, cn = _credited(uk)
    day = f"{TODAY.day} {TODAY:%B} {TODAY.year}"
    invoice_mail, credit_mail = uk.mails[-2], uk.mails[-1]
    for mail in (invoice_mail, credit_mail):
        assert day in mail.text and day in flat(mail.pdf), mail.text
        for other in (TODAY.isoformat(), f"{TODAY:%B} {TODAY.day:02d}, {TODAY.year}", f"{TODAY.day:02d} {TODAY:%b} {TODAY.year}"):
            assert other not in mail.text and other not in flat(mail.pdf), other
        assert "zoiko-billing-logo" not in mail.html and "ZOIKO BILLING" not in mail.html
        assert mail.text.count("Zoiko Billing") == 1 and "Sent via Zoiko Billing" in mail.text, mail.text
        assert mail.text.index("Zoiko Test UK Ltd") < mail.text.index("Sent via Zoiko Billing")


def test_15d_the_pages_get_who_did_each_step_and_what_is_left_to_credit(uk):
    inv_id, cn = _credited(uk)
    row = ok(uk.as_("maker").get(CN, params={"status": "fully_applied"}))["items"][0]
    inv = invoice(uk, inv_id)
    assert (row["created_by_name"], row["approved_by_name"], row["issued_by_name"]) == ("T maker", "T finance", "T maker")
    assert row["issued_at"] and row["applied_at"] and row["approval_reason"] == WHY["reason"] and row["seller_country"] == "GB"
    assert [a["invoice_number"] for a in row["applied_to"]] == [inv["invoice_number"]] and D(row["applied_to"][0]["amount"]) == D("120")
    assert D(inv["creditable_amount"]) == 0 and inv["seller_country"] == "GB"
    assert [n["id"] for n in inv["credit_notes"]] == [cn] and inv["credit_notes"][0]["credit_note_number"] == row["credit_note_number"]
    listed = next(i for i in ok(uk.as_("maker").get(INV))["items"] if i["id"] == inv_id)
    assert listed["credit_notes"] == inv["credit_notes"] and listed["fully_credited"]
    titles = [e["title"] for e in ok(uk.as_("maker").get(f"{CN}/{cn}/timeline"))["entries"]]
    assert f"Applied GBP 120.00 to {inv['invoice_number']}" in titles and not any("#" in t or "Status changed" in t for t in titles)


def test_15e_the_sidebar_badge_counts_what_this_person_can_decide(uk):
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    item = ok(uk.as_("maker").get(f"{INV}/{inv_id}/items"))[0]
    ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/credit-notes", json={
        "lines": [{"invoice_item_id": item["id"], "fraction": "1"}], "reason": "Sales error"}), 201)
    for who, waiting in (("finance", True), ("admin", False)):                            # an Org Admin sees them, a Finance Approver decides
        c = uk.as_(who)
        counts, inbox = ok(c.get("/api/v1/approvals/counts")), ok(c.get("/api/v1/approvals"))["items"]
        assert counts["waiting_for_me"] == sum(1 for i in inbox if i["can_decide"]) and bool(counts["waiting_for_me"]) is waiting
        assert counts["total"] == len(inbox) >= 1


def test_16_a_date_is_written_the_way_the_sellers_country_writes_it():
    from datetime import date as day

    from app.modules.billing.utils.document_dates import format_date

    d = day(2026, 12, 9)
    assert format_date(d, "GB") == format_date("2026-12-09", "IN") == format_date("2026-12-09T10:00:00", "AU") == "9 December 2026"
    assert format_date(d, "US") == format_date(d) == "December 09, 2026"
    assert format_date(d, "GB", pattern="%d-%m-%Y") == "09-12-2026" and format_date(None) == "" and format_date("N/A", "GB") == "N/A"
