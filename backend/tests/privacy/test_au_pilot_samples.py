"""The sample documents of the Australian pilot evidence pack (docs/tax/au_pilot_evidence/SAMPLES.md).

Runs only when AU_PILOT_SAMPLES_DIR is set: it writes the PDFs there and SAMPLES.md (hashes and text) next to that folder.
The PDFs are never committed. Same made-up company, people and database as test_au_pilot_evidence."""
import hashlib
import os
import platform
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.modules.tax.quote_models import TaxQuote
from tests.privacy.test_au_pilot_evidence import (  # noqa: F401  (fixtures)
    IS_PG, T, Invoice, _credit, au, customer, db_session, debit, invoice, ok, pay, sent, template)
from tests.privacy.test_uk_vat_full_check import pdf_text

OUT = os.environ.get("AU_PILOT_SAMPLES_DIR", "").strip()
pytestmark = [pytest.mark.skipif(not (IS_PG and OUT), reason="set AU_PILOT_SAMPLES_DIR and a local PostgreSQL"),
              pytest.mark.usefixtures("fixed_fx_rate")]


def _pdf(w, kind, doc_id):
    r = w.as_("finance").get(f"{T}/{kind}/{doc_id}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
    return r.content


def test_write_the_samples(au):  # noqa: F811
    folder = Path(OUT)
    folder.mkdir(parents=True, exist_ok=True)
    business = customer(au, "Melbourne Buyer Pty Ltd", tax_id="51824753556")
    person = customer(au, "Sam Sample", customer_type="individual", region="QLD", city="Brisbane", postal="4000")
    saas, setup = ("SaaS", "100.00", "1"), ("Setup fee", "50.00", "1")
    b2b, b2c = sent(au, business, [saas]), sent(au, person, [saas])
    services, mixed = sent(au, business, [setup]), sent(au, business, [saas, setup])
    files = [(name, title, _pdf(au, "invoices", i), i) for name, title, i in (
        ("01_au_b2b_saas_tax_invoice", "Business customer with an ABN, SaaS (DIG-STD)", b2b),
        ("02_au_b2c_saas_tax_invoice", "Private person, SaaS (DIG-STD)", b2c),
        ("03_au_services_tax_invoice", "Business customer, setup fee (SVC-STD)", services),
        ("04_au_mixed_tax_invoice", "SaaS and setup fee on one invoice", mixed))]
    full, part = _credit(au, b2c, "1"), _credit(au, mixed, "0.5")
    extra = debit(au, services, "20.00")
    for name, title, kind, note_id, inv in (
            ("05_full_adjustment_note_credit", "Full credit of sample 02", "credit-notes", full["credit_note_id"], b2c),
            ("06_partial_adjustment_note_credit", "Half of sample 04 credited", "credit-notes", part["credit_note_id"], mixed),
            ("07_adjustment_note_debit", "A$20.00 more on sample 03", "debit-notes", extra["id"], services)):
        files.append((name, title, _pdf(au, kind, note_id), inv))
    pay(au, business, b2b, "110.00")
    files.append(("08_paid_tax_invoice", "Sample 01 after payment in full", _pdf(au, "invoices", b2b), b2b))

    rows, texts = [], []
    for name, title, content, inv_id in files:
        (folder / f"{name}.pdf").write_bytes(content)
        quote = au.db.get(TaxQuote, au.db.get(Invoice, inv_id).tax_quote_id)
        rows.append(f"| {name}.pdf | {title} | {invoice(au, inv_id)['invoice_number']} | {quote.id} | "
                    f"`{hashlib.sha256(content).hexdigest()}` |")
        texts.append(f"### {name}.pdf\n\n{title}.\n\n```text\n{pdf_text(content).strip()}\n```\n")
    text = "\n".join([
        "# Sample documents", "",
        "Made by `backend/tests/privacy/test_au_pilot_samples.py` through the real endpoints. The companies, people and",
        "sales are made up. The seller's ABN is made up; the buyer's is the worked example on the ABR's own page (AU-09).",
        "The PDFs are not in the repository; they are written to `docs/tax/au_pilot_evidence/samples/`, which is git-ignored.", "",
        f"- Made: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
        f"- Build (last commit when made): `{os.environ.get('AU_PILOT_BUILD', 'not recorded')}`",
        f"- Environment: local, PostgreSQL, Python {platform.python_version()}, {platform.system()}",
        "- Test data: the `au` fixture of `backend/tests/privacy/test_au_pilot_evidence.py`",
        f"- Rule pack code hash on every invoice below: `{quote.rule_pack_code_hash}`", "",
        "A PDF holds its creation time, so making the samples again gives other hashes and the same text. A hash identifies",
        "one file only: use it to check that a file somebody sends you is the one described here.", "",
        "| File | What it is | Invoice | Tax calculation | SHA-256 |", "|---|---|---|---|---|", *rows, "",
        "## Text of each document", "", "Taken from the PDF.", "", *texts])
    (folder.parent / "SAMPLES.md").write_text(text, encoding="utf-8", newline="\n")
