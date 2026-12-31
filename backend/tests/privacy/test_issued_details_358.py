"""Item 358 (31 Dec 2026): an issued invoice, credit note or debit note keeps the seller's and the customer's details and the logo it
was issued with. The world is the one of test_uk_vat_full_check: PostgreSQL with the real migrations, people acting through the API.
Australia has its own file (test_issued_details_358_au.py)."""
import hashlib
import io
import threading

import pytest
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.config import settings
from app.modules.billing.document_snapshot_models import DocumentIssuerSnapshot, DocumentLogoFile
from app.modules.billing.models import BillingConfiguration, BillingCustomer, Invoice, InvoiceStatus
from app.modules.billing.services import issued_details, logo_service
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.organizations.models import Organization
from app.modules.tax.models import CustomerTaxId, SellerLegalEntity
from tests.conftest import make_organization
from tests.privacy.test_credit_note_flow import manual_customer, manual_invoice, propose
from tests.privacy.test_uk_vat_full_check import (  # noqa: F401 - fixtures
    CN, INV, T, TODAY, WHY, customer, db_session, draft, flat, ok, pytestmark, sent, template, uk, x)
from tests.test_company_logo import picture

NEW = "Renamed"          # in every changed value, so one search finds any of today's details


def change_everything(w, entity, buyer_id):
    """Every detail an issued document prints is changed afterwards, on the company, in the settings and on the customer."""
    db = w.db
    e = db.get(SellerLegalEntity, entity.id)
    e.legal_name, e.display_name, e.address_line1, e.address_line2, e.city, e.postal_code = (
        f"{NEW} Seller Ltd", f"{NEW} Trading", f"9 {NEW} Street", f"{NEW} Floor", f"{NEW}ton", "ZZ9 9ZZ")
    e.primary_tax_id, e.registration_number, e.contact_email, e.contact_phone = "GB999999973", "99999999", "renamed@example.com", "+44 20 9999 9999"
    cfg = db.query(BillingConfiguration).filter_by(organization_id=w.org_id).one()
    for field, value in {"company_name": f"{NEW} Group", "address_line1": f"8 {NEW} Quay", "address_line2": f"{NEW} Wing", "city": f"{NEW}ville",
                         "state": f"{NEW} State", "postal_code": "ZZ8 8ZZ", "billing_email": "renamed@example.com", "support_email": "renamed@example.com",
                         "billing_phone": "+44 20 8888 8888", "website": "https://renamed.example.com", "gst_number": "29ZZZZZ9999Z9Z9",
                         "vat_number": "GB889348888", "business_registration_number": "88888888", "invoice_footer": f"{NEW} footer",
                         "invoice_terms": f"{NEW} terms", "invoice_watermark": NEW, "tax_label": NEW, "show_discount": False,
                         "currency_symbol_position": "after", "document_prefs_applied": True, "tax_number": "RENAMED9", "tax_id_label": NEW}.items():
        setattr(cfg, field, value)
    org = db.get(Organization, w.org_id)
    org.organization_name, org.display_name, org.tax_no = f"{NEW} Org", f"{NEW} Org", "RENAMED7"
    c = db.get(BillingCustomer, buyer_id)
    c.company_name = c.display_name = f"{NEW} Buyer"
    c.billing_address, c.billing_country, c.email, c.phone, c.mobile = f"7 {NEW} Lane", "France", "renamed.buyer@example.com", "+33 1", "+33 2"
    c.vat_number, c.tax_id, c.gst_number = "FR99999999999", "RENAMED6", "RENAMED5"
    db.commit()
    from app.core import cache_service

    cache_service.invalidate_billing_config(w.org_id)
    logo_service.upload(db, w.org_id, None, "company", picture(colour="#16a34a"))
    db.expire_all()


def pdf(w, kind, doc_id):
    r = w.as_("finance").get(f"{T}/{kind}/{doc_id}/pdf")
    assert r.status_code == 200, r.text
    pages = PdfReader(io.BytesIO(r.content)).pages
    return "\n".join(p.extract_text() or "" for p in pages), [hashlib.sha256(i.data).hexdigest() for p in pages for i in p.images]


