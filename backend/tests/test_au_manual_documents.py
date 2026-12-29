"""Tax Lead request C2 (28 Dec 2026): what changed on the documents of an Australian company that types its own tax.

`before.json` was captured on main f7ee9a9f, before Australia had its own layout; `after.json` on the code that followed.
docs/tax-implementation/AU_MANUAL_DOCUMENTS_BEFORE_AFTER.md lists every difference. All data is synthetic.
To capture again: AU_MANUAL_CAPTURE=<file> pytest tests/test_au_manual_documents.py -k capture"""
import json
import os
import re
from datetime import date, datetime
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.modules.billing.services.pdf_service import (
    generate_credit_note_pdf, generate_invoice_pdf, generate_quote_pdf,
)
from tests import test_uk_vat_documents as uk_docs
from tests.conftest import make_quotation, make_quotation_item

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "au_manual_documents"
SELLER = dict(company_name="Kangaroo Apps Pty Ltd", country="Australia", address_line1="1 George St", city="Sydney",
              postal_code="2000", document_prefs_applied=True, tax_label="GST", tax_id_label="ABN")
CASES = {"GST": ("51824753556", "10"), "NO_ABN": (None, "10"), "NO_GST": ("51824753556", "0")}


def texts(db, monkeypatch) -> dict:
    monkeypatch.setattr(uk_docs, "NON_UK", {k: dict(
        config=dict(SELLER, tax_number=abn), currency="AUD", rate=rate,
        customer=dict(billing_address="2 Collins St, Melbourne", billing_country="Australia", tax_id="53004085616"))
        for k, (abn, rate) in CASES.items()})
    out = {}
    for key, (_abn, rate) in CASES.items():
        w = uk_docs._non_uk_world(db, key)
        inv, gst = w["invoice"], D(rate)
        out[f"{key}:invoice"] = uk_docs._text(generate_invoice_pdf(inv, w["customer"], w["items"], w["config"], db))
        note = SimpleNamespace(
            id=900000 + inv.id, organization_id=w["org"].id, invoice_id=inv.id, currency="AUD",
            credit_note_type="adjustment", status="issued", issue_date=date(2026, 11, 20), reason="Goodwill",
            subtotal=D("100.00"), tax_amount=gst, discount_amount=D("0.00"), total_amount=100 + gst,
            credit_note_number=f"CN-{key}", seller_entity_id=None)
        out[f"{key}:credit_note"] = uk_docs._text(
            generate_credit_note_pdf(note, w["customer"], w["config"], db=db)).replace(      # one row since item 100
                f"Against invoice\n{inv.invoice_number} dated {uk_docs._long(inv.issue_date)}",
                f"Original invoice\n{inv.invoice_number}\nOriginal invoice date\n{uk_docs._long(inv.issue_date)}").replace(
                f"{inv.invoice_number} dated {uk_docs._long(inv.issue_date)}", "#<invoice id>")     # number and date since item 100
        q = make_quotation(db, w["org"].id, w["customer"].id, currency="AUD", quote_number=f"QUO-{key}")
        q.issue_date, q.valid_until, q.created_at = date(2026, 11, 2), date(2026, 12, 2), datetime(2026, 12, 23, 12)
        q.subtotal, q.tax_amount, q.total_amount = D("1000"), gst * 10, 1000 + gst * 10
        item = make_quotation_item(db, w["org"].id, q.id, description="Consulting services", unit_price="1000.00",
                                   total_amount=str(1000 + gst * 10))
        item.tax_percentage, item.tax_amount = gst, gst * 10
        db.commit()
        out[f"{key}:quote"] = uk_docs._text(generate_quote_pdf(q, w["customer"], [item], w["config"], db))
    return out


@pytest.mark.skipif(not os.environ.get("AU_MANUAL_CAPTURE"), reason="only when capturing")
def test_capture(db_session, monkeypatch):
    Path(os.environ["AU_MANUAL_CAPTURE"]).write_text(
        json.dumps(texts(db_session, monkeypatch), indent=1, ensure_ascii=False, sort_keys=True), encoding="utf-8")


def _saved(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_manual_australian_documents_match_the_recorded_after_text(db_session, monkeypatch):
    now, after = texts(db_session, monkeypatch), _saved("after.json")
    assert set(now) == set(after)
    for key in sorted(after):
        assert now[key] == after[key], key


def test_only_companies_with_an_abn_that_charge_gst_see_a_change_and_no_amount_changes():
    before, after = _saved("before.json"), _saved("after.json")
    changed = {k for k in before if before[k] != after[k]}
    assert changed == {"GST:invoice", "GST:credit_note", "GST:quote"}
    for key in changed:                                          # the same set of money amounts, before and after
        amounts = [set(re.findall(r"\d[\d,]*\.\d\d", t[key])) for t in (before, after)]
        assert amounts[0] - {"0.00"} == amounts[1] - {"0.00"}, key
