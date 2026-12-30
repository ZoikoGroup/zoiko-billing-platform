"""Smart round 2, items 247 to 258: billing with less typing. Suggestions change nothing; the Finance Approver still decides."""
import json
from decimal import Decimal
from pathlib import Path

import pytest

from app.modules.billing.models import BillingAuditLog, BillingCustomer, CreditNoteStatus, Product
from app.modules.billing.services.customer_import_service import CustomerImportService
from app.modules.billing.services.product_import_service import ProductImportService
from app.modules.tax import finance_approvals_inbox as inbox, import_columns, invoice_help, my_actions, product_tax_codes
from app.modules.tax.enums import AddressRole, TenantApprovalStatus as S
from app.modules.tax.governed_credit_service import GovernedCreditService
from app.modules.tax.models import CustomerTaxAddress, ProductTaxClassification as PTC
from tests.privacy.test_less_manual_work_203_235 import WHY
from tests.test_au_b5_digital_pack import issued, v3, w  # noqa: F401  (Australia v3, with an issued governed invoice)
from tests.test_tax_phase3b_packs import build_world, customer as make_buyer

TAX, APPROVE = "/api/v1/tax", "/api/v1/approvals/product_tax_codes"


@pytest.fixture()
def shop(db_session):
    """A company with four products and a published code set in which one digital and two services codes exist."""
    s = build_world(db_session, org_code="SHOP")
    s["uk"].country_code = "GB"
    for key, name, kind in (("saas", "SaaS plan", "service"), ("cloud", "Cloud hosting", "service"), ("voip", "VoIP phone line", "service"),
                            ("chair", "Office chair", "good")):
        s[key] = Product(organization_id=s["org"].id, name=name, code=key.upper(), default_price=Decimal("10"), product_type=kind)
        db_session.add(s[key])
    db_session.commit()
    return s


def _suggest(client, *products):
    r = client.post(f"{TAX}/products/suggest-tax-codes", json={"product_ids": [p.id for p in products]})
    assert r.status_code == 200, r.text
    return {i["product_id"]: i for i in r.json()["items"]}


def _codes(db):
    return {k: v["tax_code_id"] for k, v in import_columns.published(db).items()}


# ── 247 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_247_suggestions_by_name_type_and_country_and_never_for_telecom(shop, client_for):
    client = client_for(shop["maker"])
    got = _suggest(client, *(shop[k] for k in ("saas", "cloud", "voip", "chair", "svc")))
    assert got[shop["saas"].id]["suggested_code"]["code"] == "DIG" and '"SaaS"' in got[shop["saas"].id]["note"]
    voip = got[shop["voip"].id]
    assert voip["state"] == "own_treatment" and voip["suggested_code"] is None and voip["note"].startswith("Needs its own tax treatment")
    assert got[shop["chair"].id]["suggested_code"] is None and got[shop["svc"].id]["state"] == "approved"
    shop["saas"].sold_by_entity_id = shop["au"].id
    shop["au"].country_code = "US"
    shop["db"].commit()
    row = _suggest(client, shop["saas"])[shop["saas"].id]
    assert row["suggested_code"] is None and "United States" in row["note"]
    assert shop["db"].query(PTC).filter(PTC.status == S.PROPOSED).count() == 0                 # nothing is stored


@pytest.mark.parametrize("name", ["Mobile plan", "Business broadband", "SIM card", "Data bundle", "Router equipment", "eSIM", "Telecoms support"])
def test_247_telecom_words(name):
    from types import SimpleNamespace as N

    assert product_tax_codes.telecom_word(N(name=name, description=None))


def _send(client, shop, *keys):
    codes = _codes(shop["db"])
    r = client.post(f"{TAX}/products/tax-codes", json={"items": [{"product_id": shop[k].id, "tax_code_id": codes["DIG"]} for k in keys]})
    assert r.status_code == 200, r.text
    return r.json()