def public_page(w, inv_id):
    link = ok(w.as_("maker").get(f"{INV}/{inv_id}/public-link"))
    page = InvoiceService(w.db).get_public_invoice(link["token"])
    return {k: v for k, v in page.items() if k != "payment"}


def saved(w, **document):
    w.db.expire_all()
    return w.db.query(DocumentIssuerSnapshot).filter_by(**document).all()


def with_logo(w):
    logo_service.upload(w.db, w.org_id, None, "company", picture())
    w.db.expire_all()


def test_nothing_on_an_issued_invoice_credit_note_or_debit_note_changes(uk):
    with_logo(uk)
    buyer = customer(uk, vat_number="GB980780684")
    inv = sent(uk, buyer, [("SaaS", "100.00", "2")])
    debit = ok(uk.as_("maker").post(f"{T}/invoices/{inv}/debit-notes", json={
        "lines": [{"invoice_item_id": ok(uk.as_("maker").get(f"{INV}/{inv}/items"))[0]["id"], "net_amount": "10.00"}], "reason": "Extra users"}), 201)["id"]
    cn = propose(uk, inv, fraction="0.25")["credit_note_id"]
    ok(uk.as_("finance").post(f"{CN}/{cn}/approve", params=WHY))
    ok(uk.as_("maker").post(f"{CN}/{cn}/issue"))
    docs = [("invoices", inv, f"{INV}/{inv}/send-email"), ("credit-notes", cn, f"{CN}/{cn}/send-email"), ("debit-notes", debit, f"{T}/debit-notes/{debit}/send-email")]
    assert [len(saved(uk, **{c: i})) for c, i in (("invoice_id", inv), ("credit_note_id", cn), ("debit_note_id", debit))] == [1, 1, 1]

    def everything():
        uk.mails.clear()
        for _, _, path in docs:
            ok(uk.as_("maker").post(path))
        uk.db.expire_all()
        return [pdf(uk, kind, i) for kind, i, _ in docs], [(m.sender, m.subject, m.text, m.pdf, m.html.count("/api/v1/public/logos/")) for m in uk.mails], public_page(uk, inv)

    before = everything()
    assert all("Zoiko Test UK Ltd" in t and "10 Example Street" in t and "Leeds Buyer Ltd" in t and len(images) == 1 for t, images in before[0])
    assert all(m[4] >= 1 for m in before[1][:1])
    change_everything(uk, uk.uk1, buyer["id"])
    after = everything()
    assert after[0] == before[0] and after[1] == before[1] and after[2] == before[2]
    assert NEW not in str(after) and "renamed" not in str(after[0] + after[1]).lower()
    # only the envelope is today's: the email goes to the customer's address of today, and an answer to the company's
    assert {m.reply_to for m in uk.mails} == {"renamed@example.com"}

    # a document issued now says what is true now, also a credit note of the same old invoice
    cn2 = propose(uk, inv, fraction="0.25", reason="Another one")["credit_note_id"]
    ok(uk.as_("finance").post(f"{CN}/{cn2}/approve", params=WHY))
    ok(uk.as_("maker").post(f"{CN}/{cn2}/issue", params={"apply": True}))
    t, images = pdf(uk, "credit-notes", cn2)
    assert f"{NEW} Seller Ltd" in t and f"7 {NEW} Lane" in t and "Example Street" not in t and images != before[0][0][1]


def test_the_picture_of_an_issued_document_stays_at_its_own_address_after_the_logo_is_removed(uk):
    with_logo(uk)
    a, b = (sent(uk, customer(uk, name), [("SaaS", "100.00", "1")]) for name in ("Leeds Buyer Ltd", "York Buyer Ltd"))
    assert uk.db.query(DocumentLogoFile).count() == 1                                     # one picture, two documents
    url = public_page(uk, a)["company"]["logo_url"]
    logo_service.remove(uk.db, uk.org_id, None, "company")
    page = public_page(uk, a)
    assert page["company"]["logo_url"] == url and len(pdf(uk, "invoices", b)[1]) == 1
    r = uk.as_("maker").get("/api/v1" + url.split("/api/v1", 1)[1].split("?")[0])
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.headers["x-content-type-options"] == "nosniff"


