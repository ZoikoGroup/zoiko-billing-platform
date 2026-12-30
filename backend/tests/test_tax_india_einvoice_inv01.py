"""tests/test_tax_india_einvoice_inv01.py
The complete FORM GST INV-01 (flag india_einvoice_inv01_v12, default OFF; DEC-2026-12-29-IN-EINV-V12). The amounts come from real
tax quotes of the GB test world, relabelled as Indian GST; the names, addresses and GSTINs are made up."""
import csv
import json
import pathlib
import re
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
import sqlalchemy as sa

from app.config import settings
from app.core import rollout
from app.modules.billing.models import InvoiceStatus
from app.modules.tax import einvoice_inv01, india_evidence, irp_contract
from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
from app.modules.tax.classification_service import ClassificationService
from app.modules.tax.einvoice_models import EInvoiceState
from app.modules.tax.einvoice_service import EInvoiceService, StatutoryPending, StatutoryRejected, expected_irn
from app.modules.tax.enums import AddressRole
from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.conftest import make_organization
from tests.fixtures.irp_fake_gateway import FakeIrpGateway
from tests.test_tax_india_d1_d3 import set_flag
from tests.test_tax_india_einvoice import BUYER, SELLER
from tests.test_tax_phase3a_governed import buyer, draft, finalize, quote
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)

FLAG = "india_einvoice_inv01_v12"
SOURCES = pathlib.Path(__file__).resolve().parents[2] / "docs" / "tax-implementation" / "sources"

# Our own table of the limits NIC publishes for the fields we send (IN-W04). Not a copy of its schema: no reuse terms were found.
TEXT = r'[^"\\]*'
MONEY_LINE, MONEY_TOTAL = (0, 999999999999.99), (0, 99999999999999.98)
LIMITS = {
    "Version": (1, 6, r"1\.[12]"), "TranDtls.TaxSch": (3, 3, "GST"), "TranDtls.SupTyp": (3, 3, "B2B"),
    "DocDtls.Typ": (3, 3, "INV"), "DocDtls.No": (1, 16, r"[a-zA-Z1-9][a-zA-Z0-9/-]{0,15}"),
    "DocDtls.Dt": (10, 10, r"[0-3][0-9]/[0-1][0-9]/20[1-2][0-9]"),
    "SellerDtls.Gstin": (15, 15, "[0-9]{2}[0-9A-Z]{13}"), "SellerDtls.LglNm": (3, 100, TEXT), "SellerDtls.Addr1": (1, 100, TEXT),
    "SellerDtls.Addr2": (3, 100, TEXT), "SellerDtls.Loc": (3, 50, TEXT), "SellerDtls.Pin": (100000, 999999),
    "SellerDtls.Stcd": (1, 2, "[0-9]+"),
    "BuyerDtls.Gstin": (15, 15, "[0-9]{2}[0-9A-Z]{13}"), "BuyerDtls.LglNm": (3, 100, TEXT), "BuyerDtls.Pos": (1, 2, "[0-9]+"),
    "BuyerDtls.Addr1": (1, 100, TEXT), "BuyerDtls.Addr2": (3, 100, TEXT), "BuyerDtls.Loc": (3, 100, TEXT),
    "BuyerDtls.Pin": (100000, 999999), "BuyerDtls.Stcd": (1, 2, "[0-9]+"),
    "ItemList.SlNo": (1, 6, "[0-9]+"), "ItemList.PrdDesc": (3, 300, TEXT), "ItemList.IsServc": (1, 1, "Y"),
    "ItemList.HsnCd": (6, 6, "99[0-9]{4}"), "ItemList.Qty": (0, 9999999999.999), "ItemList.UnitPrice": (0, 999999999999.999),
    "ItemList.TotAmt": MONEY_LINE, "ItemList.Discount": MONEY_LINE, "ItemList.AssAmt": MONEY_LINE, "ItemList.GstRt": (0, 999.999),
    "ItemList.IgstAmt": MONEY_LINE, "ItemList.CgstAmt": MONEY_LINE, "ItemList.SgstAmt": MONEY_LINE, "ItemList.TotItemVal": MONEY_LINE,
    "ValDtls.AssVal": MONEY_TOTAL, "ValDtls.CgstVal": MONEY_TOTAL, "ValDtls.SgstVal": MONEY_TOTAL, "ValDtls.IgstVal": MONEY_TOTAL,
    "ValDtls.TotInvVal": MONEY_TOTAL,
}


