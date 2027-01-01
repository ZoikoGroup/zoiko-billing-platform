"""Item 276: every type of Australian sale works, end to end, with the real AU rule pack (version 3, published in this test
database only) and through the real endpoints and approvals. Runs on SQLite here and on PostgreSQL in test_au_every_type_pg.py."""
from datetime import date
from decimal import Decimal

import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingCustomer, CreditNote, Invoice, InvoiceStatus
from app.modules.billing.services.customer_import_service import CustomerImportService
from app.modules.billing.services.pdf_service import generate_credit_note_pdf, generate_invoice_pdf
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.enums import EntityTaxRegime, VerificationStatus
from app.modules.tax.models import SellerLegalEntity
from app.modules.tax.quote_models import TaxQuote
from tests.conftest import make_organization
from tests.privacy.test_au_full_journey import PRINTED, _cfg, au_world, j, live  # noqa: F401
from tests.privacy.test_uk_d8_full_journey import (  # noqa: F401
    CS, INV, SALE_TYPES, T, _customer, _no_entitlement_limit, _product, new_invoice, ok, save, switch_on,
)
from tests.test_tax_phase3b_packs import _user
from tests.test_uk_vat_documents import _text

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")
D = Decimal
WHY = "Customer cancelled the order before it started"


def an_abn(n: int) -> str:
    """A made-up number with valid ABN check digits."""
    body = [int(c) for c in f"{n:09d}"]
    rest = sum(d * w for d, w in zip(body, (3, 5, 7, 9, 11, 13, 15, 17, 19)))
    a, b = next((a, b) for a in range(1, 10) for b in range(10) if ((a - 1) * 10 + b * 1 + rest) % 89 == 0)
    return f"{a}{b}" + "".join(map(str, body))


def coded(world, client_for, name, code, price="100"):
    """A product with its tax code, proposed by one person and approved by the Finance Approver."""
    p = _product(world, name.upper().replace(" ", "")[:12], name)
    p.default_price = D(price)
    world["db"].commit()
    tax_code = next(c for c in ok(client_for(world["maker"]).get(f"{CS}/tax-codes"))["items"] if c["code"] == code)
    sent = ok(client_for(world["maker"]).post(f"{CS}/products", json={"items": [{"product_id": p.id, "tax_code_id": tax_code["tax_code_id"]}]}))
    ok(client_for(world["checker"]).post(f"{T}/product-classifications/{sent['items'][0]['proposal_id']}/approve", json={"reason": "checked and agreed"}))
    return p


def confirmed(world, client_for, customer, country="AU", **where):
    out = ok(client_for(world["maker"]).post(f"{CS}/customers", json={"items": [{"customer_id": customer.id, "country_code": country, **where}]}))
    assert out["items"][0]["result"] == "created", out
    return customer


def sydney(world, client_for, name, business):
    c = confirmed(world, client_for, _customer(world, name, "Australia"), subdivision_code="NSW", postal_code="2000", city="Sydney", line1="5 Sample Road")
    if business:
        ev, org, who = BuyerEvidenceService(world["db"]), world["org"].id, world["maker"].id
        tid = ev.add_tax_id(org, who, c.id, value="AU123456789")
        ev.record_verification(org, who, tid.id, status=VerificationStatus.VERIFIED, method="fixture", response={"valid": True})
    return c


def held(world, client, eid, customer, product):
    """The plain reason a draft for this customer is held with; it can't be issued, and says the same then."""
    inv = new_invoice(world, client, eid, customer, product, currency="AUD")
    save(client, inv)
    summary = ok(client.get(f"{T}/invoices/{inv}/tax-summary"))
    assert summary["can_issue"] is False and summary["totals"] is None and summary["held"]["checked_at"]
    refused = client.post(f"{INV}/{inv}/finalize")
    assert refused.status_code == 400
    message = refused.json()["message"]
    assert message.startswith(f"Held: GST can't be worked out yet because {summary['held']['reason']}.") and "NOT_DETERMINED" not in message
    assert "Nothing was sent to the customer" in message
    world["db"].expire_all()
    row = world["db"].get(Invoice, inv)
    assert row.status == InvoiceStatus.DRAFT and not row.tax_amount
    return summary["held"]


# ── the four sale types ──────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("sale_type,code,business", [
    ("B2B_SERVICES", "SVC", True), ("B2C_SERVICES", "SVC", False), ("B2B_DIGITAL", "DIG", True), ("B2C_DIGITAL", "DIG", False)])