def test_247_one_request_one_decision_every_product_recorded(shop, client_for):
    db, org = shop["db"], shop["org"].id
    sent = _send(client_for(shop["maker"]), shop, "saas", "cloud")
    assert sent["sent"] == 2
    rows = [i for i in inbox.collect(db, org) if i["tab"] == "tax" and "product" in i["type"]]
    assert [(r["type"], r["title"]) for r in rows] == [("product_tax_codes", "Tax codes for 2 products")]
    assert {d["field"] for d in rows[0]["diff"]} == {"SaaS plan", "Cloud hosting", "Reason given"}
    url = f"{APPROVE}/{sent['batch_id']}/approve"
    assert client_for(shop["maker"]).post(url, json={"reason": WHY}).status_code == 403
    assert client_for(shop["checker"]).post(url, json={"reason": "x"}).status_code == 400            # the reason rule is unchanged
    r = client_for(shop["checker"]).post(url, json={"reason": WHY, "version": rows[0]["version"]})
    assert r.status_code == 200, r.text
    done = db.query(PTC).filter(PTC.product_id.in_([shop["saas"].id, shop["cloud"].id])).all()
    assert [(c.status, c.proposed_by, c.approved_by, c.decision_reason) for c in done] == [(S.APPROVED, shop["maker"].id, shop["checker"].id, WHY)] * 2
    logged = db.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "ProductTaxClassification", BillingAuditLog.actor_id == shop["checker"].id,
                                              BillingAuditLog.entity_id.in_([c.id for c in done])).count()
    assert logged == 2
    assert client_for(shop["checker"]).post(url, json={"reason": WHY}).status_code == 409


def test_247_a_finance_approver_never_decides_their_own_batch(shop, client_for):
    db = shop["db"]
    sent = product_tax_codes.propose(db, shop["org"].id, shop["checker"].id, [{"product_id": shop[k].id, "tax_code_id": _codes(db)["DIG"]} for k in ("saas", "cloud")])
    r = client_for(shop["checker"]).post(f"{APPROVE}/{sent['batch_id']}/approve", json={"reason": WHY})
    assert r.status_code == 403 and db.query(PTC).filter(PTC.status == S.PROPOSED).count() == 2


def test_247_another_organization_cannot_see_or_decide_the_batch(shop, client_for, db_session):
    sent = _send(client_for(shop["maker"]), shop, "saas", "cloud")
    other = build_world_other(db_session)
    r = client_for(other["checker"]).post(f"{APPROVE}/{sent['batch_id']}/approve", json={"reason": WHY})
    assert r.status_code == 404
    assert _suggest(client_for(other["maker"]), shop["saas"]) == {}


def build_world_other(db):
    from app.modules.auth.models import UserRole
    from tests.conftest import make_organization
    from tests.test_tax_phase3b_packs import _user

    org = make_organization(db, code="OTHER247", name="Other")
    out = {"org": org, "maker": _user(db, "m@other247.example", UserRole.BILLING_ADMIN, org.id),
           "checker": _user(db, "c@other247.example", UserRole.FINANCE_APPROVER, org.id)}
    db.commit()
    return out


def test_247_one_product_rejected_alone_leaves_the_rest_in_the_batch(shop, client_for):
    db, org = shop["db"], shop["org"].id
    _send(client_for(shop["maker"]), shop, "saas", "cloud")
    from app.modules.tax.classification_service import ClassificationService

    one = db.query(PTC).filter(PTC.product_id == shop["saas"].id).one()
    ClassificationService(db).decide(org, shop["checker"].id, one.id, approve=False, reason=WHY)
    row = next(i for i in inbox.collect(db, org) if i["type"] == "product_tax_codes")
    assert row["title"] == "Tax codes for 1 product" and row["summary"] == "Cloud hosting"


# ── 248 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_248_the_postcode_file_is_the_one_the_screens_use():
    from app.modules.tax.geo_reference import postcode_reference

    root = Path(import_columns.__file__).parents[4]
    assert json.loads((root / "frontend/src/utils/postcodeReference.json").read_text(encoding="utf-8")) == postcode_reference()


def _preview(svc, text, org):
    return svc.preview_import(text.encode(), "list.csv", {}, org)


def test_248_products_show_an_unknown_code_first_and_imported_codes_wait(shop):
    db, org = shop["db"], shop["org"].id
    svc = ProductImportService(db)
    out = _preview(svc, "Name,Code,Type,Unit Price,Tax Code\nWeb app,WEB1,service,10,dig\nOther app,WEB2,service,10,DIG\nBad,WEB3,service,10,NOPE\n", org)
    assert [r["status"] for r in out["rows"]] == ["valid", "valid", "invalid"]
    assert "Unknown tax code 'NOPE'" in out["rows"][2]["errors"][0] and "DIG" in out["rows"][2]["errors"][0]
    assert db.query(Product).filter(Product.code == "WEB1").count() == 0
    done = svc.confirm_import(out["session_id"], org, shop["maker"].id)
    assert (done["imported"], done["failed"], done["tax_codes_sent"]) == (2, 1, 2)
    assert {c.status for c in db.query(PTC).join(Product, Product.id == PTC.product_id).filter(Product.code.in_(["WEB1", "WEB2"]))} == {S.PROPOSED}
    batch = next(i for i in inbox.collect(db, org) if i["type"] == "product_tax_codes")
    assert batch["created_by_id"] == shop["maker"].id and batch["diff"][-1]["new"] == "Imported with the product list"