def test_a_dead_logo_link_never_stops_an_invoice_and_the_document_stays_without_one(uk, monkeypatch):
    import httpx

    calls = []

    def dead(url, **kw):
        calls.append(kw.get("timeout"))
        raise httpx.ConnectError("no such host")

    monkeypatch.setattr(httpx, "get", dead)
    uk.db.query(BillingConfiguration).filter_by(organization_id=uk.org_id).update({"logo_url": "https://logo.example.com/logo.png"})
    uk.db.commit()
    inv = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    (row,) = saved(uk, invoice_id=inv)
    assert row.logo_file_id is None and row.seller["logo"] == "unavailable" and calls and all(t == 5.0 for t in calls)
    calls.clear()
    assert pdf(uk, "invoices", inv)[1] == [] and calls == []                              # and nobody asks for it again


def test_a_linked_logo_is_kept_as_it_was(uk, monkeypatch):
    import httpx

    now = {"picture": picture()}
    monkeypatch.setattr(httpx, "get", lambda url, **kw: httpx.Response(200, content=now["picture"], request=httpx.Request("GET", url)))
    uk.db.query(BillingConfiguration).filter_by(organization_id=uk.org_id).update({"logo_url": "https://logo.example.com/logo.png"})
    uk.db.commit()
    inv = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    first = pdf(uk, "invoices", inv)
    now["picture"] = picture(colour="#16a34a")
    assert len(first[1]) == 1 and pdf(uk, "invoices", inv) == first


# ── together with the issue, or not at all ───────────────────────────────────────────────────────────────────────

def broken(*a, **k):
    raise RuntimeError("cannot save")


@pytest.mark.parametrize("path", ["finalize", "send-email"])
def test_an_invoice_whose_details_cannot_be_saved_is_not_issued(uk, monkeypatch, path):
    inv, _ = draft(uk, customer(uk), [("SaaS", "100.00", "1")])
    monkeypatch.setattr(issued_details, "_stored", broken)
    assert uk.as_("maker").post(f"{INV}/{inv}/{path}").status_code == 500
    uk.db.rollback()
    uk.db.expire_all()
    assert uk.db.get(Invoice, inv).status == InvoiceStatus.DRAFT and saved(uk, invoice_id=inv) == []


@pytest.mark.parametrize("apply", [True, False])
def test_a_credit_note_and_a_debit_note_neither(uk, monkeypatch, apply):
    inv = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    cn = propose(uk, inv, fraction="0.5")["credit_note_id"]
    ok(uk.as_("finance").post(f"{CN}/{cn}/approve", params=WHY))
    item = ok(uk.as_("maker").get(f"{INV}/{inv}/items"))[0]["id"]
    monkeypatch.setattr(issued_details, "_stored", broken)
    assert uk.as_("maker").post(f"{CN}/{cn}/issue", params={"apply": apply}).status_code == 500
    assert ok(uk.as_("maker").get(f"{CN}/{cn}"))["status"] == "approved"
    assert uk.as_("maker").post(f"{T}/invoices/{inv}/debit-notes", json={
        "lines": [{"invoice_item_id": item, "net_amount": "10.00"}], "reason": "Extra users"}).status_code == 500
    assert ok(uk.as_("maker").get(f"{T}/debit-notes"))["items"] == []


def test_an_email_that_does_not_go_out_leaves_a_draft_that_reads_todays_details(uk, monkeypatch):
    buyer = customer(uk)
    inv, _ = draft(uk, buyer, [("SaaS", "100.00", "1")])
    monkeypatch.setattr("app.services.email_service.send_invoice_email", lambda **k: False)
    assert uk.as_("maker").post(f"{INV}/{inv}/send-email").status_code == 400
    assert saved(uk, invoice_id=inv) == [] and uk.db.query(DocumentLogoFile).count() == 0
    uk.db.get(BillingCustomer, buyer["id"]).billing_address = "6 Corrected Road"
    uk.db.commit()
    assert "6 Corrected Road" in pdf(uk, "invoices", inv)[0]