def test_276_each_sale_type_issues_at_ten_percent_and_is_reversed_exactly(j, client_for, live, sale_type, code, business):  # noqa: F811
    db, maker = j["db"], client_for(j["maker"])
    product, buyer = coded(j, client_for, f"Item {sale_type}", code, "33.33"), sydney(j, client_for, f"Buyer {sale_type}", business)
    maker = client_for(j["maker"])
    inv_id = new_invoice(j, maker, live["eid"], buyer, product, price="33.33", currency="AUD")
    save(maker, inv_id)
    line = ok(maker.get(f"{T}/invoices/{inv_id}/tax-summary"))["lines"][0]
    assert line["tax_code"] == code and [D(str(c["rate_percent"])) for c in line["components"]] == [D(10)]
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    assert inv.status == InvoiceStatus.SENT and (inv.tax_amount, inv.total_amount) == (D("3.33"), D("36.66"))
    quote = db.get(TaxQuote, inv.tax_quote_id)
    assert {getattr(ln.transaction_class, "name", ln.transaction_class) for ln in quote.lines} == {sale_type}
    text = " ".join(_text(generate_invoice_pdf(inv, buyer, inv.items, _cfg(j), db)).split())
    assert "TAX INVOICE" in text and PRINTED in text and "10%" in text

    ok(maker.post(f"{T}/invoices/{inv_id}/credit-notes", json={"lines": [{"invoice_item_id": i.id, "fraction": "1"} for i in inv.items], "reason": WHY}), 201)
    db.expire_all()
    note = db.query(CreditNote).filter(CreditNote.invoice_id == inv_id).one()
    assert (note.tax_amount, note.total_amount) == (inv.tax_amount, inv.total_amount)
    text = " ".join(_text(generate_credit_note_pdf(note, buyer, _cfg(j), db=db)).split())
    assert "Adjustment Note" in text and WHY in text and PRINTED in text


# ── held, each with its own reason ───────────────────────────────────────────────────────────────────────────────

def test_276_each_held_case_has_its_own_plain_reason(j, client_for, live):  # noqa: F811
    nz = confirmed(j, client_for, _customer(j, "Auckland Buyer", "New Zealand"), "NZ")
    norfolk = confirmed(j, client_for, _customer(j, "Norfolk Buyer", "Australia"), postal_code="2899", city="Burnt Pine")
    christmas = confirmed(j, client_for, _customer(j, "Christmas Buyer", "Australia"), postal_code="6798", city="Settlement")
    unconfirmed, nowhere = _customer(j, "Unconfirmed Buyer", "Australia"), _customer(j, "Nowhere Buyer", None)
    maker = client_for(j["maker"])
    why = {k: held(j, maker, live["eid"], c, live["saas"]) for k, c in
           {"nz": nz, "norfolk": norfolk, "christmas": christmas, "unconfirmed": unconfirmed, "nowhere": nowhere}.items()}
    assert why["nz"]["reason"] == "Wattle Journey Pty Ltd can't charge GST to customers in New Zealand yet"
    assert why["norfolk"]["reason"] == "Norfolk Island is an Australian external territory, where GST doesn't apply"
    assert why["christmas"]["reason"] == "Christmas Island is an Australian external territory, where GST doesn't apply"
    assert why["unconfirmed"]["reason"] == "nobody has confirmed the customer's tax address yet"
    assert why["nowhere"]["reason"] == "the customer's address has no country"
    assert len({w["reason"] for w in why.values()}) == 5 and {w["fix"]["kind"] for w in why.values()} == {"address"}
    assert why["unconfirmed"]["fix"]["label"] == "Confirm the address" and why["nz"]["fix"]["customer_id"] == nz.id


def test_276_a_confirmed_address_releases_the_invoice(j, client_for, live):  # noqa: F811
    buyer = _customer(j, "Later Buyer", "Australia")
    maker = client_for(j["maker"])
    held(j, maker, live["eid"], buyer, live["saas"])
    inv = j["db"].query(Invoice).filter_by(customer_id=buyer.id).one()
    confirmed(j, client_for, buyer, subdivision_code="NSW", postal_code="2000", city="Sydney")
    maker = client_for(j["maker"])
    save(maker, inv.id)
    summary = ok(maker.get(f"{T}/invoices/{inv.id}/tax-summary"))
    assert summary["held"] is None and summary["can_issue"] is True


# ── two companies in one organization ────────────────────────────────────────────────────────────────────────────

