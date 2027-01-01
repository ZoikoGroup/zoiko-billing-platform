"""Credit notes from one entry point, approved with a reason, issued and applied in one step (28 Dec 2026, items 91 to 101).

The world is the one of test_uk_vat_full_check: UK1 on governed VAT inside an Indian organization that keeps manual tax. People act
through the API only; the credit notes go through the real Finance Approver step."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.modules.billing.models import CreditNote, Invoice
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.notifications.models import InAppNotification
from tests.privacy.test_uk_vat_full_check import (  # noqa: F401 - fixtures
    CN, CUS, INV, T, TODAY, WHY, customer, db_session, download, flat, invoice, mail_is_uk1, marks, ok, pay, pytestmark, seller_is_uk1, sent,
    template, uk, x)

D = Decimal
INBOX = "/api/v1/approvals"


def propose(w, inv_id, fraction="1", reason="Service cancelled"):
    rows = ok(w.as_("maker").get(f"{INV}/{inv_id}/items"))
    return ok(w.as_("maker").post(f"{T}/invoices/{inv_id}/credit-notes", json={
        "lines": [{"invoice_item_id": r["id"], "fraction": fraction} for r in rows], "reason": reason}), 201)


def manual_customer(w, **over):
    return ok(w.as_("maker").post(CUS, json={"company_name": "Pune Buyer", "display_name": "Pune Buyer", "currency": "INR",
                                             "email": "pune@example.com", "customer_type": "business", **over}), 201)


def manual_invoice(w, cust, price="1000.00", currency="INR", due=TODAY + timedelta(days=30), issued=TODAY):
    primary = next(e for e in ok(w.as_("admin").get(f"{T}/legal-entities"))["items"] if e["entity_code"] == "PRIMARY")
    inv = ok(w.as_("maker").post(INV, json={"customer_id": cust["id"], "issue_date": issued.isoformat(), "due_date": due.isoformat(),
                                            "seller_entity_id": primary["id"], "currency": currency}), 201)
    ok(w.as_("maker").put(f"{INV}/{inv['id']}/items", json={"items": [{
        "line_number": 1, "description": "Work", "unit_price": price, "quantity": "1", "tax_percentage": "18"}]}))
    ok(w.as_("maker").post(f"{INV}/{inv['id']}/send-email"))
    w.db.expire_all()
    return inv["id"]


def notes_of(w, who):
    from app.modules.auth.models import User

    uid = w.db.query(User.id).filter(User.email == f"{who}@example.com").scalar()
    return w.db.query(InAppNotification).filter(InAppNotification.user_id == uid).order_by(
        InAppNotification.id.desc()).all()


def flow(w, **params):
    return ok(w.as_("maker").get(f"{CN}/flow", params=params))


# ── 91 to 93: the invoice decides ────────────────────────────────────────────────────────────────────────────────

def test_91_the_invoice_decides_how_a_credit_note_is_made(uk):
    governed = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    number = invoice(uk, governed)["invoice_number"]
    f = flow(uk, invoice_id=governed)
    assert (f["flow"], f["tax_line"]) == ("governed", f"VAT is reversed from {number} at the original 20%.")
    assert invoice(uk, governed)["governed_tax"] is True

    buyer = manual_customer(uk)
    manual = manual_invoice(uk, buyer)
    assert flow(uk, invoice_id=manual)["flow"] == "manual" and invoice(uk, manual)["governed_tax"] is False
    listed = {i["id"]: i["governed_tax"] for i in ok(uk.as_("maker").get(INV))["items"]}
    assert listed == {governed: True, manual: False}


def test_91_a_standalone_credit_needs_an_invoice_only_for_a_governed_company(uk):
    british = customer(uk, billed_by_entity_id=uk.uk1.id)
    indian = manual_customer(uk)
    f = flow(uk, customer_id=british["id"])
    assert f["flow"] == "needs_invoice" and f["message"].startswith("Choose the invoice this credit is for. Zoiko Test UK Ltd")
    assert flow(uk, customer_id=indian["id"])["flow"] == "manual"

    body = {"credit_note_type": "goodwill", "total_amount": "50.00", "issue_date": TODAY.isoformat(), "reason": "Goodwill"}
    r = uk.as_("maker").post(CN, json={**body, "customer_id": british["id"], "currency": "GBP"})
    assert r.status_code == 400 and "Choose the invoice" in r.text
    ok(uk.as_("maker").post(CN, json={**body, "customer_id": indian["id"], "currency": "INR"}), 201)


def test_91_the_amounts_of_a_governed_credit_note_cannot_be_edited(uk):
    note = propose(uk, sent(uk, customer(uk), [("SaaS", "100.00", "1")]))
    r = uk.as_("maker").put(f"{CN}/{note['credit_note_id']}", json={"total_amount": "60.00", "tax_amount": "0", "subtotal": "60.00"})
    assert r.status_code == 400 and "cannot be edited" in r.text
    assert uk.db.get(CreditNote, note["credit_note_id"]).total_amount == D("120.00")


# ── 94 to 100: approve with a reason, then one step ──────────────────────────────────────────────────────────────

def test_94_to_100_create_approve_issue_and_apply(uk):
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    number = invoice(uk, inv_id)["invoice_number"]
    note = propose(uk, inv_id)
    cn_id, cn_no = note["credit_note_id"], note["credit_note_number"]
    item = next(i for i in ok(uk.as_("finance").get(INBOX))["items"] if i["key"] == f"credit_note:{cn_id}")
    doc = item["document"]
    assert (doc["invoice_number"], D(doc["net"]), D(doc["tax"]), D(doc["total"])) == (number, D(100), D(20), D(120))
    assert (doc["tax_name"], doc["tax_basis"], item["summary"], item["reason_min"]) == ("VAT", "from_invoice", "Service cancelled", 10)
    assert doc["seller_country"] == "GB"                                     # the review panel writes its dates the UK way

    # 97: both decisions need a reason of 10 characters, on the inbox and on the credit note page
    for call in (lambda: uk.as_("finance").post(f"{INBOX}/credit_note/{cn_id}/approve", json={}),
                 lambda: uk.as_("finance").post(f"{INBOX}/credit_note/{cn_id}/reject", json={"reason": "No"}),
                 lambda: uk.as_("finance").post(f"{CN}/{cn_id}/approve", params={"reason": "ok"})):
        r = call()
        assert r.status_code == 400, r.text
    assert uk.as_("maker").post(f"{CN}/{cn_id}/issue", params={"apply": True}).status_code == 400          # not approved yet
    assert uk.as_("maker").post(f"{CN}/{cn_id}/approve", params=WHY).status_code in (400, 403)             # not the maker
    ok(uk.as_("finance").post(f"{INBOX}/credit_note/{cn_id}/approve", json={**WHY, "version": item["version"]}))

    got = ok(uk.as_("maker").get(f"{CN}/{cn_id}"))
    assert got["status"] == "approved" and got["governed_tax"] is True and got["approved_by_name"]
    decided = next(i for i in ok(uk.as_("finance").get(f"{INBOX}/history"))["items"] if i["key"] == f"credit_note:{cn_id}")
    assert (decided["status"], decided["decision_reason"]) == ("approved", WHY["reason"])
    told = notes_of(uk, "maker")[0]
    assert told.title == f"{got['approved_by_name']} approved {cn_no}: next, issue it" and told.link == f"/billing/credit-notes/{cn_id}"

    done = ok(uk.as_("maker").post(f"{CN}/{cn_id}/issue", params={"apply": True}))
    assert (done["status"], D(done["remaining_amount"])) == ("fully_applied", D(0))
    uk.db.expire_all()
    inv = invoice(uk, inv_id)
    assert (D(inv["balance_due"]), inv["fully_credited"], D(inv["credited_amount"])) == (D(0), True, D(120))
    assert [(c["credit_note_number"], D(c["amount"])) for c in inv["credits"]] == [(cn_no, D(120))]
    assert amounts_unchanged(inv)
    assert ok(uk.as_("maker").get(INV))["items"][0]["fully_credited"] is True
    steps = [(h["from_status"], h["to_status"]) for h in sorted(ok(uk.as_("maker").get(f"{CN}/{cn_id}/status-history")), key=lambda h: h["id"])]
    assert steps == [(None, "draft"), ("draft", "approved"), ("approved", "issued"), ("issued", "fully_applied")]
    assert uk.as_("maker").post(f"{CN}/{cn_id}/issue", params={"apply": True}).status_code == 400          # a second click does nothing

    # 100: what the customer gets
    pdf = download(uk, "credit-notes", cn_id)
    s = flat(pdf)
    seller_is_uk1(s)
    for part in ("Credit Note", cn_no, f"Against invoice {number} dated", "20%", "VAT credited", "£20.00", "£120.00"):
        assert part in s, (part, s)
    assert marks(pdf) == [] and "Draft" not in s
    mail = uk.mails[-1]
    mail_is_uk1(mail)
    for part in (f"{number} dated", "VAT Credited", f"It has been taken off invoice {number}."):
        assert part in mail.text, (part, mail.text)
    assert "future invoices" not in mail.text


def amounts_unchanged(inv):
    return (D(inv["subtotal"]), D(inv["tax_amount"]), D(inv["total_amount"])) == (D(100), D(20), D(120))


def test_94_a_part_paid_invoice_takes_only_what_is_left_and_the_rest_stays_as_credit(uk):
    cust = customer(uk)
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1")])
    pay(uk, cust, inv_id, "50.00")
    cn_id = propose(uk, inv_id)["credit_note_id"]
    ok(uk.as_("finance").post(f"{CN}/{cn_id}/approve", params=WHY))
    done = ok(uk.as_("maker").post(f"{CN}/{cn_id}/issue", params={"apply": True}))
    assert (done["status"], D(done["remaining_amount"])) == ("partially_applied", D("50.00"))
    uk.db.expire_all()
    inv = invoice(uk, inv_id)
    assert D(inv["balance_due"]) == 0 and inv["fully_credited"] is False and D(inv["credited_amount"]) == D("70.00")


def test_94_when_applying_fails_nothing_is_issued(uk, monkeypatch):
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", "1")])
    cn_id = propose(uk, inv_id)["credit_note_id"]
    ok(uk.as_("finance").post(f"{CN}/{cn_id}/approve", params=WHY))
    from app.modules.billing.services.invoice_service import InvoiceService

    def broken(*a, **k):
        raise RuntimeError("the balance could not be changed")
    monkeypatch.setattr(InvoiceService, "record_payment", broken)
    sent_before = len(uk.mails)
    assert uk.as_("maker").post(f"{CN}/{cn_id}/issue", params={"apply": True}).status_code == 500
    uk.db.rollback()
    uk.db.expire_all()
    got = ok(uk.as_("maker").get(f"{CN}/{cn_id}"))
    assert (got["status"], D(got["remaining_amount"]), len(uk.mails)) == ("approved", D(120), sent_before)
    assert ok(uk.as_("maker").get(f"{CN}/{cn_id}/applications")) == [] and D(invoice(uk, inv_id)["balance_due"]) == 120


def test_97_a_rejection_keeps_its_reason_and_tells_the_requester(uk):
    cn_id = propose(uk, sent(uk, customer(uk), [("SaaS", "100.00", "1")]))["credit_note_id"]
    ok(uk.as_("finance").post(f"{INBOX}/credit_note/{cn_id}/reject", json={"reason": "The service was delivered"}))
    decided = next(i for i in ok(uk.as_("finance").get(f"{INBOX}/history"))["items"] if i["key"] == f"credit_note:{cn_id}")
    assert (decided["status"], decided["decision_reason"]) == ("rejected", "The service was delivered")
    told = notes_of(uk, "maker")[0]
    assert " rejected " in told.title and "next" not in told.title and told.body == "Reason: The service was delivered"


def test_manual_tax_keeps_its_own_steps(uk):
    """Typed amounts, then Issue, then Apply, as before; the PDF names the invoice, never its internal id."""
    cust = manual_customer(uk)
    inv_id = manual_invoice(uk, cust)
    number = invoice(uk, inv_id)["invoice_number"]
    cn = ok(uk.as_("maker").post(CN, json={"customer_id": cust["id"], "invoice_id": inv_id, "credit_note_type": "partial_credit",
                                           "subtotal": "100.00", "tax_amount": "18.00", "total_amount": "118.00", "currency": "INR",
                                           "issue_date": TODAY.isoformat(), "reason": "Price agreed lower"}), 201)
    item = next(i for i in ok(uk.as_("finance").get(INBOX))["items"] if i["key"] == f"credit_note:{cn['id']}")
    assert item["document"]["tax_basis"] == "typed" and cn["governed_tax"] is False
    ok(uk.as_("finance").post(f"{CN}/{cn['id']}/approve", params=WHY))
    issued = ok(uk.as_("maker").post(f"{CN}/{cn['id']}/issue"))
    assert (issued["status"], D(issued["remaining_amount"])) == ("issued", D(118))
    assert D(invoice(uk, inv_id)["balance_due"]) == D("1180.00")                                          # not applied by itself
    ok(uk.as_("maker").post(f"{CN}/{cn['id']}/apply", json={"invoice_id": inv_id, "amount": "118.00"}), 201)
    uk.db.expire_all()
    assert D(invoice(uk, inv_id)["balance_due"]) == D("1062.00")
    s = flat(download(uk, "credit-notes", cn["id"]))
    assert f"{number} dated" in s and f"#{inv_id}" not in s


# ── 101: a flat late fee stays in its own currency ───────────────────────────────────────────────────────────────

def _late(w, inv_id):
    from app.modules.billing.services.invoice_service import InvoiceService

    inv = w.db.get(Invoice, inv_id)
    inv.due_date, inv.issue_date = TODAY - timedelta(days=10), TODAY - timedelta(days=40)       # time has passed
    w.db.commit()
    fee = InvoiceService(w.db).apply_late_fee(inv_id, w.org_id, None)
    return None if fee is None else (fee.currency, D(str(fee.total_amount)))


@pytest.mark.parametrize("percentage,inr,gbp", [("0", D(500), None), ("2", D("523.60"), D("23.60"))])
def test_101_a_flat_late_fee_applies_only_in_the_currency_it_was_set_in(uk, percentage, inr, gbp):
    from app.modules.auth.models import User

    admin = uk.db.query(User).filter_by(email="admin@example.com").one().id
    cfg = BillingConfigurationService(uk.db).update_configuration(uk.org_id, admin, base_currency="INR", late_payment_fee_flat=D(500),
                                                                  late_payment_fee_percentage=D(percentage))
    assert cfg.late_payment_fee_currency == "INR"
    cust = manual_customer(uk)
    rupees = manual_invoice(uk, cust)                                     # 1180.00
    pounds = manual_invoice(uk, manual_customer(uk, company_name="Leeds Co", display_name="Leeds Co", currency="GBP",
                                                email="leeds@example.com"), currency="GBP")
    assert _late(uk, rupees) == ("INR", inr)
    assert _late(uk, pounds) == (None if gbp is None else ("GBP", gbp))


def test_101_the_fee_keeps_its_currency_when_the_base_currency_changes(uk):
    from app.modules.auth.models import User
    from app.modules.billing.models import DunningLevel
    from app.modules.billing.services.dunning_service import DunningService, level_fee

    admin = uk.db.query(User).filter_by(email="admin@example.com").one().id
    svc = BillingConfigurationService(uk.db)
    svc.update_configuration(uk.org_id, admin, base_currency="INR", late_payment_fee_flat=D(500))
    level = DunningService(uk.db).create_level(uk.org_id, admin, level_number=9, name="Final", min_days_overdue=90,
                                               action_type="email_reminder", fee_amount=D(250), fee_percentage=D(1))
    assert level.fee_currency == "INR"
    assert level_fee(level, D(1000), "INR", "INR") == D(260) and level_fee(level, D(1000), "GBP", "INR") == D(10)
    old = uk.db.query(DunningLevel).filter_by(id=level.id).one()
    old.fee_currency = None                                               # as saved before this rule
    uk.db.commit()
    cfg = svc.update_configuration(uk.org_id, admin, base_currency="GBP", late_payment_fee_flat=D(500))
    uk.db.expire_all()
    assert cfg.late_payment_fee_currency == "INR" and uk.db.get(DunningLevel, level.id).fee_currency == "INR"
    assert svc.update_configuration(uk.org_id, admin, late_payment_fee_flat=D(5)).late_payment_fee_currency == "GBP"


# ── 100: the company's legal name heads every governed document ──────────────────────────────────────────────────

@pytest.mark.parametrize("default_company", [False, True])
def test_100_every_governed_document_is_headed_by_the_legal_name_never_by_na(uk, default_company):
    """The organization's company name and the company's display name are both "NA"; its legal name is not."""
    from app.modules.billing.models import BillingConfiguration, BillingCustomer, Refund, RefundMethod, RefundType
    from app.modules.billing.services.pdf_service import generate_refund_pdf
    from app.modules.tax.legal_entity_service import LegalEntityService
    from tests.privacy.test_uk_vat_full_check import QUO, lines, pdf_text

    cust = customer(uk)
    c = uk.as_("maker")
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1")])
    if default_company:
        LegalEntityService(uk.db).get_default_entity(uk.org_id).is_default = False
        uk.db.flush()
        uk.uk1.is_default = True
    uk.uk1.display_name = "NA"
    config = uk.db.query(BillingConfiguration).filter_by(organization_id=uk.org_id).one()
    config.company_name = "NA"
    uk.db.commit()

    def headed(pdf, name="Zoiko Test UK Ltd"):
        assert pdf.splitlines()[0].strip() == name, pdf[:200]
        assert "NA" not in [ln.strip() for ln in pdf.splitlines()] and "NA via" not in pdf and "from NA" not in pdf, pdf

    headed(download(uk, "invoices", inv_id), "ZOIKO TEST UK LTD")             # the name is in capitals there (item 397)

    note = propose(uk, inv_id, "0.5")
    headed(download(uk, "credit-notes", note["credit_note_id"]))
    ok(uk.as_("finance").post(f"{CN}/{note['credit_note_id']}/approve", params={"reason": "Checked against the order"}))
    ok(uk.as_("maker").post(f"{CN}/{note['credit_note_id']}/issue", params={"apply": True}))

    item = ok(c.get(f"{INV}/{inv_id}/items"))[0]
    debit = ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/debit-notes", json={
        "lines": [{"invoice_item_id": item["id"], "net_amount": "10.00"}], "reason": "Additional usage"}), 201)
    headed(download(uk, "debit-notes", debit["id"]))

    c = uk.as_("maker")
    q = ok(c.post(QUO, json={"customer_id": cust["id"], "seller_entity_id": uk.uk1.id, "currency": "GBP",
                             "valid_until": (TODAY + timedelta(days=30)).isoformat()}), 201)
    ok(c.post(f"{QUO}/{q['id']}/items/bulk", json={"items": lines(uk, ("SaaS", "100.00", "1"))}), 201)
    ok(c.post(f"{QUO}/{q['id']}/recalculate"))
    ok(c.post(f"{QUO}/{q['id']}/send"))
    headed(uk.mails[-1].pdf)

    pay(uk, cust, inv_id, "10.00")                                         # the receipt is an email
    refund = Refund(organization_id=uk.org_id, customer_id=cust["id"], invoice_id=inv_id, refund_number="REF-1", amount=D("5"),
                    currency="GBP", refund_method=RefundMethod.BANK_TRANSFER, refund_type=RefundType.PARTIAL,
                    reason="Goodwill")
    uk.db.add(refund)
    uk.db.flush()
    headed(pdf_text(generate_refund_pdf(refund, uk.db.get(BillingCustomer, cust["id"]), config, db=uk.db)))

    assert len(uk.mails) >= 4
    for mail in uk.mails[1:]:                                              # credit note, quotation, receipt
        assert mail.sender.startswith("Zoiko Test UK Ltd"), mail.sender
        assert "from NA" not in mail.subject and "by NA" not in mail.subject and "Zoiko Test UK Ltd" in mail.text, mail.text


# ── 102: a refund's and a write-off's Download is the PDF its email attaches ─────────────────────────────────────

REF, WO = "/billing/refunds", "/billing/write-offs"


def named_na(w):
    from app.modules.billing.models import BillingConfiguration

    w.uk1.display_name = "NA"
    w.db.query(BillingConfiguration).filter_by(organization_id=w.org_id).one().company_name = "NA"
    w.db.commit()


def saved_pdf(w, path, who="maker"):
    from tests.privacy.test_uk_vat_full_check import pdf_text

    r = w.as_(who).get(f"{path}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf", r.text
    assert "attachment" in r.headers["content-disposition"] and r.headers["cache-control"] == "no-store"
    return pdf_text(r.content)


def refunded(w, cust, amount, currency="GBP", **source):
    """Proposed by the maker, approved by the Finance Approver, paid back; completing it sends the email."""
    rid = ok(w.as_("maker").post(REF, json={"customer_id": cust["id"], "refund_type": "partial", "amount": amount, "currency": currency,
                                            "refund_method": "bank_transfer", "reason": "Service cancelled", **source}), 201)["id"]
    ok(w.as_("maker").post(f"{REF}/{rid}/submit", json={}))
    before = saved_pdf(w, f"{REF}/{rid}")
    ok(w.as_("finance").post(f"{REF}/{rid}/approve", json=WHY))
    ok(w.as_("maker").post(f"{REF}/{rid}/process", json={}))
    ok(w.as_("maker").post(f"{REF}/{rid}/complete"))
    w.db.expire_all()
    return f"{REF}/{rid}", before


def written_off(w, cust, inv_id, amount, currency="GBP"):
    wid = ok(w.as_("maker").post(WO, json={"customer_id": cust["id"], "invoice_id": inv_id, "write_off_type": "bad_debt",
                                           "amount": amount, "currency": currency, "reason": "Cannot be collected"}), 201)["id"]
    ok(w.as_("maker").post(f"{WO}/{wid}/submit", json={}))
    ok(w.as_("finance").post(f"{WO}/{wid}/approve", json=WHY))
    ok(w.as_("maker").post(f"{WO}/{wid}/execute"))
    w.db.expire_all()
    return f"{WO}/{wid}"


def is_uk1s(pdf):
    assert pdf.splitlines()[0].strip() == "Zoiko Test UK Ltd", pdf[:300]
    seller_is_uk1(pdf)
    assert "VAT No. GB123456789" in flat(pdf) and "Your Company" not in pdf, pdf


@pytest.mark.parametrize("source", ["payment", "invoice", "credit_note"])
def test_102_a_downloaded_refund_is_the_emailed_one_and_names_the_legal_company(uk, source):
    from app.modules.billing.models import Payment, PaymentAllocation

    named_na(uk)
    cust = customer(uk)
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1")])
    pay(uk, cust, inv_id, "120.00")
    payment = uk.db.query(Payment).filter_by(organization_id=uk.org_id).one()
    if source == "credit_note":
        cn_id = propose(uk, inv_id)["credit_note_id"]
        ok(uk.as_("finance").post(f"{CN}/{cn_id}/approve", params=WHY))
        ok(uk.as_("maker").post(f"{CN}/{cn_id}/issue"))
        ids = {"credit_note_id": cn_id}
    else:
        ids = {"payment_id": payment.id} if source == "payment" else {"invoice_id": inv_id}
    mails = len(uk.mails)
    path, before = refunded(uk, cust, "120.00", **ids)
    if source == "payment":                                 # paid back in full: the payment no longer says which invoice it paid
        assert uk.db.query(PaymentAllocation).filter_by(payment_id=payment.id).count() == 0
    assert len(uk.mails) == mails + 1
    pdf = saved_pdf(uk, path)
    assert pdf == uk.mails[-1].pdf
    is_uk1s(pdf)
    is_uk1s(before)
    mail_is_uk1(uk.mails[-1])


def test_102_a_downloaded_write_off_is_the_emailed_one_and_names_the_legal_company(uk):
    named_na(uk)
    cust = customer(uk)
    inv_id = sent(uk, cust, [("SaaS", "100.00", "1")])
    path = written_off(uk, cust, inv_id, "120.00")
    pdf = saved_pdf(uk, path, "finance")
    assert pdf == uk.mails[-1].pdf
    is_uk1s(pdf)
    mail_is_uk1(uk.mails[-1])


def test_102_manual_tax_prints_billing_settings_like_its_invoice(uk):
    from app.modules.billing.models import Payment

    cust = manual_customer(uk)
    inv_id = manual_invoice(uk, cust)
    p = ok(uk.as_("maker").post("/billing/payments", json={"customer_id": cust["id"], "amount": "180.00", "currency": "INR",
                                                          "payment_type": "manual", "payment_date": TODAY.isoformat()}), 201)
    ok(uk.as_("maker").post(f"/billing/payments/{p['id']}/allocate", json={"invoice_id": inv_id, "amount": "180.00"}), 201)
    uk.db.expire_all()
    assert uk.db.query(Payment).count() == 1
    refund, _ = refunded(uk, cust, "180.00", "INR", payment_id=p["id"])
    refund_mail = uk.mails[-1].pdf
    write_off = written_off(uk, cust, manual_invoice(uk, cust), "1180.00", "INR")
    billed = flat(download(uk, "invoices", inv_id))
    for path, mail in ((refund, refund_mail), (write_off, uk.mails[-1].pdf)):
        pdf = saved_pdf(uk, path)
        assert pdf == mail and pdf.splitlines()[0].strip() == "Zoiko Test India Pvt Ltd"
        for part in ("12 MG Road", "accounts@india.example.com, +91 80 5550 0100", "https://india.example.com", "GSTIN: 29ABCDE1234F1Z5"):
            assert part in flat(pdf) and part in billed, (part, pdf, billed)


def test_102_between_two_companies_a_refund_follows_billed_by_and_never_guesses(uk):
    from app.modules.billing.models import Refund
    from app.modules.billing.services.issuing_company import issuer_branding

    cust = customer(uk)
    refund = Refund(organization_id=uk.org_id, customer_id=cust["id"], currency="GBP")
    assert issuer_branding(uk.db, uk.org_id, refund) == {}                  # no invoice at all: the default company, manual tax
    sent(uk, cust, [("SaaS", "100.00", "1")])
    assert issuer_branding(uk.db, uk.org_id, refund)["company_name"] == "Zoiko Test UK Ltd"
    manual_invoice(uk, cust, currency="GBP")
    assert issuer_branding(uk.db, uk.org_id, refund) == {}
    ok(uk.as_("maker").put(f"{CUS}/{cust['id']}", json={"billed_by_entity_id": uk.uk1.id}))
    assert issuer_branding(uk.db, uk.org_id, refund)["company_name"] == "Zoiko Test UK Ltd"


def test_102_another_organization_cannot_download_them(uk):
    from app.modules.auth.models import UserRole
    from tests.conftest import make_organization
    from tests.test_tax_phase3b_packs import _user

    cust = customer(uk)
    path = written_off(uk, cust, sent(uk, cust, [("SaaS", "100.00", "1")]), "120.00")
    other = make_organization(uk.db, code="OTHER", name="Other Org")
    _user(uk.db, "outsider@example.com", UserRole.BILLING_ADMIN, other.id)
    uk.db.commit()
    assert uk.as_("outsider").get(f"{path}/pdf").status_code == 404
    assert uk.as_("outsider").get(f"{REF}/999999/pdf").status_code == 404
