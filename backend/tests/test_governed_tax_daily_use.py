"""Governed tax in daily use (28 Dec 2026, items 68-82): what the organization's screens, inbox and emails say and refuse."""
import ast
import pathlib
import re
from datetime import date

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingAuditLog, BillingCustomer, Product
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.billing.services.issuing_company import issuer_branding, issuing_config
from app.modules.billing.services.product_service import ProductService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax import country_setup, finance_approvals_inbox as inbox, tenant_migration as tm
from app.modules.tax import approval_thresholds, tenant_period_close  # noqa: F401 - registers their tables with create_all
from app.modules.tax.classification_service import ClassificationService
from app.modules.tax.decision_reason import require_decision_reason
from app.modules.tax.enums import EntityTaxRegime
from app.modules.tax.legal_entity_service import LegalEntityService
from app.modules.tax.policy_service import active_code_set
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_customer
from tests.test_tax_phase3b_packs import UkVatDomesticServices, build_world, draft, govern, publish_pack

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")
APP = pathlib.Path(__file__).resolve().parent.parent / "app"
PATH = re.compile(r"/api/|\b(GET|POST|PUT|PATCH) /")
WHY = "Checked and agreed"


@pytest.fixture()
def w(db_session):
    w = build_world(db_session, org_code="DAILY")
    w["uk"].legal_name, w["uk"].display_name = "Brightwater UK Ltd", "Brightwater UK Ltd"
    w["uk"].address_line1, w["uk"].city, w["uk"].postal_code = "1 Test Street", "London", "EC1A 1AA"
    w["uk"].primary_tax_id_type, w["uk"].primary_tax_id = "VAT", "GB123456789"
    db_session.commit()
    return w


def _propose_code(w, name="Test plan", code="SVC"):
    p = Product(organization_id=w["org"].id, name=name, code=name.upper().replace(" ", "-"), default_price=100)
    w["db"].add(p)
    w["db"].flush()
    tc = next(c for c in active_code_set(w["db"]).codes if c.code == code)
    row = ClassificationService(w["db"]).propose(w["org"].id, w["maker"].id, product_id=p.id, tax_code_id=tc.id, reason="It is a service")
    return p, row


# ── 68, 69, 70: the switch for one company, refused in plain words ───────────────────────────────────────────────

def test_the_switch_is_refused_for_a_company_that_does_not_qualify_in_plain_words(w):
    other = LegalEntityService(w["db"]).create_entity(w["org"].id, w["admin"].id, entity_code="UK9", legal_name="Northgate UK Ltd",
                                                      country_code="GB")
    svc = TenantTaxService(w["db"])
    assert svc.regime_eligibility(w["org"].id, other.id)["would_qualify"] is False
    with pytest.raises(BadRequestException) as e:
        svc.request_regime(w["org"].id, w["admin"].id, other.id, EntityTaxRegime.GOVERNED)
    text = e.value.message
    assert text.startswith("Northgate UK Ltd can't switch to governed tax yet.")
    assert text.endswith("Request an activation for this company in Set up a country.")
    assert not PATH.search(text) and not re.search(r"\b\d+\b", text) and "legal-entities" not in text


def test_no_message_a_user_can_see_holds_an_api_path():
    """Every text given to an exception in the tax and billing services (staff-only modules use the same rule)."""
    bad = []
    for f in [*(APP / "modules/tax").glob("*.py"), *(APP / "modules/billing/services").glob("*.py")]:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                for s in ast.walk(node.exc):
                    if isinstance(s, ast.Constant) and isinstance(s.value, str) and PATH.search(s.value):
                        bad.append(f"{f.name}:{s.lineno} {s.value[:80]}")
    assert bad == []


# ── 74, 75: product tax codes in the Finance Approver's inbox, with a reason ─────────────────────────────────────

def test_a_product_tax_code_request_reaches_the_inbox_and_the_count(w):
    db, org = w["db"], w["org"].id
    before = inbox.counts(inbox.collect(db, org))
    p, row = _propose_code(w)
    items = inbox.collect(db, org)
    item = next(i for i in items if i["type"] == "product_classification")
    assert item["id"] == row.id and p.name in item["title"] and "SVC" in str(item) and item["reason_min"] == 10
    assert item["link"].startswith("/billing/tax/governance/")
    after = inbox.counts(items)
    assert after["tax"] == before["tax"] + 1 and after["total"] == before["total"] + 1
    with pytest.raises(BadRequestException, match="at least 10 characters"):
        inbox.decide(db, org, w["checker"], "product_classification", row.id, approve=True, reason="ok")
    inbox.decide(db, org, w["checker"], "product_classification", row.id, approve=True, reason=WHY)
    db.refresh(row)
    assert row.status.name == "APPROVED" and row.decision_reason == WHY
    assert not [i for i in inbox.collect(db, org) if i["type"] == "product_classification"]
    done = next(h for h in inbox.history(db, org) if h["type"] == "product_classification" and h["id"] == row.id)
    assert done["decision_reason"] == WHY
    assert WHY in str([a.new_values for a in db.query(BillingAuditLog).filter(BillingAuditLog.organization_id == org)])