def second_company(world, client_for, sale_types):
    as_ = lambda who: client_for(world[who])           # noqa: E731
    eid = ok(as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "AU2", "legal_name": "Banksia Second Pty Ltd", "country_code": "AU", "subdivision_code": "VIC",
        "address_line1": "2 Collins Street", "city": "Melbourne", "postal_code": "3000"}), 201)["id"]
    reg = ok(as_("admin").post(f"{CS}/AU/registration", json={"seller_entity_id": eid, "registration_number": an_abn(123456789), "valid_from": "2026-01-01"}))
    ok(as_("checker").post(f"{T}/registrations/{reg['registration_id']}/check/approve", json={"reason": "checked and agreed"}))
    for i in ok(as_("admin").post(f"{CS}/AU/activations", json={"seller_entity_id": eid, "sale_types": sale_types, "effective_from": "2026-01-01"}))["items"]:
        ok(as_("checker").post(f"{T}/activations/{i['activation_id']}/check/approve", json={"reason": "checked and agreed"}))
        ok(as_("tta").post(f"{T}/activations/{i['activation_id']}/approve", json={"reason": "checked and agreed"}))
    return eid


def issued(world, client, eid, buyer, product, typed="0"):
    inv_id = new_invoice(world, client, eid, buyer, product, currency="AUD")
    if typed != "0":
        ok(client.put(f"{INV}/{inv_id}/items", json={"items": [{"line_number": 1, "product_id": product.id, "description": product.name,
                                                               "quantity": "1", "unit_price": "100", "tax_percentage": typed}]}))
    else:
        save(client, inv_id)
    ok(client.post(f"{INV}/{inv_id}/finalize"))
    world["db"].expire_all()
    return world["db"].get(Invoice, inv_id)


def test_276_a_manual_company_and_an_automatic_one_side_by_side(j, client_for, live):  # noqa: F811
    buyer = sydney(j, client_for, "Shared Buyer", True)
    two = second_company(j, client_for, ["B2B_DIGITAL"])
    maker = client_for(j["maker"])
    manual = issued(j, maker, two, buyer, live["saas"], typed="7")
    automatic = issued(j, maker, live["eid"], buyer, live["saas"])
    assert (manual.tax_amount, manual.tax_quote_id) == (D("7.00"), None)                       # what the person typed
    assert automatic.tax_amount == D("10.00") and automatic.tax_quote_id
    regime = lambda eid: j["db"].get(SellerLegalEntity, eid).tax_regime                         # noqa: E731
    assert (regime(live["eid"]), regime(two)) == (EntityTaxRegime.GOVERNED, EntityTaxRegime.LEGACY_MANUAL)
    assert ok(maker.get(f"{T}/invoices/{manual.id}/tax-summary"))["governed"] is False


def test_276_two_automatic_companies_have_their_own_series_and_approvals(j, client_for, live):  # noqa: F811
    buyer = sydney(j, client_for, "Both Buyer", True)
    service = coded(j, client_for, "Consulting day", "SVC")
    two = second_company(j, client_for, ["B2B_SERVICES"])
    refused = client_for(j["admin"]).post("/api/v1/tax/regime-migrations", json={
        "seller_entity_id": two, "effective_date": date.today().isoformat(), "reason": "second company"})
    assert refused.status_code == 400 and "its own invoice number series" in refused.json()["message"]
    ok(client_for(j["admin"]).put(f"{T}/legal-entities/{two}/numbering", json={"invoice_series_code": "AU2", "credit_note_series_code": "AU2C"}))
    switch_on(j, client_for, two)
    maker = client_for(j["maker"])
    first, second = issued(j, maker, live["eid"], buyer, live["saas"]), issued(j, maker, two, buyer, service)
    again = issued(j, maker, live["eid"], buyer, live["saas"])
    series = lambda inv: (inv.invoice_number.rsplit("/", 1)[0], int(inv.invoice_number.rsplit("/", 1)[1]))      # noqa: E731
    assert series(first)[0] == series(again)[0] != series(second)[0]
    assert (series(first)[1], series(again)[1], series(second)[1]) == (1, 2, 1)
    # AU2 may sell services only; AU1's approval for digital sales is not AU2's
    why = held(j, maker, two, buyer, live["saas"])
    assert why["reason"] == "this company isn't approved to charge it for this kind of sale"


# ── two organizations ────────────────────────────────────────────────────────────────────────────────────────────

