"""Smart round 2, items 265 to 274: customer codes, totals per currency, why an invoice is held, and imported addresses."""


import pytest

from app.modules.billing.models import BillingCustomer, InvoiceStatus
from app.modules.billing.services.customer_import_service import CustomerImportService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.services.dashboard_service import BillingDashboardService
from app.modules.tax import country_setup, import_columns
from app.modules.tax.enums import AddressRole
from app.modules.tax.models import CustomerTaxAddress
from tests.conftest import make_customer, make_invoice
from tests.test_au_b5_digital_pack import issued, v3, w  # noqa: F401
from tests.test_tax_phase3b_packs import build_world, customer as make_buyer

TAX = "/api/v1/tax"


@pytest.fixture()
def shop(db_session, monkeypatch):
    from app.modules.commercial.entitlement_enforcement import EntitlementEnforcementService

    monkeypatch.setattr(EntitlementEnforcementService, "assert_within_limit", lambda *a, **k: None)
    monkeypatch.setattr("app.modules.commercial.entitlement_enforcement.customer_capacity", lambda *a: (None, None))
    return build_world(db_session, org_code="IMP")


def run(shop, text, strategy="skip"):
    svc, org = CustomerImportService(shop["db"]), shop["org"].id
    out = svc.preview_import(text.encode(), "list.csv", {}, org)
    return out, svc.confirm_import(out["session_id"], org, shop["maker"].id, duplicate_strategy=strategy)


def named(shop, name):
    return shop["db"].query(BillingCustomer).filter_by(organization_id=shop["org"].id, company_name=name).one()


def tax_address(shop, customer):
    return shop["db"].query(CustomerTaxAddress).filter_by(customer_id=customer.id, role=AddressRole.BILLING, superseded_at=None).one_or_none()


# ── 266 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_266_imported_and_typed_customers_share_one_number_series(shop):
    db, org = shop["db"], shop["org"].id
    first = CustomerService(db).create_customer(org, shop["maker"].id, company_name="By hand", email="hand@example.com")
    assert first.customer_code == "CUST-00001"
    out, done = run(shop, "Company Name,Customer Code,Email\nTest Customer Auckland,,a@example.com\nOwn Code,CUST-00003,b@example.com\nThird,,c@example.com\n")
    assert [r["mapped_data"]["customer_code"] for r in out["rows"]] == ["CUST-00002", "CUST-00003", "CUST-00004"]        # shown before saving
    assert done["imported"] == 3, done
    assert [named(shop, n).customer_code for n in ("Test Customer Auckland", "Own Code", "Third")] == ["CUST-00002", "CUST-00003", "CUST-00004"]
    assert CustomerService(db).create_customer(org, shop["maker"].id, company_name="After", email="after@example.com").customer_code == "CUST-00005"


def test_266_a_preview_uses_no_number_and_the_same_file_twice_is_a_duplicate(shop):
    svc, org = CustomerImportService(shop["db"]), shop["org"].id
    file = "Company Name\nNo Email Ltd\n"
    for _ in range(2):
        assert svc.preview_import(file.encode(), "l.csv", {}, org)["rows"][0]["mapped_data"]["customer_code"] == "CUST-00001"
    run(shop, file)
    out, done = run(shop, file)
    assert out["rows"][0]["status"] == "duplicate" and out["rows"][0]["matched_existing_code"] == "CUST-00001" and done["skipped"] == 1
    _, done = run(shop, file, strategy="overwrite")
    assert done["imported"] == 1 and named(shop, "No Email Ltd").customer_code == "CUST-00001"                               # keeps its code


# ── 267 ──────────────────────────────────────────────────────────────────────────────────────────────────────────

def test_267_one_figure_per_currency_and_the_rate_of_the_rest(shop):
    db, org = shop["db"], shop["org"].id
    buyer = make_customer(db, org, code="B1", email="b1@example.com")
    for currency, total in (("INR", 1000), ("AUD", 100), ("AUD", 50), ("GBP", 20)):
        inv = make_invoice(db, org, buyer.id, status=InvoiceStatus.SENT, total_amount=str(total), invoice_number=f"{currency}-{total}")
        inv.currency = currency
    db.commit()
    kpis = BillingDashboardService(db).get_kpis(org, use_cache=False)
    assert {r["currency"]: (float(r["revenue"]), float(r["outstanding"])) for r in kpis["by_currency"]} == {
        "AUD": (150.0, 150.0), "GBP": (20.0, 20.0), "INR": (1000.0, 1000.0)}
    others = {r["currency"] for r in kpis["conversion"]["rates"]}
    assert others == {"AUD", "GBP", "INR"} - {kpis["conversion"]["base"]} and all("date" in r and "rate" in r for r in kpis["conversion"]["rates"])


# ── 274: imported addresses ──────────────────────────────────────────────────────────────────────────────────────