def _flat(payload):
    """[(NIC field name, value)] for every value in the form"""
    out = [("Version", payload["Version"])]
    for section in ("TranDtls", "DocDtls", "SellerDtls", "BuyerDtls", "ValDtls"):
        out += [(f"{section}.{k}", v) for k, v in payload[section].items()]
    for line in payload["ItemList"]:
        out += [(f"ItemList.{k}", v) for k, v in line.items()]
    return out


def _always_mandatory():
    with open(SOURCES / "IN28_INV01_V12_COMPARISON.csv", encoding="utf-8", newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["requirement_v1_1"] == "Mandatory" and r["sent_today"] != "(section)"]
    return {r["nic_json_name"] for r in rows if r["nic_json_name"] not in ("", "Irn", "ItemList", "ValDtls")}   # the portal makes the Irn


def check_form(payload):
    json.loads(json.dumps(payload))
    values = _flat(payload)
    assert _always_mandatory() <= {k for k, _ in values}
    for name, value in values:
        rule = LIMITS[name]                                       # an unexpected field fails here
        if len(rule) == 3:
            assert isinstance(value, str) and rule[0] <= len(value) <= rule[1] and re.fullmatch(rule[2], value), name
        else:
            assert isinstance(value, (int, float)) and rule[0] <= value <= rule[1], name
    d = lambda x: Decimal(str(x))                                                       # noqa: E731
    for i in payload["ItemList"]:
        assert d(i["TotAmt"]) - d(i["Discount"]) == d(i["AssAmt"])
        assert abs(d(i["AssAmt"]) + d(i["IgstAmt"]) + d(i["CgstAmt"]) + d(i["SgstAmt"]) - d(i["TotItemVal"])) <= 1
    for total, item in (("AssVal", "AssAmt"), ("IgstVal", "IgstAmt"), ("CgstVal", "CgstAmt"), ("SgstVal", "SgstAmt"),
                        ("TotInvVal", "TotItemVal")):
        assert d(payload["ValDtls"][total]) == sum(d(i[item]) for i in payload["ItemList"])


# ── the test world ───────────────────────────────────────────────────────────────────────────────────────────────

def as_indian(q, *, intra=False, currency="INR", **line):
    """A real quote with its tax relabelled: IGST at the same rate, or half CGST and half SGST."""
    def comps(ql):
        out = []
        for c in ql.components:
            if not intra:
                out.append(("IN-IGST", c.rate_percent, c.tax_amount))
            else:
                half = (Decimal(str(c.tax_amount)) / 2).quantize(Decimal("0.01"))
                out += [("IN-CGST", c.rate_percent / 2, half), ("IN-SGST", c.rate_percent / 2, c.tax_amount - half)]
        return [SimpleNamespace(component_code=a, rate_percent=b, tax_amount=t, is_reverse_charge=False) for a, b, t in out]

    fields = ("line_number", "document_line_id", "product_id", "supply_category", "is_tax_inclusive", "quantity", "gross_unrounded",
              "line_discount_unrounded", "document_discount_unrounded", "taxable_base", "line_total")
    lines = [SimpleNamespace(**{**{f: getattr(ql, f) for f in fields}, "components": comps(ql), **line}) for ql in q.lines]
    assert q.lines, (q.status, q.issues)
    return SimpleNamespace(lines=lines, currency=currency, engine_kind=None, total_amount=q.total_amount, tax_amount=q.tax_amount,
                           supply_address={"subdivision_code": "IN-MH" if intra else "IN-KA"})