@pytest.mark.parametrize("row,expected", [
    ("AU,2000,NSW", None), ("Australia,2000,New South Wales", None), ("AU,2000,VIC", "Postcode 2000 is in New South Wales, not Victoria"),
    ("AU,20,NSW", "'20' is not a postcode of Australia"), ("AU,2000,Narnia", "'Narnia' is not a state"), (",2000,NSW", "has no country"),
    ("GB,EC1A 1AA,Wales", "is in England, not Wales"), ("GB,EC1A 1AA,", None)])
def test_248_customer_addresses_are_checked_in_the_preview(shop, row, expected):
    out = _preview(CustomerImportService(shop["db"]), f"Company Name,Billing Address,City,Billing Country,Postcode,State\nBuyer Ltd,1 High St,Town,{row}\n",
                   shop["org"].id)["rows"][0]
    if expected is None:
        assert out["status"] == "valid", out
    else:
        assert out["status"] == "invalid" and any(expected in e for e in out["errors"]), out


def test_248_a_confirmed_row_keeps_the_split_address_and_the_tax_address(shop, monkeypatch):
    monkeypatch.setattr("app.modules.commercial.entitlement_enforcement.customer_capacity", lambda *a: (None, None))      # no plan in this fixture
    db, org = shop["db"], shop["org"].id
    svc = CustomerImportService(db)
    out = _preview(svc, "Company Name,Billing Address,City,State,Postcode,Billing Country\nSydney Buyer,12 George St,Sydney,NSW,2000,Australia\n", org)
    assert db.query(BillingCustomer).filter_by(company_name="Sydney Buyer").count() == 0
    done = svc.confirm_import(out["session_id"], org, shop["maker"].id)
    assert done["imported"] == 1, done
    c = db.query(BillingCustomer).filter_by(company_name="Sydney Buyer").one()
    assert c.billing_address == "12 George St, Sydney, NSW 2000"
    assert c.custom_fields["billing_address_parts"] == {"line1": "12 George St", "city": "Sydney", "subdivision_code": "NSW", "postal_code": "2000",
                                                        "text": "12 George St, Sydney, NSW 2000"}
    a = db.query(CustomerTaxAddress).filter_by(customer_id=c.id, role=AddressRole.BILLING, superseded_at=None).one()
    assert (a.country_code, a.subdivision_code, a.postal_code, a.city, a.line1) == ("AU", "NSW", "2000", "Sydney", "12 George St")


def test_248_a_file_without_the_new_columns_works_as_before(shop):
    out = _preview(CustomerImportService(shop["db"]), "Company Name,Billing Address\nPlain Ltd,\"1 High St, Town\"\n", shop["org"].id)
    assert out["rows"][0]["status"] == "valid" and "address_city" not in out["rows"][0]["mapped_data"]


# ── 249, 256: before the invoice is saved ────────────────────────────────────────────────────────────────────────

def test_249_help_before_the_lines(v3, client_for):  # noqa: F811
    client, org = client_for(v3["maker"]), v3["org"].id
    get = lambda c, e: client.get(f"{TAX}/invoices/help", params={"customer_id": c.id, "seller_entity_id": e.id}).json()  # noqa: E731
    ok = get(v3["sydney"], v3["au"])
    assert ok["governed"] and ok["warning"] is None and ok["invoice_series"] and ok["example"]
    far = make_buyer(v3, "NZ", "NZB")
    v3["db"].commit()
    warned = get(far, v3["au"])
    assert "to customers in New Zealand in this pilot. The invoice will be held when you save." in warned["warning"] and warned["customer_country"] == "NZ"
    v3["db"].query(CustomerTaxAddress).filter_by(customer_id=far.id).delete()
    v3["db"].commit()
    assert "no country" in get(far, v3["au"])["warning"]
    assert org and get(far, v3["uk"]) == {**get(far, v3["uk"]), "governed": False, "warning": None}