def test_274_the_import_fills_the_country_and_says_what_is_left(shop):
    out, _ = run(shop, "Company Name,Email,Billing Address,Billing Country\nAuckland,a@example.com,\"1 Queen St, Auckland\",NZ\n"
                       "Sydney,s@example.com,\"1 George St, Sydney NSW 2000\",AU\nNowhere,n@example.com,1 Road,\n")
    assert [r["address_to_confirm"] for r in out["rows"]] == [
        None, "The country is saved as Australia. Confirm the town, state and postcode afterwards.", "No country: tax can't be worked out until you add it on the customer."]
    assert out["addresses_to_confirm"] == 2 and {r["status"] for r in out["rows"]} == {"valid"}
    assert tax_address(shop, named(shop, "Auckland")).country_code == "NZ" and tax_address(shop, named(shop, "Sydney")).country_code == "AU"
    assert tax_address(shop, named(shop, "Nowhere")) is None


@pytest.mark.parametrize("text,code", [
    ("1 taylors road, NSW 2899", "NF"), ("1 Taylors Road, Burnt Pine, Norfolk Island", "NF"), ("2 Gaze Rd, Christmas Island 6798, Australia", "CX"),
    ("Home Island, Cocos (Keeling) Islands 6799", "CC"), ("2899 George St, Sydney NSW 2000", None), ("5 Norfolk Island Drive, Sydney NSW 2000", None), ("", None)])
def test_274_an_old_island_address_stays_outside_gst(text, code):
    assert import_columns.island_in_text(text) == code


def test_274_an_address_somebody_confirmed_is_not_replaced_by_a_country(shop):
    run(shop, "Company Name,Email,Billing Address,City,State,Postcode,Billing Country\nFull,f@example.com,1 George St,Sydney,NSW,2000,AU\n")
    run(shop, "Company Name,Email,Phone,Billing Country\nFull,f@example.com,0290000000,AU\n", strategy="overwrite")
    a = tax_address(shop, named(shop, "Full"))
    assert (a.city, a.postal_code) == ("Sydney", "2000")


def test_274_the_country_of_the_old_address_on_one_click(shop, client_for):
    db, org = shop["db"], shop["org"].id
    old = {}
    for name, country, address in (("Old NZ", "NZ", "1 Queen St"), ("Old Norfolk", "AU", "1 taylors road, NSW 2899"), ("No country", None, "1 Road")):
        c = old[name] = make_customer(db, org, code=name[:8], email=f"{name.replace(' ', '')}@example.com")
        c.billing_country, c.billing_address = country, address
    db.commit()
    ids = [c.id for c in old.values()]
    assert client_for(shop["checker"]).post(f"{TAX}/customers/use-old-country", json={"customer_ids": ids}).status_code == 403
    r = client_for(shop["maker"]).post(f"{TAX}/customers/use-old-country", json={"customer_ids": ids}).json()["items"]
    assert [i["result"] for i in r] == ["created", "created", "error"] and "GST applies to" in r[1]["warnings"][0]
    assert tax_address(shop, old["Old NZ"]).country_code == "NZ" and tax_address(shop, old["Old Norfolk"]).subdivision_code == "NF"
    assert tax_address(shop, old["Old NZ"]).created_by == shop["maker"].id
    again = client_for(shop["maker"]).post(f"{TAX}/customers/use-old-country", json={"customer_ids": ids[:1]}).json()["items"][0]
    assert again["result"] == "skipped"


# ── 271: the setup shows every customer of the company ───────────────────────────────────────────────────────────

def test_271_a_customer_abroad_is_shown_in_the_setup_of_the_company_that_bills_it(v3, client_for):  # noqa: F811
    db, org = v3["db"], v3["org"].id
    away = make_customer(db, org, code="AWAY", email="away@example.com")
    away.billing_country, away.billed_by_entity_id = "NZ", v3["au"].id
    bare = make_buyer(v3, "AU", "BARE")
    bare.billed_by_entity_id = v3["au"].id
    db.commit()
    get = lambda: client_for(v3["admin"]).get(f"{TAX}/country-setup/AU", params={"seller_entity_id": v3["au"].id}).json()["steps"]["customers"]  # noqa: E731
    step = get()
    assert [c["customer_id"] for c in step["outside"]["items"]] == [away.id]
    assert away.id not in {c["customer_id"] for c in step["here"]["items"] + step["elsewhere"]["items"]}
    assert bare.id in {c["customer_id"] for c in step["incomplete"]["items"]}                       # only a country: still to complete
    done = step["done"]
    country_setup.bulk_confirm_addresses(db, org, v3["maker"].id, [{"customer_id": away.id, "country_code": "NZ", "city": "Auckland"}])
    step = get()
    assert step["outside"]["missing"] == 0 and step["outside"]["confirmed"][0]["country_code"] == "NZ" and step["done"] == done


# ── 250, 265: small answers the forms use ────────────────────────────────────────────────────────────────────────

def test_265_the_towns_an_organization_used_before_with_their_country(v3, client_for):  # noqa: F811
    towns = client_for(v3["maker"]).get(f"{TAX}/known-towns").json()
    assert {"postal_code": "2000", "city": "Sydney", "country_code": "AU"}.items() <= next(t for t in towns if t["city"] == "Sydney").items()


def test_250_the_credit_form_knows_the_country_of_the_company(v3, issued):  # noqa: F811
    from app.modules.billing.services.credit_note_flow import flow_for

    assert flow_for(v3["db"], v3["org"].id, invoice_id=issued.id)["seller_country"] == "AU"