@pytest.fixture()
def ind(w, monkeypatch):                                                                # noqa: F811
    monkeypatch.setenv("TAX_CERT_ENFORCE_E_INVOICE", "off")                             # as in test_tax_india_einvoice.py
    rollout.invalidate()
    db, org = w["db"], w["org"].id
    inj = TaxJurisdiction(code="IN", name="India", level="country", country_code="IN", timezone="Asia/Kolkata")
    gst = TaxTypeDefinition(code="GST", name="GST")
    db.add_all([inj, gst])
    db.flush()
    TenantTaxService(db).create_registration(org, w["maker"].id, seller_entity_id=w["entity"].id, jurisdiction_id=inj.id,
                                             tax_type_id=gst.id, registration_number=SELLER, valid_from=date(2020, 1, 1))
    cust = buyer(w, verified=False, code="INV01")
    BuyerEvidenceService(db).add_tax_id(org, w["maker"].id, cust.id, value=BUYER, id_type="GSTIN", country_code="IN")
    ClassificationService(db).current(org, w["svc_product"].id).hsn_sac_code = "998314"
    cust.legal_name = "Example Buyer Private Limited"
    db.commit()
    w["cust"], w["svc"] = cust, EInvoiceService(db)
    w["n"] = 0
    yield w
    rollout.invalidate()


def go_indian(ind):
    """After the GB engine has made the quote: give both parties complete Indian details."""
    e = ind["entity"]
    e.country_code, e.subdivision_code, e.legal_name = "IN", "MH", "Example Seller Private Limited"
    e.primary_tax_id, e.primary_tax_id_type = SELLER, "GSTIN"
    e.address_line1, e.address_line2, e.city, e.postal_code = "12 Test Road", "Near the lake", "Mumbai", "400 001"
    ind["db"].commit()
    set_address(ind)


def set_address(ind, **changes):
    """Addresses are never edited: a new version replaces the current one, as in the app."""
    values = {**dict(country_code="IN", subdivision_code="KA", line1="34 Sample Street", city="Bengaluru", postal_code="560001"),
              **changes}
    BuyerEvidenceService(ind["db"]).record_address(ind["org"].id, ind["maker"].id, ind["cust"].id, role=AddressRole.BILLING, **values)
    ind["db"].commit()


def make(ind, lines=((1000, 1, False),), discount="0", number=None, **kw):
    ind["n"] += 1
    inv = draft(ind, [(ind["svc_product"], p, q, inc) for p, q, inc in lines], customer=ind["cust"], discount_pct=discount,
                number=number or f"ZB/26-27/{ind['n']:04d}")
    q = as_indian(quote(ind, inv), **kw)
    go_indian(ind)
    return inv, q


def on(ind):
    set_flag(ind["db"], ind["org"].id, FLAG, "on")


def refused(ind, inv, q):
    with pytest.raises(StatutoryRejected) as exc:
        ind["svc"].build_payload(ind["org"].id, inv, q)
    return exc.value


# ── the flag ─────────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_flag_is_off_by_default_and_no_environment_setting_turns_it_on(ind, monkeypatch):
    monkeypatch.setattr("app.config.settings.ROLE_ALIGNMENT_MODE", "enforce", raising=False)
    assert rollout.effective(ind["db"], FLAG, ind["org"].id) == ("off", "default")


