"""India in "Set up a country" (Tax Lead, 30 Dec 2026): the seven steps through the real endpoints, up to an issued invoice, and a
number series for each company. Everything is approved in this test database only."""
import pytest

from app.modules.billing.models import Invoice
from app.modules.tax import country_setup, product_tax_codes
from app.modules.tax.models import SellerLegalEntity
from tests.privacy.test_in_full_journey import _no_entitlement_limit, buyer, j, made_up_gstin  # noqa: F401
from tests.privacy.test_uk_d8_full_journey import INV, SALE_TYPES, T, _product, new_invoice, ok, save, switch_on

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")
CS, WHY = f"{T}/country-setup", {"reason": "checked and agreed"}


def add_company(j, client_for, code="IN1", state="CH", **over):
    return ok(client_for(j["admin"]).post(f"{T}/legal-entities", json={
        "entity_code": code, "legal_name": f"Test India {code} Pvt Ltd", "country_code": "IN", "subdivision_code": state,
        "address_line1": "1 Sample Road", "city": "Chandigarh", "postal_code": "160017", **over}), 201)["id"]


def detail(j, client_for, eid):
    return ok(client_for(j["admin"]).get(f"{CS}/IN", params={"seller_entity_id": eid}))


def register(j, client_for, eid, number):
    return client_for(j["admin"]).post(f"{CS}/IN/registration", json={
        "seller_entity_id": eid, "registration_number": number, "valid_from": "2026-04-01"})


def set_up(j, client_for, eid, state="04"):
    """Steps 3 and 4: the GSTIN and the four sale types, with their approvals."""
    reg = ok(register(j, client_for, eid, made_up_gstin(state).lower()))
    ok(client_for(j["checker"]).post(f"{T}/registrations/{reg['registration_id']}/check/approve", json=WHY))
    for row in ok(client_for(j["admin"]).post(f"{CS}/IN/activations", json={
            "seller_entity_id": eid, "sale_types": list(SALE_TYPES), "effective_from": "2026-04-01"}))["items"]:
        assert row["result"] == "created", row
        ok(client_for(j["tta"]).post(f"{T}/activations/{row['activation_id']}/approve", json=WHY))


def test_india_is_ready_when_its_rates_rules_and_markets_are_and_says_what_waits(j, client_for, monkeypatch):
    india = lambda: next(c for c in ok(client_for(j["admin"]).get(f"{CS}/countries"))["items"] if c["country"] == "IN")      # noqa: E731
    assert india()["status"] == "ready" and india()["missing"] == []                 # SGST is not needed for this
    cfg = detail(j, client_for, add_company(j, client_for))["config"]
    assert "Sales within the company's own State are held" in cfg["sales_note"] and "Rs 5 crore" in cfg["company_note"]
    assert "Customer tax evidence" in cfg["customers_note"]
    real = country_setup._rate_in_force
    monkeypatch.setattr(country_setup, "_rate_in_force", lambda db, code, *a, **kw: None if code == "IN-UTGST" else real(db, code, *a, **kw))
    assert india()["status"] == "preparing" and any(m.endswith("yet: UTGST.") for m in india()["missing"])


def test_the_gstin_is_checked_and_must_be_of_the_company_state(j, client_for):
    no_state = add_company(j, client_for, state=None)
    assert detail(j, client_for, no_state)["company"]["missing_fields"] == ["State"]
    assert "Add the company's State first" in register(j, client_for, no_state, made_up_gstin("04")).text
    eid = add_company(j, client_for, "IN2")
    good = made_up_gstin("04")
    assert "15 characters" in register(j, client_for, eid, "04AAAA").text
    assert "check character" in register(j, client_for, eid, good[:-1] + ("0" if good[-1] != "0" else "1")).text
    r = register(j, client_for, eid, made_up_gstin("29"))
    assert r.status_code == 400 and "registered in Karnataka (29)" in r.text and "State is Chandigarh (04)" in r.text
    assert ok(register(j, client_for, eid, good.lower()))["waiting"] is True