def test_two_people_issuing_at_once_save_it_once(uk):
    from sqlalchemy.orm import sessionmaker

    with_logo(uk)
    inv, _ = draft(uk, customer(uk), [("SaaS", "100.00", "1")])
    maker, org = uk.db.query(BillingCustomer).first().created_by, uk.org_id
    uk.db.commit()
    Session = sessionmaker(bind=uk.db.get_bind(), autoflush=False)
    start, results = threading.Barrier(2), []

    def issue():
        db = Session()
        try:
            start.wait()
            InvoiceService(db).finalize_invoice(inv, org, maker)
            results.append("issued")
        except Exception as exc:  # noqa: BLE001
            results.append(type(exc).__name__)
        finally:
            db.close()

    threads = [threading.Thread(target=issue) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    assert sorted(results).count("issued") == 1 and len(saved(uk, invoice_id=inv)) == 1, results


# ── who it reads for ─────────────────────────────────────────────────────────────────────────────────────────────

def test_a_manual_tax_company_and_a_document_from_before(uk):
    """Manual tax goes another way to "issued". And a document without saved details reads today's, as before."""
    made = ok(uk.as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": "CA1", "legal_name": "Maple Test Inc", "country_code": "CA", "address_line1": "1 Maple Avenue", "city": "Toronto",
        "postal_code": "M5H 2N2"}), 201)
    buyer = manual_customer(uk, currency="CAD", billing_address="5 Queen Street", billing_country="Canada")

    def issue():
        body = {"customer_id": buyer["id"], "issue_date": TODAY.isoformat(), "seller_entity_id": made["id"], "currency": "CAD"}
        inv = ok(uk.as_("maker").post(INV, json=body), 201)["id"]
        ok(uk.as_("maker").put(f"{INV}/{inv}/items", json={"items": [{"line_number": 1, "description": "Work", "unit_price": "100.00", "quantity": "1",
                                                                     "tax_percentage": "13"}]}))
        ok(uk.as_("maker").post(f"{INV}/{inv}/finalize"))
        return inv

    kept, old = issue(), issue()
    uk.db.execute(text("ALTER TABLE document_issuer_snapshots DISABLE TRIGGER USER"))      # as if issued before item 358
    uk.db.execute(text("DELETE FROM document_issuer_snapshots WHERE invoice_id = :i"), {"i": old})
    uk.db.execute(text("ALTER TABLE document_issuer_snapshots ENABLE TRIGGER USER"))
    uk.db.commit()
    before, page = pdf(uk, "invoices", kept), public_page(uk, kept)
    assert "Maple Test Inc" in before[0] and "5 Queen Street" in before[0]
    change_everything(uk, uk.db.get(SellerLegalEntity, made["id"]), buyer["id"])
    assert pdf(uk, "invoices", kept) == before and public_page(uk, kept) == page
    now = pdf(uk, "invoices", old)[0]
    assert "Maple Test Inc" not in now and f"{NEW} Seller Ltd" in now or f"{NEW} Trading" in now
    assert saved(uk, invoice_id=old) == []                                                # reading never fills it in


def test_an_indian_company_has_its_details_saved_and_still_reads_todays(uk):
    """Until the Indian layout part is agreed with its owner: nothing about its documents changes yet."""
    inv = manual_invoice(uk, manual_customer(uk))
    (row,) = saved(uk, invoice_id=inv)
    assert row.seller["company"]["legal_name"] == "Zoiko Test India Pvt Ltd" and row.buyer["display_name"] == "Pune Buyer"
    assert issued_details.of(uk.db, uk.db.get(Invoice, inv)) is None
    uk.db.query(BillingCustomer).update({"billing_address": "6 Moved Road"})
    uk.db.commit()
    assert "6 Moved Road" in pdf(uk, "invoices", inv)[0]