def test_flag_off_the_payload_and_digest_are_exactly_the_earlier_ones(ind):
    inv, q = make(ind, number="ZB/26-27/0001", intra=True)
    before = ind["svc"].build_payload(ind["org"].id, inv, q)
    line = q.lines[0]
    half, desc = f"{line.components[0].tax_amount:.2f}", inv.items[0].description
    expected = {"Version": "1.1", "DocType": "INV", "DocNo": "ZB/26-27/0001", "DocDate": inv.issue_date.isoformat(),
                "FinancialYear": before["FinancialYear"], "SellerGstin": SELLER, "BuyerGstin": BUYER, "PlaceOfSupply": "27",
                "Currency": "INR",
                "Items": [{"SlNo": "1", "PrdDesc": desc, "HsnCd": "998314", "Qty": str(line.quantity), "AssAmt": "1000.00",
                           "CgstRt": str(line.components[0].rate_percent), "CgstAmt": half,
                           "SgstRt": str(line.components[1].rate_percent), "SgstAmt": half, "IgstRt": "0", "IgstAmt": "0.00",
                           "TotItemVal": f"{line.line_total:.2f}"}],
                "Totals": {"AssVal": "1000.00", "CgstVal": half, "SgstVal": half, "IgstVal": "0.00",
                           "TotInvVal": f"{line.line_total:.2f}"}}
    import hashlib
    expected["Digest"] = hashlib.sha256(json.dumps(expected, sort_keys=True, default=str).encode()).hexdigest()
    assert json.dumps(before) == json.dumps(expected)                                    # same keys, order, values and digest
    ind["entity"].address_line1 = None                                                   # the new checks do not apply
    set_flag(ind["db"], ind["org"].id, FLAG, "off")
    assert ind["svc"].build_payload(ind["org"].id, inv, q) == before


def test_the_flag_of_one_organization_does_not_change_another(ind):
    other = make_organization(ind["db"], code="OTHV12", name="Other")
    on(ind)
    assert ind["svc"].form_for(ind["org"].id) == "1.2" and ind["svc"].form_for(other.id) == "flat"


# ── the form ─────────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("intra", [True, False])
def test_the_complete_form_within_a_state_and_between_states(ind, intra):
    inv, q = make(ind, intra=intra)
    on(ind)
    p = ind["svc"].build_payload(ind["org"].id, inv, q)
    check_form(p)
    assert p["TranDtls"] == {"TaxSch": "GST", "SupTyp": "B2B"} and p["DocDtls"]["Dt"] == inv.issue_date.strftime("%d/%m/%Y")
    assert p["SellerDtls"] == {"Gstin": SELLER, "LglNm": "Example Seller Private Limited", "Addr1": "12 Test Road",
                               "Addr2": "Near the lake", "Loc": "Mumbai", "Pin": 400001, "Stcd": "27"}
    assert p["BuyerDtls"] == {"Gstin": BUYER, "LglNm": "Example Buyer Private Limited", "Pos": "27" if intra else "29",
                              "Addr1": "34 Sample Street", "Loc": "Bengaluru", "Pin": 560001, "Stcd": "29"}
    i = p["ItemList"][0]
    rate = sum(c.rate_percent for c in q.lines[0].components)
    assert Decimal(str(i["GstRt"])) == rate and i["IsServc"] == "Y" and i["UnitPrice"] == i["TotAmt"] == 1000
    assert (i["IgstAmt"] == 0) == intra and (i["CgstAmt"] == 0) == (not intra)
    assert Decimal(str(p["ValDtls"]["TotInvVal"])) == q.total_amount


@pytest.mark.parametrize("lines,discount", [
    (((1200, 1, True),), "0"), (((99.99, 3, True),), "0"), (((1000, 2, False),), "10"), (((33.33, 7, True), (250, 1, True)), "12.5"),
    (((0, 1, False), (100, 1, False)), "0"), (((100, 1, False),), "100"),
])
def test_discounts_and_prices_with_tax_included(ind, lines, discount):
    inv, q = make(ind, lines=lines, discount=discount)
    on(ind)
    p = ind["svc"].build_payload(ind["org"].id, inv, q)
    check_form(p)
    assert Decimal(str(p["ValDtls"]["TotInvVal"])) == q.total_amount
    assert Decimal(str(p["ValDtls"]["IgstVal"])) == q.tax_amount
    for i, (price, qty, inclusive) in zip(p["ItemList"], lines):
        ex_tax = Decimal(str(price)) / (1 + Decimal(str(i["GstRt"])) / 100 if inclusive else 1)
        assert abs(Decimal(str(i["UnitPrice"])) - ex_tax) <= Decimal("0.0005")
        assert abs(Decimal(str(i["TotAmt"])) - ex_tax * qty) <= Decimal("0.02")