def test_another_organization_never_sees_the_request(w, db_session):
    _, row = _propose_code(w)
    from app.core.exceptions import NotFoundException
    from tests.conftest import make_organization

    other = make_organization(db_session, code="DAILYX")
    assert inbox.collect(db_session, other.id) == []
    with pytest.raises(NotFoundException):
        inbox.decide(db_session, other.id, w["checker"], "product_classification", row.id, approve=True, reason=WHY)


@pytest.mark.parametrize("approve", [True, False])
@pytest.mark.parametrize("reason", [None, "", "short", "          x"])
def test_a_short_reason_is_refused_both_ways(reason, approve):
    with pytest.raises(BadRequestException, match="at least 10 characters"):
        require_decision_reason(reason, approve)


@pytest.mark.parametrize("approve", [True, False])
def test_every_tenant_tax_decision_asks_for_a_reason(w, approve):
    db, org, who = w["db"], w["org"].id, w["checker"].id
    _, row = _propose_code(w, "Reason plan")
    svc = TenantTaxService(db)
    reg = svc.create_registration(org, w["maker"].id, seller_entity_id=w["uk"].id, jurisdiction_id=w["gb"]["jurisdiction"].id,
                                  tax_type_id=w["gb"]["tax_type"].id, registration_number="GB980780684", valid_from=date(2027, 1, 1))
    for call in (lambda: ClassificationService(db).decide(org, who, row.id, approve=approve, reason="ok"),
                 lambda: svc.decide_registration_check(org, who, reg.id, approve=approve, reason="ok")):
        with pytest.raises(BadRequestException) as e:
            call()
        assert "10 characters" in e.value.message or "not waiting" in e.value.message


# ── 73: where the organization left off ──────────────────────────────────────────────────────────────────────────

def test_progress_names_the_company_and_counts_the_steps(w):
    out = country_setup.progress(w["db"], w["org"].id)
    gb = out["countries"]["GB"]
    assert gb["company"] == "Brightwater UK Ltd" and gb["total"] == 7 and 1 <= gb["done"] <= 7
    assert out["resume"]["country"] in out["countries"]


# ── 79, 82: whose products and customers ─────────────────────────────────────────────────────────────────────────

def test_sold_by_and_billed_by_scope_the_review_step_and_history_is_the_fallback(w):
    db, org = w["db"], w["org"].id
    mine, theirs = make_customer(db, org, code="MINE"), make_customer(db, org, code="THEIRS")
    mine.display_name, theirs.display_name = "Mine Ltd", "Theirs Pty"
    mine.billed_by_entity_id, theirs.billed_by_entity_id = w["uk"].id, w["au"].id
    p_mine, _ = _propose_code(w, "Mine plan")
    p_theirs, _ = _propose_code(w, "Theirs plan")
    p_mine.sold_by_entity_id, p_theirs.sold_by_entity_id = w["uk"].id, w["au"].id
    draft(w, [(w["svc"], 100, 1)])                                       # no choice recorded: the invoice says who
    db.commit()
    billed = country_setup.billed_by(db, org, w["uk"])
    assert billed["products"][p_mine.id] == "this" and billed["products"][p_theirs.id] == "other"
    assert billed["products"][w["svc"].id] == "this"
    ready = {i["key"]: i for i in tm.readiness(db, org, w["uk"].id)["items"]}
    assert any("Mine" in x for x in ready["customers_tax_location"]["examples"])
    assert not any("Theirs" in x for x in ready["customers_tax_location"]["examples"])
    assert ready["products_tax_class"]["examples"] == ["Mine plan"]


def _invoice(w, customer, **data):
    svc = InvoiceService(w["db"])
    return svc.create_invoice(w["org"].id, w["maker"].id, customer_id=customer.id, issue_date=date(2026, 6, 1),
                              due_date=date(2026, 7, 1), currency="GBP", invoice_number=None, **data)


def test_a_new_invoice_starts_on_the_billed_by_company_and_the_users_choice_wins(w):
    db, org = w["db"], w["org"].id
    c = CustomerService(db).create_customer(org, w["maker"].id, company_name="Harbour Cafe Ltd", email="a@buyer.example",
                                            billing_country="Australia", billed_by_entity_id=w["au"].id)
    assert db.get(BillingCustomer, c.id).billed_by_entity_id == w["au"].id
    assert _invoice(w, c).seller_entity_id == w["au"].id
    assert _invoice(w, c, seller_entity_id=w["uk"].id).seller_entity_id == w["uk"].id
    plain = make_customer(db, org, code="PLAIN")
    assert _invoice(w, plain).seller_entity_id == w["uk"].id             # the default company, as before
    CustomerService(db).update_customer(c.id, org, w["maker"].id, billed_by_entity_id=None)
    assert db.get(BillingCustomer, c.id).billed_by_entity_id is None     # it can be cleared


