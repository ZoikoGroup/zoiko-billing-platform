"""Item 0 (28 Dec 2026): a Sent invoice printed "DRAFT".

The email that issues a draft builds its PDF before the invoice is stored as SENT (a failed delivery must leave the draft
untouched), so the attachment was drawn with the draft's status. The attachment is now the issued copy; the stored
status still changes only after delivery. A golden check of the same UK invoice: every copy names the seller entity."""
import io

import pytest
from pypdf import PdfReader

from app.core.exceptions import BadRequestException
from app.modules.billing.models import InvoiceStatus, InvoiceStatusHistory
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.tax.auto_quote import ensure_current_quote
from app.modules.tax.router import governed_invoice_pdf
from tests.test_tax_phase3b_packs import UkVatDomesticServices, build_world, draft, govern, publish_pack

pytestmark = pytest.mark.usefixtures("fixed_fx_rate")

MARKS = ("DRAFT", "PAID", "VOID", "COPY")


@pytest.fixture()
def uk(db_session, monkeypatch):
    w = build_world(db_session, org_code="WMUK")
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    cfg = BillingConfigurationService(db_session)
    cfg.get_configuration(w["org"].id)
    cfg.update_configuration(w["org"].id, w["maker"].id, company_name="Parent Org India")
    w["uk"].legal_name = "Brightwater UK Ltd"
    w["uk"].address_line1, w["uk"].city, w["uk"].postal_code = "1 Test Street", "London", "EC1A 1AA"
    w["uk"].primary_tax_id_type, w["uk"].primary_tax_id = "VAT", "GB123456789"
    db_session.commit()
    w["mails"] = []
    monkeypatch.setattr("app.services.email_service.send_invoice_email", lambda **kw: w["mails"].append(kw) or w.get("ok", True))
    return w


def _draft(w):
    inv = draft(w, [(w["svc"], 100, 1)])
    ensure_current_quote(w["db"], w["org"].id, w["maker"].id, inv.id)        # as the form does after a save
    return inv


def _text(pdf):
    return "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


def _marks(pdf):
    lines = {ln.strip() for ln in _text(pdf).splitlines()}
    return [m for m in MARKS if m in lines]


def _download(w, inv):
    return governed_invoice_pdf(inv.id, db=w["db"], organization_id=w["org"].id).body


def _send(w, inv):
    from app.modules.billing.services.invoice_service import InvoiceService

    InvoiceService(w["db"]).send_invoice_via_email(inv.id, w["org"].id, w["maker"].id)
    w["db"].refresh(inv)
    return w["mails"][-1]


def _watermark(w, text):
    BillingConfigurationService(w["db"]).update_configuration(w["org"].id, w["maker"].id, invoice_watermark=text)


def test_draft_prints_draft_and_the_sent_copies_print_nothing(uk):
    inv = _draft(uk)
    assert _marks(_download(uk, inv)) == ["DRAFT"]
    mail = _send(uk, inv)
    assert inv.status == InvoiceStatus.SENT
    assert _marks(mail["pdf_bytes"]) == []                                   # was DRAFT
    assert _marks(_download(uk, inv)) == []
    history = uk["db"].query(InvoiceStatusHistory).filter_by(invoice_id=inv.id).all()
    assert [getattr(h.to_status, "value", h.to_status) for h in history] == ["sent"]
    assert _marks(_send(uk, inv)["pdf_bytes"]) == []                         # sent again


def test_a_failed_email_leaves_a_draft(uk):
    inv = _draft(uk)
    uk["ok"] = False
    with pytest.raises(BadRequestException):
        _send(uk, inv)
    uk["db"].refresh(inv)
    assert inv.status == InvoiceStatus.DRAFT and _marks(_download(uk, inv)) == ["DRAFT"]


@pytest.mark.parametrize("status,mark", [(InvoiceStatus.PAID, ["PAID"]), (InvoiceStatus.CANCELLED, ["VOID"])])
def test_paid_and_void_on_download(uk, status, mark):
    inv = _draft(uk)
    _send(uk, inv)
    inv.status = status
    uk["db"].flush()
    assert _marks(_download(uk, inv)) == mark


def test_a_typed_watermark_prints_on_every_copy(uk):
    _watermark(uk, "COPY")
    inv = _draft(uk)
    assert _marks(_download(uk, inv)) == ["COPY"]
    assert _marks(_send(uk, inv)["pdf_bytes"]) == ["COPY"]
    for status in (InvoiceStatus.SENT, InvoiceStatus.PAID, InvoiceStatus.CANCELLED):
        inv.status = status
        uk["db"].flush()
        assert _marks(_download(uk, inv)) == ["COPY"]


@pytest.mark.parametrize("typed", ["", "   ", None])
def test_an_empty_watermark_is_stored_as_none(uk, typed):
    _watermark(uk, "COPY")
    _watermark(uk, typed)
    assert BillingConfigurationService(uk["db"]).get_configuration(uk["org"].id).invoice_watermark is None


def test_draft_behaviour_never_becomes_the_watermark(uk):
    BillingConfigurationService(uk["db"]).update_configuration(uk["org"].id, uk["maker"].id, draft_behaviour="save_as_draft")
    assert BillingConfigurationService(uk["db"]).get_configuration(uk["org"].id).invoice_watermark is None


def test_golden_uk_copies_name_the_seller_entity_never_the_organization(uk):
    inv = _draft(uk)
    mail = _send(uk, inv)
    assert mail["issuer"]["company_name"] == "Brightwater UK Ltd"
    assert "Parent Org India" not in str(mail["issuer"])
    for pdf in (mail["pdf_bytes"], _download(uk, inv)):
        text = _text(pdf)
        assert "Brightwater UK Ltd" in text and "1 Test Street" in text and "EC1A 1AA" in text
        assert "GB123456789" in text and "120.00" in text and "Parent Org India" not in text