def test_249_256_the_estimate_says_why_and_which_heading(v3, client_for):  # noqa: F811
    product = v3["db"].query(PTC).filter(PTC.status == S.APPROVED).order_by(PTC.id.desc()).first()
    body = {"customer_id": v3["sydney"].id, "seller_entity_id": v3["au"].id, "currency": "AUD", "tax_date": "2026-12-28",
            "items": [{"product_id": v3["dig"].id, "quantity": "1", "unit_price": "100"}]}
    out = client_for(v3["maker"]).post(f"{TAX}/invoices/estimate", json=body).json()
    assert out["action"] == "estimated", out
    line = out["lines"][0]
    assert line["why"].startswith("GST 10%: Australian ") and line["why"].endswith(f", {line['tax_code']}") and product is not None
    assert out["document_title"] == "Tax Invoice"


# ── 251, 255, 257, 258: after the move ───────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def moved(v3, issued):  # noqa: F811
    from datetime import date, datetime, timezone

    from app.modules.tax.tenant_migration import TenantRegimeMigration

    v3["db"].add(TenantRegimeMigration(organization_id=v3["org"].id, seller_entity_id=v3["au"].id, status="APPLIED", effective_date=date(2026, 12, 1),
                                       requested_by=v3["admin"].id, requested_at=datetime.now(timezone.utc), reason="fixture"))
    v3["db"].commit()
    return v3


def test_251_the_guide_follows_the_records(moved, issued, client_for):  # noqa: F811
    db, org = moved["db"], moved["org"].id
    state = lambda: {s["key"]: s["done"] for s in invoice_help.first_invoice(db, org)[0]["steps"]}  # noqa: E731
    assert state() == {"invoice": True, "finalize": True, "pdf": False, "credit_note": False}
    row = next(r for r in my_actions.tenant(db, org, moved["admin"])["items"] if r["key"].startswith("first-invoice:"))
    assert row["title"] == "Check the PDF of the first invoice" and row["link"] == f"/billing/invoices/{issued.id}" and "step 3 of 4" in row["preview"]
    assert not [r for r in my_actions.tenant(db, org, moved["checker"])["items"] if r["key"].startswith("first-invoice:")]
    client = client_for(moved["admin"])
    assert client.post(f"{TAX}/first-invoice/{issued.id}/pdf-checked").status_code == 200
    client.post(f"{TAX}/first-invoice/{issued.id}/pdf-checked")
    assert state()["pdf"] and db.query(BillingAuditLog).filter_by(entity_type=invoice_help.PDF_CHECK).count() == 1
    note = GovernedCreditService(db).create(org, moved["maker"].id, issued.id, lines=[{"invoice_item_id": issued.items[0].id, "fraction": "0.5"}],
                                            reason="Service not delivered")
    assert not state()["credit_note"]
    row = next(r for r in my_actions.tenant(db, org, moved["admin"])["items"] if r["key"].startswith("first-invoice:"))
    assert row["title"] == "Issue the first adjustment note"
    note.status = CreditNoteStatus.ISSUED
    db.commit()
    assert all(state().values()) and invoice_help.first_invoice(db, org)[0]["done"]
    assert not [r for r in my_actions.tenant(db, org, moved["admin"])["items"] if r["key"].startswith("first-invoice:")]


def test_255_customers_still_billed_by_the_default_company_are_counted(v3, client_for):  # noqa: F811
    out = client_for(v3["admin"]).get(f"{TAX}/issuing-company").json()
    assert out["default"]["id"] == v3["uk"].id
    au = next(c for c in out["countries"] if c["country_code"] == "AU")
    assert au["still_default"] > 0 and out["warnings"] and "in Australia" in out["warnings"][0]
    for c in v3["db"].query(BillingCustomer).filter_by(organization_id=v3["org"].id):
        c.billed_by_entity_id = v3["au"].id
    v3["db"].commit()
    assert client_for(v3["admin"]).get(f"{TAX}/issuing-company").json()["warnings"] == []


def test_257_the_summary_has_the_pack_the_code_and_the_rate(v3, issued, client_for):  # noqa: F811
    out = client_for(v3["maker"]).get(f"{TAX}/invoices/{issued.id}/tax-summary").json()
    assert out["rule_pack"]["code"] == "AU-GST-DOMESTIC-SERVICES" and str(out["rule_pack"]["version"]) == "3"
    line = out["lines"][0]
    assert line["tax_code"] and Decimal(str(line["components"][0]["rate_percent"])) == 10