def test_the_customers_registered_number_is_the_one_of_the_day_of_issue(uk):
    buyer = customer(uk)
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService

    ev = BuyerEvidenceService(uk.db)
    who = uk.db.query(BillingCustomer).first().created_by
    ev.add_tax_id(uk.org_id, who, buyer["id"], value="GB980780684", id_type="VAT", country_code="GB")
    uk.db.commit()
    inv = sent(uk, buyer, [("SaaS", "100.00", "1")])
    before = pdf(uk, "invoices", inv)[0]
    assert "GB980780684" in before
    uk.db.query(CustomerTaxId).filter_by(customer_id=buyer["id"]).update({"superseded_at": text("now()")})
    uk.db.commit()
    assert pdf(uk, "invoices", inv)[0] == before


def test_the_setting_reads_todays_details_again_and_still_saves(uk, monkeypatch):
    buyer = customer(uk)
    inv = sent(uk, buyer, [("SaaS", "100.00", "1")])
    assert settings.ISSUED_DOCUMENTS_READ_LIVE is False
    uk.db.get(BillingCustomer, buyer["id"]).billing_address = "6 Moved Road"
    uk.db.commit()
    assert "6 Moved Road" not in pdf(uk, "invoices", inv)[0]
    monkeypatch.setattr(settings, "ISSUED_DOCUMENTS_READ_LIVE", True)
    assert "6 Moved Road" in pdf(uk, "invoices", inv)[0]
    second = sent(uk, buyer, [("SaaS", "100.00", "1")])
    assert len(saved(uk, invoice_id=second)) == 1


# ── kept, private, and only for its own organization ─────────────────────────────────────────────────────────────

def test_the_details_are_encrypted_and_no_other_organization_reaches_them(uk):
    with_logo(uk)
    inv = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    seller, buyer = uk.db.execute(text("SELECT seller, buyer FROM document_issuer_snapshots WHERE invoice_id = :i"), {"i": inv}).one()
    assert seller.startswith("enc:v1:") and buyer.startswith("enc:v1:") and "Leeds" not in buyer and "GB123456789" not in seller
    from app.modules.auth.models import UserRole
    from tests.test_tax_phase3b_packs import _user

    other = make_organization(uk.db, code="OT358", name="Other tenant")
    _user(uk.db, "stranger@example.com", UserRole.ORG_ADMIN, other.id)
    uk.db.commit()
    assert uk.as_("stranger").get(f"{T}/invoices/{inv}/pdf").status_code == 404
    # a row that names another organization's document is never read
    document = uk.db.get(Invoice, inv)
    row = saved(uk, invoice_id=inv)[0]
    assert row.organization_id == document.organization_id == uk.org_id
    held = issued_details.of(uk.db, document)
    assert "Leeds" not in repr(held) + repr(row)                                          # nothing to leak into a log


def test_a_key_that_cannot_read_it_is_an_error_and_never_todays_details(uk, monkeypatch):
    from cryptography.fernet import Fernet

    inv = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    monkeypatch.setattr(settings, "TAX_IDENTIFIER_ENCRYPTION_KEY", Fernet.generate_key().decode())
    uk.db.expire_all()
    r = uk.as_("finance").get(f"{T}/invoices/{inv}/pdf")
    assert r.status_code == 503 and "can't be read" in r.json()["message"]