# ── missing and wrong details ────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("who,field,value,message", [
    ("company", "legal_name", "", "add the legal name"), ("company", "address_line1", None, "add the address"),
    ("company", "city", " ", "add the town or city"), ("company", "postal_code", None, "add the PIN code"),
    ("company", "postal_code", "4000", "the PIN code must have 6 digits"), ("company", "subdivision_code", None, "add the state"),
    ("company", "subdivision_code", "KA", "first two digits of the GSTIN"), ("company", "city", "X" * 51, "3 to 50 characters"),
    ("company", "address_line1", 'The "Old" Mill', 'remove the " or \\'),
    ("customer", "line1", None, "add the address"), ("customer", "city", None, "add the town or city"),
    ("customer", "subdivision_code", None, "add the state"), ("customer", "subdivision_code", "MH", "first two digits of the GSTIN"),
    ("customer", "postal_code", "056001", "the PIN code must have 6 digits"), ("customer", "line1", "X" * 101, "1 to 100 characters"),
])
def test_a_missing_or_wrong_detail_is_refused_and_says_what_and_where(ind, who, field, value, message):
    inv, q = make(ind)
    on(ind)
    if who == "company":
        setattr(ind["entity"], field, value)
        ind["db"].commit()
    else:
        set_address(ind, **{field: value})
    exc = refused(ind, inv, q)
    assert exc.code == "EINVOICE_DETAILS_INCOMPLETE" and message in str(exc)
    here, elsewhere = ("your company's details", "the customer's details")[:: 1 if who == "company" else -1]
    assert here in str(exc) and elsewhere not in str(exc)


def test_everything_missing_is_listed_in_one_message_without_any_value(ind):
    inv, q = make(ind)
    on(ind)
    ind["entity"].postal_code = None
    ind["db"].commit()
    ind["db"].execute(sa.text("UPDATE customer_tax_addresses SET superseded_at = created_at"))    # the customer has no address at all
    ind["db"].commit()
    text = str(refused(ind, inv, q))
    assert "In your company's details: add the PIN code." in text
    assert "In the customer's details: add the address; add the town or city; add the state; adding the PIN code is recommended." in text
    assert SELLER not in text and BUYER not in text and "Example" not in text


def _page(ind, inv):
    from app.modules.billing.services.invoice_service import InvoiceService
    return InvoiceService(ind["db"]).tax_invoice_warning(inv)


def _obligation(ind):
    ob = ind["svc"].propose_obligation(ind["org"].id, ind["maker"].id, seller_entity_id=ind["entity"].id, document_types=["invoice"],
                                       effective_from=date(2020, 1, 1), turnover_evidence_ref="EV-1")
    ind["svc"].decide_obligation(ind["org"].id, ind["checker"].id, ob.id, approve=True)


def test_the_invoice_page_shows_the_list_before_sending(ind):
    inv, _ = make(ind)
    set_address(ind, postal_code=None)
    on(ind)
    assert _page(ind, inv) is None                                                       # no e-invoice needed
    _obligation(ind)
    assert _page(ind, inv) == ("This invoice needs an e-invoice. In the customer's details: adding the PIN code is recommended. "
                               "You can still issue it.")
    ind["entity"].postal_code = None
    ind["db"].commit()
    assert _page(ind, inv) == ("This invoice needs an e-invoice, but some details are missing or not accepted. In your company's details: "
                               "add the PIN code. In the customer's details: adding the PIN code is recommended. "
                               "It can't be issued until this is fixed.")
    set_flag(ind["db"], ind["org"].id, FLAG, "off")
    assert _page(ind, inv) is None                                                       # nothing changes with the flag off
    on(ind)
    ind["entity"].postal_code = "400001"
    ind["db"].commit()
    set_address(ind)
    assert _page(ind, inv) is None                                                       # complete
    set_address(ind, postal_code=None)
    inv.status = InvoiceStatus.SENT
    assert _page(ind, inv) is None                                                       # only before it is sent