def test_258_the_australian_email_says_adjustment_note(v3, issued, monkeypatch):  # noqa: F811
    from app.modules.billing.services.credit_note_service import CreditNoteService
    from app.services import email_service as es

    sent = []
    monkeypatch.setattr(es, "send_approval_email", lambda to, template, ctx, **k: sent.append(ctx) or True)
    note = GovernedCreditService(v3["db"]).create(v3["org"].id, v3["maker"].id, issued.id, reason="Service not delivered",
                                                  lines=[{"invoice_item_id": issued.items[0].id, "fraction": "0.5"}])
    CreditNoteService(v3["db"])._send_email_best_effort(note, v3["org"].id, v3["maker"].id, trigger="issued")
    assert sent[0]["subject"].startswith("Adjustment note ") and sent[0]["document_heading"] == sent[0]["document_title"] == "Adjustment Note"
    es.send_credit_note_email("b@example.com", "Buyer", "CN-9", "1 Dec 2026", "5.00")
    assert sent[1]["subject"].startswith("Credit note CN-9") and sent[1]["document_heading"] == "Credit Note Issued"
    html = es._render_template((Path(es.__file__).parents[1] / "email_templates/credit_note_issued.html").read_text(encoding="utf-8"),
                               {**sent[0], "company_name": "AU Co"})
    assert "Adjustment Note" in html and "Credit Note" not in html and "credit note" not in html


# ── 262: the customer template ───────────────────────────────────────────────────────────────────────────────────

def test_262_the_template_has_the_columns_and_its_examples_pass_the_checks(shop):
    svc = CustomerImportService(shop["db"])
    template, _ = svc.generate_template("csv")
    header = template.decode().splitlines()[0]
    for column in ("Billing Street", "Town", "State", "Postcode", "Billing Country", "Billed by (company short code)"):
        assert column in header
    out = svc.preview_import(template, "template.csv", {}, shop["org"].id)
    assert [(r["status"], r["mapped_data"]["billing_country"], r["mapped_data"]["currency"]) for r in out["rows"]] == [
        ("valid", "AU", "AUD"), ("valid", "GB", "GBP"), ("valid", "IN", "INR")], out["rows"]
    assert [r["mapped_data"]["address_state"] for r in out["rows"]] == ["NSW", "ENG", "TS"]


def test_262_billed_by_is_an_own_active_company(shop, db_session, monkeypatch):
    monkeypatch.setattr("app.modules.commercial.entitlement_enforcement.customer_capacity", lambda *a: (None, None))
    svc, org = CustomerImportService(shop["db"]), shop["org"].id
    out = _preview(svc, "Company Name,Billed by (company short code)\nOne,au1\nTwo,XX9\nThree,\n", org)
    assert [r["status"] for r in out["rows"]] == ["valid", "invalid", "valid"]
    assert "short code 'XX9'" in out["rows"][1]["errors"][0] and "AU1" in out["rows"][1]["errors"][0]
    svc.confirm_import(out["session_id"], org, shop["maker"].id)
    got = {c.company_name: c.billed_by_entity_id for c in shop["db"].query(BillingCustomer).filter(BillingCustomer.company_name.in_(["One", "Three"]))}
    assert got == {"One": shop["au"].id, "Three": None}
    shop["au"].is_active = False
    db_session.commit()
    assert _preview(svc, "Company Name,Billed by\nFour,AU1\n", org)["rows"][0]["status"] == "invalid"


def test_262_unknown_countries_and_duplicates_show_before_saving(shop):
    svc, org = CustomerImportService(shop["db"]), shop["org"].id
    out = _preview(svc, "Company Name,Email,Billing Country\nA Ltd,a@example.com,Atlantis\nTest Customer,b@example.com,AU\nC Ltd,c@example.com,AU\n"
                        "C Ltd,d@example.com,AU\nE Ltd,c@example.com,AU\n", org)["rows"]
    assert out[0]["status"] == "invalid" and "not recognized" in out[0]["errors"][0]
    assert out[1]["status"] == "warning" and "already have a customer named" in out[1]["warnings"][0]
    assert out[2]["status"] == "valid" and out[3]["status"] == "duplicate" and "row 3" in out[3]["warnings"][0]
    assert out[4]["status"] == "duplicate" and "appears earlier" in out[4]["warnings"][0]


# ── 263: Australia's external territories ────────────────────────────────────────────────────────────────────────

def test_263_the_territories_are_the_ones_the_published_rules_hold():
    from app.modules.tax.geo_reference import external_territories
    from app.modules.tax.rule_packs.au_gst_v3 import EXTERNAL_TERRITORY_POSTCODES, AuGstDomesticServicesV3 as Pack

    known = external_territories()
    assert {p for _, p in known.values()} == EXTERNAL_TERRITORY_POSTCODES and set(known) == {"NF", "CX", "CC"}
    for name, postcode in known.values():
        assert Pack.is_external_territory({"city": name}) and Pack.is_external_territory({"postal_code": postcode})


