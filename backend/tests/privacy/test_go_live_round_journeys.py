"""Items 340 and 343 through the real endpoints, for a UK and an Indian company: the list turns green step by step, and the tax of a draft
is said in words, with the tax's own name, before the invoice is issued."""
import pytest

from app.modules.tax.models import ProductTaxClassification, SellerLegalEntity
from tests.privacy.test_in_country_setup import CS, WHY, add_company, set_up
from tests.privacy.test_in_full_journey import _no_entitlement_limit, buyer, j as in_world  # noqa: F401
from tests.privacy.test_uk_d8_full_journey import INV, T, _product, b5_world, j as uk_world, new_invoice, ok, save, set_up_uk, switch_on  # noqa: F401

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")


def rows(client, eid):
    return {r["key"]: r for r in ok(client.get(f"{T}/ready-to-invoice", params={"entity_id": eid}))["items"][0]["rows"]}


def said(client, inv_id):
    return ok(client.get(f"{T}/invoices/{inv_id}/tax-summary"))["explained"]


def test_a_uk_draft_says_its_vat_and_why_until_it_is_issued(uk_world, client_for):  # noqa: F811
    s = set_up_uk(uk_world, client_for)
    switch_on(uk_world, client_for, s["eid"])
    assert rows(client_for(uk_world["admin"]), s["eid"])["tax"]["detail"] == "Automatic VAT is on."
    maker = client_for(uk_world["maker"])
    inv_id = new_invoice(uk_world, maker, s["eid"], s["buyer"], s["saas"])
    assert said(maker, inv_id) == []                                                   # nothing is worked out yet
    save(maker, inv_id)
    (line,) = said(maker, inv_id)
    assert (line["tax_word"], line["rate"], float(line["tax"]), float(line["total"])) == ("VAT", "20%", 20.0, 120.0)
    assert line["why"] == "UK seller, UK customer, DIG, UK rule pack v3", line
    ok(maker.post(f"{INV}/{inv_id}/finalize"))
    assert said(maker, inv_id) == []                                                   # an issued invoice shows its own record


def test_an_indian_company_needs_its_state_and_a_service_code_and_hears_gst(in_world, client_for):  # noqa: F811
    db, as_ = in_world["db"], lambda who: client_for(in_world[who])
    eid = add_company(in_world, client_for)
    set_up(in_world, client_for, eid)
    p = _product(in_world, "SAASIN", "SaaS plan")
    p.default_price = 1000
    db.commit()
    dig = next(c for c in ok(as_("admin").get(f"{CS}/tax-codes"))["items"] if c["code"] == "DIG")["tax_code_id"]
    sent = ok(as_("admin").post(f"{CS}/products", json={"items": [{"product_id": p.id, "tax_code_id": dig, "hsn_sac_code": "998314"}]}))["items"][0]
    ok(as_("checker").post(f"{T}/product-classifications/{sent['proposal_id']}/approve", json=WHY))
    c = buyer(in_world, client_for, "Mysuru Buyer")
    ok(as_("admin").post(f"{CS}/customers", json={"items": [{"customer_id": c.id, "country_code": "IN", "city": "Mysuru",
                                                          "subdivision_code": "KA", "postal_code": "570001"}]}))
    switch_on(in_world, client_for, eid)
    seen = rows(as_("admin"), eid)
    assert seen["tax"]["detail"] == "Automatic GST is on."
    assert seen["details"]["done"] and seen["registration"]["done"] and seen["customer"]["done"], seen
    maker = as_("maker")
    inv_id = new_invoice(in_world, maker, eid, c, p, currency="INR", price="1000")
    save(maker, inv_id)
    lines = said(maker, inv_id)
    assert lines and {x["tax_word"] for x in lines} == {"GST"} and "Indian seller, Indian customer, DIG, Indian rule pack v" in lines[0]["why"]
    # without a State, or with a tax code but no service code, the list says what is missing
    db.query(ProductTaxClassification).filter_by(product_id=p.id).update({"hsn_sac_code": None})
    db.query(SellerLegalEntity).filter_by(id=eid).update({"subdivision_code": None})
    db.commit()
    seen = rows(as_("admin"), eid)
    assert not seen["details"]["done"] and seen["details"]["detail"] == "Missing: State."
    assert not seen["tax_codes"]["done"] and "no tax code with a SAC yet" in seen["tax_codes"]["detail"], seen["tax_codes"]