def test_the_customers_pin_code_is_optional(ind):
    inv, q = make(ind)
    on(ind)
    set_address(ind, postal_code=None)
    p = ind["svc"].build_payload(ind["org"].id, inv, q)
    check_form(p)
    assert "Pin" not in p["BuyerDtls"]


@pytest.mark.parametrize("number", ["0001", "/A1", "THIS-NUMBER-IS-TOO-LONG"])
def test_a_number_the_portal_refuses_is_refused_here(ind, number):
    inv, q = make(ind, number=number)
    on(ind)
    assert refused(ind, inv, q).code == "DOC_NUMBER_INVALID"


# ── never sent as B2B ────────────────────────────────────────────────────────────────────────────────────────────

def test_sez_consumer_export_and_foreign_seller_are_never_sent_as_b2b(ind):
    inv, q = make(ind)
    on(ind)
    db, org = ind["db"], ind["org"].id
    set_address(ind, country_code="US", subdivision_code=None)
    assert refused(ind, inv, q).code == "BUYER_NOT_IN_INDIA"
    set_address(ind)
    ind["entity"].country_code = "GB"
    db.commit()
    assert refused(ind, inv, q).code == "SELLER_NOT_IN_INDIA"
    ind["entity"].country_code = "IN"
    india_evidence.record(db, org, None, india_evidence.SEZ_FLAG, customer_id=ind["cust"].id, buyer_status="YES")
    db.commit()
    assert refused(ind, inv, q).code == "SEZ_UNSUPPORTED"
    india_evidence.record(db, org, None, india_evidence.SEZ_FLAG, customer_id=ind["cust"].id, buyer_status="NO")
    db.commit()
    check_form(ind["svc"].build_payload(org, inv, q))
    db.execute(sa.text("UPDATE customer_tax_ids SET superseded_at = :d WHERE customer_id = :c"),
               {"d": "2026-01-01 00:00:00", "c": ind["cust"].id})
    db.commit()
    assert refused(ind, inv, q).code == "BUYER_GSTIN_MISSING"
    set_flag(db, org, "india_einvoice_exports", "on")
    set_address(ind, country_code="US", subdivision_code=None)
    assert refused(ind, inv, q).code == "EXPORT_FIELD_NEEDS_SOURCE"


def test_goods_reverse_charge_wrong_tax_type_currency_and_text_are_refused(ind):
    inv, q = make(ind)
    on(ind)
    line = q.lines[0]
    line.supply_category = "goods"
    assert refused(ind, inv, q).code == "GOODS_UNSUPPORTED"
    line.supply_category = "digital"
    line.components[0].is_reverse_charge = True
    assert refused(ind, inv, q).code == "REVERSE_CHARGE_UNSUPPORTED"
    line.components[0].is_reverse_charge = False
    line.components[0].component_code = "GB-VAT"
    assert refused(ind, inv, q).code == "COMPONENT_NOT_GST"
    line.components[0].component_code = "IN-CGST"                                         # CGST on a sale to another state
    assert refused(ind, inv, q).code == "TAX_STATES_MISMATCH"
    line.components[0].component_code = "IN-IGST"
    line.taxable_base = Decimal("-1")
    assert refused(ind, inv, q).code == "LINE_AMOUNT_NEGATIVE"
    line.taxable_base = Decimal("1000")
    q.currency = "USD"
    assert refused(ind, inv, q).code == "CURRENCY_NOT_INR"
    q.currency = "INR"
    inv.items[0].description = 'A 15" screen setup'
    ind["db"].commit()
    exc = refused(ind, inv, q)
    assert exc.code == "LINE_DESCRIPTION_INVALID" and "line 1" in str(exc)
    ClassificationService(ind["db"]).current(ind["org"].id, ind["svc_product"].id).hsn_sac_code = "9983"
    ind["db"].commit()
    assert refused(ind, inv, q).code == "SAC_INVALID"


