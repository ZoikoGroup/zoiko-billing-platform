"""Item 275: the seller's address prints each part once, on PDFs and in emails; documents issued before the change stay as they were."""
from datetime import date, datetime
from types import SimpleNamespace as NS

import pytest

from app.modules.billing.services import printed_address as pa
from app.modules.billing.services.issuing_company import _IssuerConfig, issuer_branding, issuing_config
from app.modules.billing.services.pdf_service import generate_credit_note_pdf, generate_invoice_pdf
from tests.test_au_b5_digital_pack import issued, v3, w  # noqa: F401
from tests.test_uk_vat_documents import _text

SAID_TWICE = ("1 George Street, Sydney,", None, "sydney", "NSW", "2000")


@pytest.mark.parametrize("typed,line1,line2,city", [
    (SAID_TWICE, "1 George Street", None, "sydney"),
    (("1 George Street, Sydney NSW 2000, Australia", None, "Sydney", "NSW", "2000"), "1 George Street", None, "Sydney"),
    (("Level 3", "120 Collins Street,, Melbourne", "Melbourne", "VIC", "3000"), "Level 3", "120 Collins Street", "Melbourne"),
    (("10 Fleet Street", "London", "London", None, "EC4Y 1AA"), "10 Fleet Street", None, "London"),
    (("12 London Road", None, "London", None, "N1 1AA"), "12 London Road", None, "London"),
    (("Sydney", None, "Sydney", "NSW", "2000"), "Sydney", None, "Sydney"),                        # the street line never disappears
    (("1 King St", None, None, None, None), "1 King St", None, None)])
def test_275_each_part_once(typed, line1, line2, city):
    out = pa.tidy(*typed, "Australia")
    assert (out["address_line1"], out["address_line2"], out["city"]) == (line1, line2, city)


def test_275_one_line_for_emails():
    assert pa.one_line(*SAID_TWICE, "Australia") == "1 George Street, sydney, NSW, 2000, Australia"


@pytest.mark.parametrize("document,tidied", [
    (NS(status=NS(value="sent"), created_at=datetime(2026, 12, 1), issue_date=date(2026, 12, 1)), False),
    (NS(status=NS(value="paid"), created_at=datetime(2026, 12, 1), issue_date=None), False),
    (NS(status=NS(value="draft"), created_at=datetime(2026, 12, 1), issue_date=date(2026, 12, 1)), True),
    (NS(status=NS(value="sent"), created_at=pa.TIDY_FROM, issue_date=date(2026, 12, 1)), True), (None, True)])
def test_275_only_new_documents(document, tidied):
    assert pa.applies_to(document) is tidied


def _type_it_twice(v3):  # noqa: F811
    v3["au"].address_line1, v3["au"].city = "1 George Street, Sydney,", "sydney"
    v3["db"].commit()


def test_275_the_invoice_the_adjustment_note_and_the_email(v3, issued, monkeypatch):  # noqa: F811
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.tax.governed_credit_service import GovernedCreditService

    db, org = v3["db"], v3["org"].id
    monkeypatch.setattr("app.config.settings.ISSUED_DOCUMENTS_READ_LIVE", True)     # the address is typed after the issue (item 358)
    monkeypatch.setattr(pa, "TIDY_FROM", date(2026, 1, 1))              # so that a document made today is a new one
    _type_it_twice(v3)
    cfg = BillingConfigurationService(db).get_configuration(org)
    note = GovernedCreditService(db).create(org, v3["maker"].id, issued.id, reason="Price corrected",
                                            lines=[{"invoice_item_id": i.id, "fraction": "1"} for i in issued.items])
    draw = {"invoice": lambda: generate_invoice_pdf(issued, v3["sydney"], issued.items, cfg, db),
            "note": lambda: generate_credit_note_pdf(note, v3["sydney"], cfg, db=db)}
    for name, pdf in draw.items():
        t = " ".join(_text(pdf()).split())
        assert "1 George Street" in t and "sydney, NSW, 2000" in t and "Street, Sydney" not in t and ",," not in t, name
    mail = issuer_branding(db, org, issued)
    assert ",," not in mail["issuer_line"] and mail["billing_address"].lower().count("sydney") == 1

    monkeypatch.setattr(pa, "TIDY_FROM", date(2099, 1, 1))              # both documents are now older than the change
    issued.status = "sent"
    for name, pdf in draw.items():
        if str(getattr(note.status, "value", note.status)).lower() == "draft" and name == "note":
            continue
        assert "1 George Street, Sydney," in " ".join(_text(pdf()).split()), name


def test_275_billing_settings_are_tidied_too():
    cfg = NS(organization_id=None, address_line1="5 High St, Leeds", address_line2="Leeds", city="Leeds", state=None, postal_code="LS1 1AA",
             country="United Kingdom", company_name="A")
    out = issuing_config(None, None, cfg)
    assert isinstance(out, _IssuerConfig) and (out.address_line1, out.address_line2, out.company_name) == ("5 High St", None, "A")
    cfg.address_line1, cfg.address_line2 = "5 High St", None
    assert issuing_config(None, None, cfg) is cfg                            # nothing to tidy: the settings themselves