def test_the_rows_are_never_changed_or_deleted_not_even_by_the_erasure_purge(uk):
    from app.core.exceptions import ConflictException
    from app.modules.super_admin.organization_purge_service import OrganizationPurgeService, count_financial_records, issued_documents_reason

    with_logo(uk)
    inv = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    for statement in ("UPDATE document_issuer_snapshots SET buyer = 'x'", "DELETE FROM document_issuer_snapshots",
                      "UPDATE document_logo_files SET media_type = 'x'", "DELETE FROM document_logo_files"):
        with pytest.raises(DBAPIError, match="belong to an issued document"):
            uk.db.execute(text("SET LOCAL zoiko.tax_erasure = 'on'"))                      # the flag of the purge changes nothing
            uk.db.execute(text(statement))
        uk.db.rollback()
    row = saved(uk, invoice_id=inv)[0]
    for change in (lambda: setattr(row, "buyer", {}), lambda: uk.db.delete(row)):
        change()
        with pytest.raises(ConflictException):
            uk.db.flush()
        uk.db.rollback()
    org = uk.db.get(Organization, uk.org_id)
    assert "1 issued document" in issued_documents_reason(uk.db, org.id)
    from types import SimpleNamespace

    from app.modules.super_admin.router import preview_super_admin_organization_purge, purge_super_admin_organization

    staff = SimpleNamespace(id=1, organization_id=None, email="staff@example.com")
    preview = preview_super_admin_organization_purge(org.id, staff, uk.db)               # what the delete window shows
    assert preview.deletable is False and "must be kept" in preview.blocked_reason
    asked = SimpleNamespace(reason="erasure request", confirmation=org.organization_code, delete_financial_records=True)
    with pytest.raises(Exception, match="must be kept"):
        purge_super_admin_organization(org.id, asked, staff, uk.db)
    with pytest.raises(ConflictException, match="can't be deleted"):
        OrganizationPurgeService(uk.db).purge(org, actor=None, reason="erasure request")
    uk.db.rollback()
    assert count_financial_records(uk.db, uk.org_id)["invoices"] == 1 and len(saved(uk, invoice_id=inv)) == 1


def test_an_issued_credit_note_that_was_voided_is_kept(uk):
    inv = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    cn = propose(uk, inv, fraction="0.5")["credit_note_id"]
    ok(uk.as_("finance").post(f"{CN}/{cn}/approve", params=WHY))
    ok(uk.as_("maker").post(f"{CN}/{cn}/issue"))
    from app.modules.billing.repositories.credit import CreditNoteRepository
    from app.modules.billing.models import CreditNote, CreditNoteStatus

    uk.db.query(CreditNote).filter_by(id=cn).update({"status": CreditNoteStatus.VOIDED})
    uk.db.commit()
    with pytest.raises(Exception, match="had been issued is kept"):
        CreditNoteRepository(uk.db).bulk_delete([cn], uk.org_id)


# ── the migration ────────────────────────────────────────────────────────────────────────────────────────────────

def _alembic(w, *args):
    import os
    import subprocess
    import sys

    url = w.db.get_bind().url.render_as_string(hide_password=False)
    w.db.commit()
    run = subprocess.run([sys.executable, "-m", "alembic", *args], env={**os.environ, "BILLING_DATABASE_URL": url}, capture_output=True, text=True, timeout=120)
    return run.returncode, run.stderr


def test_the_downgrade_refuses_while_details_are_saved_and_works_when_told_to(x):
    sent(x, customer(x), [("SaaS", "100.00", "1")])
    code, said = _alembic(x, "downgrade", "a1c5e9d3b7f2")
    assert code != 0 and "ISSUED_DOCUMENTS_READ_LIVE" in said and len(saved(x)) == 1
    code, said = _alembic(x, "-x", "drop_issued_snapshots=yes", "downgrade", "a1c5e9d3b7f2")
    assert code == 0, said
    assert x.db.execute(text("SELECT to_regclass('document_issuer_snapshots'), to_regclass('document_logo_files')")).one() == (None, None)
    code, said = _alembic(x, "upgrade", "b7d2f6a4c8e1")
    assert code == 0 and saved(x) == [], said


def test_the_migration_gives_up_cleanly_when_a_table_is_busy(x):
    code, said = _alembic(x, "downgrade", "a1c5e9d3b7f2")
    assert code == 0, said
    x.db.execute(text("LOCK TABLE invoices IN ACCESS EXCLUSIVE MODE"))
    with_lock = x.db.connection()
    x.db.commit = lambda: None                                             # the lock is held while the migration tries
    try:
        code, said = _alembic(x, "upgrade", "head")
    finally:
        del x.db.commit
    assert code != 0 and "lock timeout" in said and with_lock is not None
    x.db.rollback()
    assert x.db.execute(text("SELECT to_regclass('document_logo_files')")).scalar() is None      # nothing half made