def test_another_organization_cannot_build_the_form(ind):
    inv, q = make(ind)
    other = make_organization(ind["db"], code="OTHINV", name="Other")
    set_flag(ind["db"], other.id, FLAG, "on")
    with pytest.raises(StatutoryRejected):
        ind["svc"].build_payload(other.id, inv, q)
    with pytest.raises(StatutoryRejected) as exc:                                         # even past the GSTIN checks
        einvoice_inv01.build(ind["db"], other.id, inv, q, document_type="invoice", version="1.2", seller_gstin=SELLER,
                             buyer_gstin=BUYER, pos="29", sac_for_line=lambda ql: "998314")
    assert exc.value.code == "EINVOICE_PARTY_MISSING"


# ── the version ──────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_version_is_a_setting(ind, monkeypatch):
    from app.modules.tax.einvoice_service import _digest

    inv, q = make(ind)
    on(ind)
    seen = {}
    for v in ("1.1", "1.2"):
        monkeypatch.setattr(settings, "INDIA_EINVOICE_SCHEMA_VERSION", v)
        p = ind["svc"].build_payload(ind["org"].id, inv, q)
        assert p["Version"] == v
        seen[v] = p
    assert _digest(seen["1.1"]) != _digest(seen["1.2"])
    assert {k: x for k, x in seen["1.1"].items() if k != "Version"} == {k: x for k, x in seen["1.2"].items() if k != "Version"}
    for bad in ("", "1.3", "2"):
        monkeypatch.setattr(settings, "INDIA_EINVOICE_SCHEMA_VERSION", bad)
        assert refused(ind, inv, q).code == "EINVOICE_VERSION_INVALID"


# ── registration ─────────────────────────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def fake():
    gateway = FakeIrpGateway()
    irp_contract.register_gateway(gateway)
    yield gateway
    irp_contract.register_gateway(None)


def register(ind, inv, q):
    return ind["svc"].register(ind["org"].id, None, inv, q)


def test_the_form_is_stored_encrypted_exactly_as_sent(ind, fake, monkeypatch):
    inv, q = make(ind)
    on(ind)
    sent = []
    real = fake.generate_irn
    monkeypatch.setattr(fake, "generate_irn", lambda p: (sent.append(p), real(p))[1])
    rec = register(ind, inv, q)
    assert rec.state == EInvoiceState.REGISTERED
    assert rec.irn == expected_irn(SELLER, rec.financial_year, "INV", inv.invoice_number.upper())
    raw = ind["db"].execute(sa.text("SELECT payload_json FROM einvoice_records")).scalar()
    assert raw.startswith("enc:v1:") and "Example" not in raw
    ind["db"].expire_all()
    assert ind["svc"].record_for(ind["org"].id, "invoice", inv.id).payload_json == sent[0] == \
        ind["svc"].build_payload(ind["org"].id, inv, q)
    check_form(sent[0])


def test_nothing_is_stored_or_sent_when_a_detail_is_missing(ind, fake):
    inv, q = make(ind)
    on(ind)
    ind["entity"].postal_code = None
    ind["db"].commit()
    with pytest.raises(StatutoryRejected):
        register(ind, inv, q)
    assert fake.calls == [] and ind["svc"].record_for(ind["org"].id, "invoice", inv.id) is None
    ind["entity"].postal_code = "400001"
    ind["db"].commit()
    assert register(ind, inv, q).state == EInvoiceState.REGISTERED                         # fixed, then it goes through