def test_the_seven_steps_lead_to_an_issued_invoice(j, client_for):
    db = j["db"]
    as_ = lambda who: client_for(j[who])           # noqa: E731  (client_for signs in one person at a time)
    eid = add_company(j, client_for)
    set_up(j, client_for, eid)
    d = detail(j, client_for, eid)
    assert d["steps"]["registration"]["done"] and d["steps"]["sale_types"]["done"]
    assert d["steps"]["registration"]["checker_on"] is False
    db.expire_all()
    assert db.get(SellerLegalEntity, eid).primary_tax_id == made_up_gstin("04")
    # step 5: a tax code alone is not enough in India
    p = _product(j, "SAASIN", "SaaS plan")
    p.default_price = 1000
    db.commit()
    dig = next(c for c in ok(as_("admin").get(f"{CS}/tax-codes"))["items"] if c["code"] == "DIG")["tax_code_id"]

    def propose(**sac):
        return ok(as_("admin").post(f"{CS}/products", json={"items": [{"product_id": p.id, "tax_code_id": dig, **sac}]}))["items"][0]

    def row():
        step = detail(j, client_for, eid)["steps"]["products"]
        return next((r for r in step["items"] + step["others"]["items"] if r["product_id"] == p.id), None)

    first = propose()
    ok(as_("checker").post(f"{T}/product-classifications/{first['proposal_id']}/approve", json=WHY))
    assert (row()["state"], row()["current_tax_code_id"]) == ("missing", dig)
    assert propose()["result"] == "exists"                                           # nothing new was sent
    assert "SAC_INVALID" in propose(hsn_sac_code="123456")["message"]
    second = propose(hsn_sac_code="998314")
    assert second["result"] == "created" and row()["state"] == "waiting"
    assert propose(hsn_sac_code="998314")["result"] == "exists"
    ok(as_("checker").post(f"{T}/product-classifications/{second['proposal_id']}/approve", json=WHY))
    assert row() is None
    # step 6
    c = buyer(j, client_for, "Mysuru Buyer")
    confirm = lambda **a: ok(as_("admin").post(f"{CS}/customers", json={"items": [{"customer_id": c.id, "country_code": "IN", **a}]}))["items"][0]   # noqa: E731
    assert "No State" in confirm(city="Mysuru")["warnings"][0]
    assert confirm(city="Mysuru", subdivision_code="KA", postal_code="570001")["warnings"] == []
    # step 7
    switch_on(j, client_for, eid)
    maker = client_for(j["maker"])
    inv_id = new_invoice(j, maker, eid, c, p, currency="INR", price="1000")
    save(maker, inv_id)
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    db.expire_all()
    inv = db.get(Invoice, inv_id)
    assert str(inv.tax_amount) == "180.00" and inv.invoice_number.startswith("IV/") and len(inv.invoice_number) <= 16


def test_each_indian_company_gets_its_own_number_series(j, client_for):
    one, two = add_company(j, client_for), add_company(j, client_for, "IN2")
    n = lambda eid: detail(j, client_for, eid)["steps"]["review"]["numbering"]        # noqa: E731
    assert n(one)["message"] is None and n(one)["max_length"] == 2                   # the first one keeps IV and CN
    assert "Test India IN1 Pvt Ltd already numbers" in n(two)["message"] and "for example I2" in n(two)["message"]
    assert n(two)["suggested"] == {"invoice": "I2", "credit_note": "C2"}
    put = lambda eid, a, b: client_for(j["admin"]).put(f"{T}/legal-entities/{eid}/numbering", json={"invoice_series_code": a, "credit_note_series_code": b})   # noqa: E731
    assert put(two, "IN2", "C2").status_code == 400                                  # 17 characters
    ok(put(two, "I2", "C2"))
    assert n(two)["message"] is None and n(two)["example"].startswith("I2/") and n(two)["credit_note_series"] == "C2"
    three = add_company(j, client_for, "IN3")
    assert n(three)["suggested"] == {"invoice": "I3", "credit_note": "C3"}


def test_the_products_page_sends_people_to_the_setup_for_the_service_code(j, client_for):
    p = _product(j, "CLOUD", "Cloud software")
    p.sold_by_entity_id = add_company(j, client_for)
    j["db"].commit()
    row = product_tax_codes.suggest(j["db"], j["org"].id, [p.id])["items"][0]
    assert row["suggested_code"] is None and "service code (SAC)" in row["note"]


def test_the_country_summary_works_for_an_indian_company(j, client_for):
    eid = add_company(j, client_for)
    set_up(j, client_for, eid)
    s = detail(j, client_for, eid)["summary"]
    assert s["registration"]["country_code"] == "IN" and s["tiles"]["sale_types"] == 4 and s["complete"] is False
    labels = [x["label"] for x in s["do_next"]]
    assert "The registration certificate is not on file" in labels and "No customer in India yet" in labels
