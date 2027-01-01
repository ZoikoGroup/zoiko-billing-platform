"""Item 358 for an Australian company: its issued Tax Invoice and Adjustment Note keep the ABN, names and addresses they were issued with."""
from app.modules.billing.document_snapshot_models import DocumentIssuerSnapshot
from app.modules.billing.models import BillingConfiguration, BillingCustomer
from app.modules.tax.enums import EntityTaxRegime, RegistrationStatus
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity
from tests.privacy.test_au_full_journey import PRINTED, au_world, j, live, pytestmark  # noqa: F401
from tests.privacy.test_uk_d8_full_journey import INV, T, _no_entitlement_limit, new_invoice, ok, save  # noqa: F401
from tests.test_uk_vat_documents import _text


def test_an_australian_tax_invoice_and_adjustment_note_keep_what_they_were_issued_with(j, client_for, live):  # noqa: F811
    db = j["db"]
    as_ = lambda who: client_for(j[who])           # noqa: E731
    inv = new_invoice(j, as_("maker"), live["eid"], live["buyer"], live["saas"], currency="AUD")
    save(as_("maker"), inv)
    ok(as_("maker").post(f"{INV}/{inv}/finalize"))
    item = ok(as_("maker").get(f"{INV}/{inv}/items"))[0]["id"]
    cn = ok(as_("maker").post(f"{T}/invoices/{inv}/credit-notes", json={
        "lines": [{"invoice_item_id": item, "fraction": "0.5"}], "reason": "Price corrected"}), 201)["credit_note_id"]
    ok(as_("checker").post(f"/billing/credit-notes/{cn}/approve", params={"reason": "checked and agreed"}))
    ok(as_("maker").post(f"/billing/credit-notes/{cn}/issue"))
    assert db.query(DocumentIssuerSnapshot).count() == 2

    def printed():
        db.expire_all()
        return [_text(as_("admin").get(f"{T}/{kind}/{i}/pdf").content) for kind, i in (("invoices", inv), ("credit-notes", cn))]

    before = printed()
    for text, title in zip(before, ("TAX INVOICE", "Adjustment Note")):
        assert title in text and PRINTED in text and "Wattle Journey Pty Ltd" in text and "Melbourne Buyer Pty" in text
    e = db.get(SellerLegalEntity, live["eid"])
    e.legal_name, e.address_line1, e.city, e.subdivision_code, e.primary_tax_id = "Renamed Pty Ltd", "9 Renamed Street", "Perth", "WA", "53004085616"
    e.tax_regime = EntityTaxRegime.LEGACY_MANUAL                                      # and no longer an Australian GST seller at all
    db.query(EntityTaxRegistration).filter_by(seller_entity_id=e.id).update({"status": RegistrationStatus.DEREGISTERED})
    db.query(BillingCustomer).filter_by(id=live["buyer"].id).update({"company_name": "Renamed Buyer", "display_name": "Renamed Buyer",
                                                                     "billing_address": "7 Renamed Lane"})
    db.query(BillingConfiguration).filter_by(organization_id=j["org"].id).update({"company_name": "Renamed Group", "country": "Canada"})
    db.commit()
    assert printed() == before