@pytest.mark.parametrize("start,switch", [("off", "on"), ("on", "off"), ("on", "version")])
@pytest.mark.parametrize("arrived", [True, False])
def test_sent_before_a_switch_it_is_looked_up_first_and_never_rebuilt(ind, fake, monkeypatch, start, switch, arrived):
    inv, q = make(ind)
    set_flag(ind["db"], ind["org"].id, FLAG, start)
    fake.mode = "timeout_before"
    real_lookup = fake.get_irn_by_document
    if arrived:                                                     # it was registered, but no answer reached us at all
        fake.mode = "timeout_after_accept"
        monkeypatch.setattr(fake, "get_irn_by_document", lambda *a: (_ for _ in ()).throw(irp_contract.IrpAmbiguous("down", "IRP_DOWN")))
    with pytest.raises(StatutoryPending):
        register(ind, inv, q)
    monkeypatch.setattr(fake, "get_irn_by_document", real_lookup)
    rec = ind["svc"].record_for(ind["org"].id, "invoice", inv.id)
    stored, digest = rec.payload_json, rec.payload_digest
    if switch == "version":
        monkeypatch.setattr(settings, "INDIA_EINVOICE_SCHEMA_VERSION", "1.1")
    else:
        set_flag(ind["db"], ind["org"].id, FLAG, switch)

    fake.mode, fake.calls = "lookup_down", []
    with pytest.raises(StatutoryPending):
        register(ind, inv, q)
    assert [c[0] for c in fake.calls] == ["lookup"]                 # still unknown: nothing is sent
    fake.mode, fake.calls = "accept", []
    rec = register(ind, inv, q)
    assert rec.state == EInvoiceState.REGISTERED and rec.payload_json == stored and rec.payload_digest == digest
    # sent again only when the authority says it does not have it, as before this change, and then unchanged
    assert [c[0] for c in fake.calls] == (["lookup"] if arrived else ["lookup", "generate"])


def test_a_rejected_invoice_is_rebuilt_in_the_new_form(ind, fake):
    inv, q = make(ind)
    fake.mode = "reject_hsn"
    with pytest.raises(StatutoryRejected):
        register(ind, inv, q)
    on(ind)
    fake.mode = "accept"
    check_form(register(ind, inv, q).payload_json)


def test_finalizing_issues_the_invoice_with_the_complete_form(ind, fake, monkeypatch):
    """The whole path: finalize, build, register, issue. Only the tax labels are Indian; the GB engine did the sums."""
    svc = EInvoiceService(ind["db"])
    ob = svc.propose_obligation(ind["org"].id, ind["maker"].id, seller_entity_id=ind["entity"].id, effective_from=date(2020, 1, 1),
                                document_types=["invoice"], turnover_evidence_ref="EV-1")
    svc.decide_obligation(ind["org"].id, ind["checker"].id, ob.id, approve=True)
    inv = draft(ind, [(ind["svc_product"], 100, 3, False)], customer=ind["cust"], number="ZB/26-27/0900")
    quote(ind, inv)
    on(ind)
    real = EInvoiceService.build_payload

    def indian(self, org, invoice, q, document_type="invoice", form=None):
        with self.db.no_autoflush:
            saved = [(o, k, getattr(o, k)) for o, ks in ((ind["entity"], ("country_code", "subdivision_code", "legal_name",
                     "address_line1", "address_line2", "city", "postal_code")),) for k in ks]
        go_indian(ind)
        try:
            return real(self, org, invoice, as_indian(q), document_type, form)
        finally:
            for o, k, v in saved:
                setattr(o, k, v)
            self.db.commit()
            set_address(ind, country_code="GB", subdivision_code="ENG", postal_code="SW1A 1AA")

    monkeypatch.setattr(EInvoiceService, "build_payload", indian)
    assert finalize(ind, inv).status == InvoiceStatus.SENT
    rec = svc.record_for(ind["org"].id, "invoice", inv.id)
    assert rec.state == EInvoiceState.REGISTERED and rec.doc_number == "ZB/26-27/0900"
    check_form(rec.payload_json)




def test_the_invoice_page_opens_when_a_gstin_is_wrong(ind):
    inv, _ = make(ind)
    on(ind)
    _obligation(ind)
    ind["db"].execute(sa.text("UPDATE entity_tax_registrations SET valid_to = '2020-02-01'"))
    ind["db"].commit()
    assert _page(ind, inv) == ("The GSTIN of the company that issues this invoice is not the one in its approved GST registration for "
                               "the tax date. Correct the company's GSTIN, or its registration, before issuing. It can't be issued "
                               "until this is fixed.")