def test_276_two_organizations_never_see_or_change_each_other(j, client_for, live):  # noqa: F811
    db = j["db"]
    org = make_organization(db, code="AUOTHER", name="Other Org")
    other = {"db": db, "org": org, "admin": _user(db, "admin@other.example", UserRole.ORG_ADMIN, org.id),
             "maker": _user(db, "maker@other.example", UserRole.BILLING_ADMIN, org.id),
             "checker": _user(db, "checker@other.example", UserRole.FINANCE_APPROVER, org.id)}
    db.commit()
    own = ok(client_for(other["admin"]).post(f"{T}/legal-entities", json={
        "entity_code": "AU1", "legal_name": "Other Wattle Pty Ltd", "country_code": "AU", "subdivision_code": "QLD",
        "address_line1": "3 Queen Street", "city": "Brisbane", "postal_code": "4000"}), 201)["id"]
    maker = client_for(j["maker"])
    inv = issued(j, maker, live["eid"], sydney(j, client_for, "Private Buyer", True), live["saas"])
    inv_id, number, buyer_id, saas_id, eid = inv.id, inv.invoice_number, inv.customer_id, live["saas"].id, live["eid"]

    for who in ("admin", "maker"):
        c = client_for(other[who])
        for url in (f"{INV}/{inv_id}", f"{T}/invoices/{inv_id}/tax-summary", f"{T}/customers/{buyer_id}/tax-evidence",
                    f"{CS}/AU?seller_entity_id={eid}", f"{T}/invoices/help?customer_id={buyer_id}"):
            assert c.get(url).status_code in (400, 403, 404), url
        assert number not in c.get(INV).text
        for url in (INV, f"{T}/legal-entities", f"{T}/registrations", f"{T}/known-towns", f"{T}/issuing-company", f"{CS}/AU?seller_entity_id={own}"):
            body = c.get(url).text
            assert "Private Buyer" not in body and "Wattle Journey" not in body and "Sydney" not in body, url
        assert c.post(f"{INV}/{inv_id}/finalize").status_code in (400, 403, 404)
        assert c.post(f"{T}/invoices/{inv_id}/credit-notes", json={"lines": [], "reason": WHY}).status_code in (400, 403, 404, 422)
        for path, item in ((f"{CS}/customers", {"customer_id": buyer_id, "country_code": "NZ"}), (f"{CS}/products", {"product_id": saas_id, "tax_code_id": 1})):
            r = c.post(path, json={"items": [item]})
            assert r.status_code in (400, 403, 404) or all(i["result"] == "error" for i in r.json()["items"]), path
        r = c.post(f"{T}/customers/use-old-country", json={"customer_ids": [buyer_id]})
        assert r.json()["items"][0]["result"] == "error"
    db.expire_all()
    assert db.query(CreditNote).filter(CreditNote.invoice_id == inv_id).count() == 0
    maker = client_for(j["maker"])
    assert ok(maker.get(f"{T}/customers/{buyer_id}/tax-evidence")) and "Other Wattle" not in maker.get(f"{T}/legal-entities").text


# ── imported customers ───────────────────────────────────────────────────────────────────────────────────────────

def test_276_imported_customers_are_held_for_the_same_reasons(j, client_for, live, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.modules.commercial.entitlement_enforcement.customer_capacity", lambda *a: (None, None))
    nz = confirmed(j, client_for, _customer(j, "Hand NZ", "New Zealand"), "NZ")
    nf = confirmed(j, client_for, _customer(j, "Hand NF", "Australia"), postal_code="2899", city="Burnt Pine")
    svc, org = CustomerImportService(j["db"]), j["org"].id
    file = "Company Name,Email,Billing Address,Billing Country\nImport NZ,nz@example.com,\"1 Queen St, Auckland\",NZ\nImport NF,nf@example.com,1 Taylors Road,NF\n"
    out = svc.preview_import(file.encode(), "list.csv", {}, org)
    done = svc.confirm_import(out["session_id"], org, j["maker"].id)
    assert done["imported"] == 2, done
    by_name = {c.company_name: c for c in j["db"].query(BillingCustomer).filter(BillingCustomer.organization_id == org)}
    maker = client_for(j["maker"])
    for made, imported in ((nz, by_name["Import NZ"]), (nf, by_name["Import NF"])):
        a, b = (held(j, maker, live["eid"], c, live["saas"]) for c in (made, imported))
        assert a["reason"] == b["reason"] and a["fix"]["label"] == b["fix"]["label"]
