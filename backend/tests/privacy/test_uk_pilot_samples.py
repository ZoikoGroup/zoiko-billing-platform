"""The sample documents of the UK pilot evidence pack (docs/tax/uk_pilot_evidence/SAMPLES.md).

Runs only when UK_PILOT_SAMPLES_DIR is set: it writes the PDFs there and SAMPLES.md (hashes and text) next to that folder.
The PDFs are never committed. Same made-up company, people and database as test_uk_vat_full_check."""
import hashlib
import os
import platform
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.modules.tax.quote_models import TaxQuote
from tests.privacy.test_uk_vat_full_check import (  # noqa: F401  (fixtures)
    CN, IS_PG, T, Invoice, _credit, customer, db_session, invoice, ok, pay, pdf_text, sent, template, uk, x)

OUT = os.environ.get("UK_PILOT_SAMPLES_DIR", "").strip()
pytestmark = [pytest.mark.skipif(not (IS_PG and OUT), reason="set UK_PILOT_SAMPLES_DIR and a local PostgreSQL"),
              pytest.mark.usefixtures("fixed_fx_rate")]


def _pdf(w, kind, doc_id):
    r = w.as_("finance").get(f"{T}/{kind}/{doc_id}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
    return r.content


def test_write_the_samples(uk):
    folder = Path(OUT)
    folder.mkdir(parents=True, exist_ok=True)
    business = customer(uk, "Leeds Buyer Ltd", vat_number="GB987654321")
    person = customer(uk, "Sam Sample", customer_type="individual", billing_address="7 Sample Lane, Leeds, LS1 1AA")
    saas, setup = ("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")
    b2b = sent(uk, business, [saas])
    b2c = sent(uk, person, [saas])
    services = sent(uk, business, [setup])
    mixed = sent(uk, business, [saas, setup])
    docs = [("01_uk_b2b_saas_invoice", "UK business customer, SaaS (DIG-STD)", "invoices", b2b),
            ("02_uk_b2c_saas_invoice", "Private person, SaaS (DIG-STD)", "invoices", b2c),
            ("03_uk_b2b_services_invoice", "UK business customer, setup fee (SVC-STD)", "invoices", services),
            ("04_uk_mixed_invoice", "SaaS and setup fee on one invoice", "invoices", mixed)]
    files = [(name, title, _pdf(uk, kind, i), i) for name, title, kind, i in docs]
    full, part = _credit(uk, b2c, "1"), _credit(uk, mixed, "0.5")
    for name, title, note, inv in (("05_full_credit_note", "Full credit of sample 02", full, b2c),
                                   ("06_partial_credit_note", "Half of sample 04 credited", part, mixed)):
        files.append((name, title, _pdf(uk, "credit-notes", note["credit_note_id"]), inv))
    pay(uk, business, b2b, "120.00")
    receipt = uk.mails[-1]
    files.append(("07_paid_invoice", "Sample 01 after payment in full", _pdf(uk, "invoices", b2b), b2b))

    rows, texts = [], []
    for name, title, content, inv_id in files:
        (folder / f"{name}.pdf").write_bytes(content)
        inv = uk.db.get(Invoice, inv_id)
        quote = uk.db.get(TaxQuote, inv.tax_quote_id)
        rows.append(f"| {name}.pdf | {title} | {invoice(uk, inv_id)['invoice_number']} | {quote.id} | "
                    f"`{hashlib.sha256(content).hexdigest()}` |")
        texts.append(f"### {name}.pdf\n\n{title}.\n\n```text\n{pdf_text(content).strip()}\n```\n")
    head = os.environ.get("UK_PILOT_BUILD", "not recorded")
    text = "\n".join([
        "# Sample documents", "",
        "Made by `backend/tests/privacy/test_uk_pilot_samples.py` through the real endpoints. Everything in them is made up.",
        "The PDFs are not in the repository; they are written to `docs/tax/uk_pilot_evidence/samples/`, which is git-ignored.", "",
        f"- Made: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
        f"- Build (last commit when made): `{head}`",
        f"- Environment: local, PostgreSQL, Python {platform.python_version()}, {platform.system()}",
        "- Test data: the `uk` fixture of `backend/tests/privacy/test_uk_vat_full_check.py`",
        f"- Rule pack code hash on every invoice below: `{quote.rule_pack_code_hash}`", "",
        "A PDF holds its creation time, so making the samples again gives other hashes and the same text. A hash identifies",
        "one file only: use it to check that a file somebody sends you is the one described here.", "",
        "| File | What it is | Invoice | Tax calculation | SHA-256 |", "|---|---|---|---|---|", *rows, "",
        "There is no receipt PDF in the app. Proof of payment is the receipt email plus the invoice, which then shows PAID.", "",
        "## Text of each document", "", "Taken from the PDF. `GBP ` is shown as `£`.", "", *texts,
        "### Payment receipt email for sample 07", "", f"Subject: {receipt.subject}", "", "```text", receipt.text.strip("\ufeff "), "```", ""])
    (folder.parent / "SAMPLES.md").write_text(text, encoding="utf-8", newline="\n")