@pytest.mark.parametrize("row,state,postcode", [
    ("Norfolk Island,,2899,NF", "NF", "2899"), (",,,NF", "NF", "2899"), (",,,Christmas Island", "CX", "6798"), (",,,CC", "CC", "6799"),
    ("Burnt Pine,NSW,2899,AU", "NF", "2899"), ("Settlement,WA,6798,AU", "CX", "6798"), ("West Island,Cocos (Keeling) Islands,,AU", "CC", "6799")])
def test_263_an_import_keeps_country_au_with_the_territory_and_a_note(shop, row, state, postcode):
    out = _preview(CustomerImportService(shop["db"]), f"Company Name,Billing Street,Town,State,Postcode,Billing Country\nIsland Shop,1 Main Rd,{row}\n", shop["org"].id)["rows"][0]
    m = out["mapped_data"]
    assert out["status"] == "warning", out
    assert (m["billing_country"], m["address_state"], m["address_postcode"], m["currency"]) == ("AU", state, postcode, "AUD")
    assert "outside the area GST applies to" in out["warnings"][0] and "held" in out["warnings"][0]


@pytest.mark.parametrize("row", ["Sydney,NSW,2000,NF", "Island,,2000,NF", "Island,NF,2000,AU"])
def test_263_a_territory_with_another_postcode_or_state_is_refused(shop, row):
    out = _preview(CustomerImportService(shop["db"]), f"Company Name,Billing Street,Town,State,Postcode,Billing Country\nIsland Shop,1 Main Rd,{row}\n", shop["org"].id)["rows"][0]
    assert out["status"] == "invalid", out


def _estimate(client, v3, customer):  # noqa: F811
    return client.post(f"{TAX}/invoices/estimate", json={
        "customer_id": customer.id, "seller_entity_id": v3["au"].id, "currency": "AUD", "tax_date": "2026-12-28",
        "items": [{"product_id": v3["dig"].id, "quantity": "1", "unit_price": "100"}]}).json()


@pytest.mark.parametrize("column", ["Billing Country", "Shipping Country"])
def test_263_an_invoice_for_an_imported_island_customer_is_held(v3, client_for, monkeypatch, column):  # noqa: F811
    monkeypatch.setattr("app.modules.commercial.entitlement_enforcement.customer_capacity", lambda *a: (None, None))
    svc, org = CustomerImportService(v3["db"]), v3["org"].id
    row = "Island Shop,1 Main Rd,,,,NF\n" if column == "Billing Country" else "Island Shop,1 George St,Sydney,NSW,2000,AU,NF\n"
    head = "Company Name,Billing Street,Town,State,Postcode,Billing Country" + (",Shipping Country" if column != "Billing Country" else "")
    out = _preview(svc, f"{head}\n{row}", org)
    assert svc.confirm_import(out["session_id"], org, v3["maker"].id)["imported"] == 1
    c = v3["db"].query(BillingCustomer).filter_by(company_name="Island Shop").one()
    if column == "Billing Country":
        assert c.billing_address == "1 Main Rd, Norfolk Island, 2899"
    got = _estimate(client_for(v3["maker"]), v3, c)
    assert got["action"] == "held" and "external territory" in got["reason"], got


def test_263_the_territory_alone_is_enough_and_a_company_cannot_be_there(v3, client_for):  # noqa: F811
    from app.core.exceptions import ZoikoException
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
    from app.modules.tax.legal_entity_service import LegalEntityService

    ev, org, actor = BuyerEvidenceService(v3["db"]), v3["org"].id, v3["maker"].id
    a = ev.record_address(org, actor, v3["sydney"].id, role=AddressRole.BILLING, country_code="AU", subdivision_code="CX", city="Settlement")
    assert a.postal_code == "6798" and _estimate(client_for(v3["maker"]), v3, v3["sydney"])["action"] == "held"
    with pytest.raises(ZoikoException, match="postcode of Christmas Island is 6798"):
        ev.record_address(org, actor, v3["sydney"].id, role=AddressRole.BILLING, country_code="AU", subdivision_code="CX", postal_code="2000")
    with pytest.raises(ZoikoException, match="from the list"):
        LegalEntityService(v3["db"]).update_entity(v3["au"].id, org, actor, subdivision_code="NF")