def test_sold_by_must_be_an_own_active_company(w, db_session):
    from tests.conftest import make_organization

    foreign = LegalEntityService(db_session).ensure_default_entity(make_organization(db_session, code="DAILYF").id)
    with pytest.raises(BadRequestException, match="own active companies"):
        ProductService(db_session).update_product(w["svc"].id, w["org"].id, w["maker"].id, sold_by_entity_id=foreign.id)


def test_the_migration_is_additive_with_one_head():
    from alembic.script import ScriptDirectory

    root = pathlib.Path(__file__).resolve().parent.parent
    scripts = ScriptDirectory(str(root / "alembic"))
    assert len(scripts.get_heads()) == 1
    src = next((root / "alembic/versions").glob("a6e3c9d2f5b8*.py")).read_text(encoding="utf-8")
    assert "nullable=True" in src and not re.search(r"op\.execute|UPDATE |DELETE |INSERT ", src.split("def downgrade")[0])
    for col in (Product.__table__.c.sold_by_entity_id, BillingCustomer.__table__.c.billed_by_entity_id):
        assert col.nullable and col.default is None and col.server_default is None


# ── 77: the customer reads the company that bills them ───────────────────────────────────────────────────────────

@pytest.fixture()
def mails(monkeypatch):
    out = []

    def fake(email, template, context, **kw):
        from app.services import email_service as es

        ctx = {**es._BRANDING_DEFAULTS, "company_name": "Parent Org India", "login_url": "https://x.test", **context}
        body = es._render_template(es._load_template(template), ctx)
        out.append({"from": ctx["company_name"], "subject": es._render_template(ctx["subject"], ctx), "text": re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", body))})
        return True

    monkeypatch.setattr("app.services.email_service.send_approval_email", fake)
    return out


@pytest.fixture()
def sold(w):
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    cfg = BillingConfigurationService(w["db"])
    cfg.get_configuration(w["org"].id)
    cfg.update_configuration(w["org"].id, w["maker"].id, company_name="Parent Org India", gst_number="29ABCDE1234F1Z5")
    return draft(w, [(w["svc"], 100, 1)])


def test_every_customer_email_names_the_issuing_company(w, sold, mails):
    from app.services import email_service as es

    who = issuer_branding(w["db"], w["org"].id, sold)
    assert who["company_name"] == "Brightwater UK Ltd" and "GB123456789" in who["legal_entity"]
    common = dict(customer_name="Harbour Cafe Ltd", issuer=who)
    es.send_invoice_email(email="b@buyer.example", invoice_number="INV/2026/00001", issue_date="28 Dec 2026", due_date="27 Jan 2027",
                          total_amount="120.00", currency="GBP", **common)
    es.send_quote_email("b@buyer.example", quote_number="QT-1", issue_date="28 Dec 2026", valid_until="27 Jan 2027",
                        total_amount="120.00", currency="GBP", **common)
    es.send_credit_note_email("b@buyer.example", credit_note_number="CN-1", issue_date="28 Dec 2026", total_amount="20.00",
                              currency="GBP", **common)
    es.send_dunning_reminder_email("b@buyer.example", invoice_number="INV/2026/00001", days_overdue="5", overdue_amount="120.00",
                                   currency="GBP", **common)
    es.send_invoice_reminder_email("b@buyer.example", invoice_number="INV/2026/00001", due_date="27 Jan 2027",
                                   days_until_due=3, balance_due="120.00", currency="GBP", **common)
    assert "Brightwater UK Ltd has sent you invoice INV/2026/00001 for £120.00, due 27 Jan 2027." in mails[0]["text"]
    assert len(mails) == 5
    for m in mails:
        assert m["from"] == "Brightwater UK Ltd" and "Brightwater UK Ltd" in m["text"], m["subject"]
        assert "Parent Org India" not in m["text"] + m["subject"] and "billing document event" not in m["text"]


def test_the_default_company_on_manual_tax_keeps_billing_settings(w):
    inv = draft(w, [(w["svc"], 100, 1)])
    assert w["uk"].is_default and issuer_branding(w["db"], w["org"].id, inv) == {}
    config = BillingConfigurationService(w["db"]).get_configuration(w["org"].id)
    assert issuing_config(w["db"], inv, config) is config


def test_a_further_company_never_prints_the_organizations_address_or_tax_number(w, sold):
    sold.seller_entity_id = w["au"].id
    w["db"].flush()
    config = issuing_config(w["db"], sold, BillingConfigurationService(w["db"]).get_configuration(w["org"].id))
    assert config.company_name == "Fixture AU Pty Ltd"
    assert not config.gst_number and not config.vat_number and not config.address_line1
