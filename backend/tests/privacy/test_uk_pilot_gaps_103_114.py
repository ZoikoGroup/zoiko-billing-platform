"""UK pilot evidence-pack gaps, items 105 to 114 (29 Dec 2026). Item 103 is in test_uk_pilot_evidence.py (T20). Same world and
same rules: everything through the API, by the right people, on PostgreSQL."""
from datetime import timedelta
from decimal import Decimal

import pytest

from app.modules.auth.models import PlatformRole, User
from app.modules.billing.models import CreditNote, Payment, PaymentAllocation, Product, Refund
from app.modules.billing.services.pdf_service import _amount_in_words
from app.modules.tax.classification_service import STANDARD_RATE_WARNING
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion
from tests.privacy.test_credit_note_flow import REF, manual_customer, propose, refunded
from tests.privacy.test_uk_pilot_evidence import Many, SAAS, _still_open, held, refused, snapshot
from tests.privacy.test_uk_vat_full_check import (  # noqa: F401
    CN, CS, CUS, INV, IS_PG, PAY, T, TODAY, WHY, _credit, customer, db_session, download, draft, flat, invoice, ok, pay, sent,
    template, uk, x,
)

pytestmark = [pytest.mark.skipif(not IS_PG, reason="needs a local PostgreSQL in BILLING_DATABASE_URL (CI has one)"),
              pytest.mark.usefixtures("fixed_fx_rate")]
D = Decimal
KEY = {"Idempotency-Key": "press-1"}


# ── 105, 106: what a credit note says ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("quantity,fraction,kind,qty", [
    ("1", "1", "Full credit", "1"), ("1", "0.5", "Partial credit", "50% of 1"), ("4", "1", "Full credit", "4"),
    ("4", "0.5", "Partial credit", "2"), ("100", "0.3333", "Partial credit", "33.33% of 100")])
def test_105_106_a_credit_note_says_full_or_partial_and_how_much(uk, quantity, fraction, kind, qty):
    inv_id = sent(uk, customer(uk), [("SaaS", "100.00", quantity)])
    note = _credit(uk, inv_id, fraction)
    pdf = flat(download(uk, "credit-notes", note["credit_note_id"]))
    assert kind in pdf and f"SaaS {qty} 20%" in pdf, pdf


def test_105_a_note_stored_earlier_with_the_wrong_word_prints_the_right_one(uk):
    from app.modules.billing.models import CreditNoteType

    note = _credit(uk, sent(uk, customer(uk), SAAS), "1")
    uk.db.get(CreditNote, note["credit_note_id"]).credit_note_type = CreditNoteType.PARTIAL_CREDIT
    uk.db.commit()
    assert "Full credit" in download(uk, "credit-notes", note["credit_note_id"])


# ── 107, 108: what a refund and a write-off say ──────────────────────────────────────────────────────────────────

def test_107_108_a_full_refund_names_the_payment_the_invoice_and_the_company_after_the_link_is_gone(uk):
    cust = customer(uk)
    first = sent(uk, cust, SAAS)
    p = ok(uk.as_("maker").post(PAY, json={"customer_id": cust["id"], "amount": "120.00", "currency": "GBP", "payment_type": "manual",
                                           "payment_date": TODAY.isoformat(), "transaction_id": "BACS 4711"}), 201)
    ok(uk.as_("maker").post(f"{PAY}/{p['id']}/allocate", json={"invoice_id": first, "amount": "120.00"}), 201)
    path, _ = refunded(uk, cust, "120.00", payment_id=p["id"])
    refund = uk.db.query(Refund).one()
    assert uk.db.query(PaymentAllocation).count() == 0 and refund.seller_entity_id == uk.uk1.id
    assert refund.paid_invoice_ids == [first]
    # Two companies have now billed this customer: worked out afresh, the issuer would be nobody's.
    from app.modules.billing.models import Invoice

    primary = next(e for e in ok(uk.as_("admin").get(f"{T}/legal-entities"))["items"] if e["entity_code"] == "PRIMARY")
    other = sent(uk, cust, SAAS)
    uk.db.get(Invoice, other).seller_entity_id = primary["id"]
    uk.db.commit()
    from tests.privacy.test_uk_vat_full_check import pdf_text

    pdf = flat(pdf_text(uk.as_("maker").get(f"{path}/pdf").content))
    assert "Zoiko Test UK Ltd" in pdf and "India" not in pdf, pdf
    assert "reference BACS 4711" in pdf and "£120.00" in pdf and invoice(uk, first)["invoice_number"] in pdf, pdf
    assert "Payment refunded" in pdf and "#" not in pdf.replace("Reference #", ""), pdf


# ── 109: VAT typed by hand ───────────────────────────────────────────────────────────────────────────────────────

def _manual_company(w, country, **over):
    return ok(w.as_("admin").post(f"{T}/legal-entities", json={
        "entity_code": f"M{country}", "legal_name": f"Manual {country} Ltd", "country_code": country,
        "address_line1": "1 Plain Street", "city": "Town", "postal_code": "EC1A 1AA", **over}), 201)["id"]


def _manual_draft(w, seller, rate, currency="GBP"):
    who = f"Buyer {rate} {currency} {seller}"
    cust = manual_customer(w, currency=currency, company_name=who, display_name=who,
                           email=f"{who.replace(' ', '.').lower()}@example.com")
    inv = ok(w.as_("maker").post(INV, json={"customer_id": cust["id"], "issue_date": TODAY.isoformat(), "seller_entity_id": seller,
                                            "due_date": (TODAY + timedelta(days=30)).isoformat(), "currency": currency}), 201)
    r = w.as_("maker").put(f"{INV}/{inv['id']}/items", json={"items": [{
        "line_number": 1, "description": "Work", "quantity": "1", "unit_price": "100.00", "tax_percentage": rate}]})
    return inv["id"], r


def test_109_a_uk_company_on_manual_tax_needs_a_vat_number_to_charge_vat(uk):
    from app.modules.billing.models import InvoiceItem

    seller = _manual_company(uk, "GB")
    inv_id, r = _manual_draft(uk, seller, "20")
    assert r.status_code == 400 and "no VAT number" in r.json()["message"], r.text
    inv_id, r = _manual_draft(uk, seller, "0")
    ok(r)
    # VAT that reached the draft another way (a default rate, an older draft) is stopped at issue
    item = uk.db.query(InvoiceItem).filter_by(invoice_id=inv_id).one()
    item.tax_percentage, item.tax_amount = D("20"), D("20")
    uk.db.commit()
    refused(uk, inv_id, "no VAT number")
    item.tax_percentage, item.tax_amount = D("0"), D("0")
    uk.db.commit()
    ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize"))                       # no VAT, no number needed


def test_109_with_a_vat_number_and_in_other_countries_nothing_changes(uk):
    for country, currency, extra in (("GB", "GBP", {"primary_tax_id": "GB987654321", "primary_tax_id_type": "VAT"}),
                                     ("DE", "EUR", {})):
        inv_id, r = _manual_draft(uk, _manual_company(uk, country, **extra), "20", currency)
        ok(r)
        ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize"))


# ── 110: request keys ────────────────────────────────────────────────────────────────────────────────────────────

def test_110_a_retried_send_sends_one_email_and_send_again_sends_another(uk):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    url = f"{INV}/{inv_id}/send-email"
    before = len(uk.mails)
    first = ok(uk.as_("maker").post(url, headers=KEY))
    assert ok(uk.as_("maker").post(url, headers=KEY)) == first and len(uk.mails) == before + 1
    ok(uk.as_("maker").post(url, headers={"Idempotency-Key": "press-2"}))
    assert len(uk.mails) == before + 2


def test_110_a_failed_send_gives_its_key_back(uk, monkeypatch):
    inv_id, _ = draft(uk, customer(uk), SAAS)
    url = f"{INV}/{inv_id}/send-email"
    with monkeypatch.context() as mp:
        mp.setattr("app.services.email_service.send_invoice_email", lambda *a, **k: False)
        assert 400 <= uk.as_("maker").post(url, headers=KEY).status_code < 500
    ok(uk.as_("maker").post(url, headers=KEY))                                # the same key works now


def test_110_a_payment_recorded_twice_with_one_key_is_one_payment(uk):
    cust = customer(uk)
    body = {"customer_id": cust["id"], "amount": "120.00", "currency": "GBP", "payment_type": "manual",
            "payment_date": TODAY.isoformat()}
    out = Many(uk).post((PAY, body, KEY), (PAY, body, KEY))                    # at once, no bank reference
    assert [r.status_code for r in out] == [201, 201] and out[0].json()["id"] == out[1].json()["id"], [r.text for r in out]
    assert ok(uk.as_("maker").post(PAY, json=body, headers=KEY), 201)["id"] == out[0].json()["id"]
    changed = uk.as_("maker").post(PAY, json={**body, "amount": "60.00"}, headers=KEY)
    assert changed.status_code == 409 and changed.json()["error"] == "IDEMPOTENCY_KEY_REUSED"
    assert uk.db.query(Payment).count() == 1
    ok(uk.as_("maker").post(PAY, json=body), 201)                              # no key: as before
    assert uk.db.query(Payment).count() == 2


def test_110_a_partial_credit_sent_twice_with_one_key_is_one_request(uk):
    inv_id = sent(uk, customer(uk), SAAS)
    row = ok(uk.as_("maker").get(f"{INV}/{inv_id}/items"))[0]["id"]
    body = {"lines": [{"invoice_item_id": row, "fraction": "0.5"}], "reason": "Half cancelled"}
    url = f"{T}/invoices/{inv_id}/credit-notes"
    out = Many(uk).post((url, body, KEY), (url, body, KEY))
    assert [r.status_code for r in out] == [201, 201], [r.text for r in out]
    assert out[0].json()["credit_note_id"] == out[1].json()["credit_note_id"] and uk.db.query(CreditNote).count() == 1


def test_110_after_an_unexpected_error_the_key_is_not_reused_silently(uk, monkeypatch):
    from app.modules.billing.services import request_keys
    from app.modules.billing.services.payment_service import PaymentService

    monkeypatch.setattr(request_keys, "_WAIT_SECONDS", 0.1)
    body = {"customer_id": customer(uk)["id"], "amount": "1.00", "currency": "GBP", "payment_type": "manual",
            "payment_date": TODAY.isoformat()}
    with monkeypatch.context() as mp:
        def boom(*a, **k):
            raise RuntimeError("lost")

        mp.setattr(PaymentService, "record_payment", boom)
        assert uk.as_("maker").post(PAY, json=body, headers=KEY).status_code == 500
    r = uk.as_("maker").post(PAY, json=body, headers=KEY)
    assert r.status_code == 409 and "may have gone through" in r.json()["message"], r.text


# ── 111: pause UK ────────────────────────────────────────────────────────────────────────────────────────────────

PAUSE = "/api/v1/super-admin/tax-registry/market-pause/GB"


def test_111_pause_uk_stops_new_invoices_with_two_people_and_resume_opens_the_same_markets(uk, monkeypatch):
    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)   # MFA: tested on its own
    maker = uk.db.query(User).filter_by(platform_role=PlatformRole.TAX_REVIEWER).first()
    maker.email = "market.reviewer@example.com"
    uk.db.commit()
    why = {"reason": "Pilot paused by the Tax Lead"}
    cust = customer(uk)
    issued = sent(uk, cust, SAAS)
    before, pdf = snapshot(uk, issued), download(uk, "invoices", issued)
    ready, _ = draft(uk, cust, SAAS)
    V = TaxMarketAvailabilityVersion
    active = lambda: {v.transaction_class: (v.mode.name, v.gates) for v in uk.db.query(V).filter(V.status == "active")}  # noqa: E731
    uk.db.expire_all()
    was = active()

    assert ok(uk.as_("market.reviewer").get(PAUSE))["state"] == "OPEN"
    assert uk.as_("maker").post(f"{PAUSE}/request", json={"action": "pause", **why}).status_code == 403      # a tenant cannot
    assert uk.as_("market.reviewer").post(f"{PAUSE}/request", json={"action": "pause", "reason": "x"}).status_code in (400, 422)
    asked = ok(uk.as_("market.reviewer").post(f"{PAUSE}/request", json={"action": "pause", **why}), 201)
    assert asked["state"] == "OPEN" and len(asked["waiting"]["versions"]) == 4
    assert uk.as_("market.reviewer").post(f"{PAUSE}/request", json={"action": "pause", **why}).status_code == 409
    assert uk.as_("market.reviewer").post(f"{PAUSE}/decide", json={"approve": True, **why}).status_code == 403
    # turned down: nothing changes
    ok(uk.as_("market.publisher").post(f"{PAUSE}/decide", json={"approve": False, "reason": "Not needed today"}))
    uk.db.expire_all()
    assert active() == was

    ok(uk.as_("market.reviewer").post(f"{PAUSE}/request", json={"action": "pause", **why}), 201)
    done = ok(uk.as_("market.publisher").post(f"{PAUSE}/decide", json={"approve": True, **why}))
    assert done["state"] == "PAUSED" and done["waiting"] is None and done["paused_reason"] == why["reason"]
    assert {s["mode"] for s in done["sale_types"]} == {"SUSPENDED"} and len(done["sale_types"]) == 4
    refused(uk, ready)
    inv_id, q = draft(uk, cust, SAAS)
    held(uk, inv_id, q)
    _still_open(uk, issued, before, pdf)

    ok(uk.as_("market.reviewer").post(f"{PAUSE}/request", json={"action": "resume", "reason": "Pilot opened again"}), 201)
    assert ok(uk.as_("market.publisher").post(f"{PAUSE}/decide", json={"approve": True, "reason": "Pilot opened again"}))["state"] == "OPEN"
    uk.db.expire_all()
    assert active() == was                                                     # same modes, same gates and evidence
    ok(uk.as_("maker").post(f"{T}/invoices/{inv_id}/ensure-quote"))
    ok(uk.as_("maker").post(f"{INV}/{inv_id}/finalize"))


def test_111_one_person_with_both_roles_cannot_do_both(uk, monkeypatch):
    from app.modules.auth.models import UserPlatformRole

    monkeypatch.setattr("app.modules.tax.registry_router.require_tax_step_up", lambda *a, **k: None)
    person = uk.db.query(User).filter_by(email="market.publisher@example.com").one()
    uk.db.add(UserPlatformRole(user_id=person.id, platform_role=PlatformRole.TAX_REVIEWER))
    uk.db.commit()
    uk.db.expire_all()
    ok(uk.as_("market.publisher").post(f"{PAUSE}/request", json={"action": "pause", "reason": "Both hats on today"}), 201)
    r = uk.as_("market.publisher").post(f"{PAUSE}/decide", json={"approve": True, "reason": "Both hats on today"})
    assert r.status_code in (400, 403, 409) and "different person" in r.text, r.text
    assert ok(uk.as_("market.publisher").get(PAUSE))["state"] == "OPEN"


# ── 112: a product that may not be standard-rated ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name,description,code,warned", [
    ("Onboarding training", None, "SVC-STD", True), ("Starter pack", "A bundle of setup and support", "SVC-STD", True),
    ("Excel course", None, "SVC-STD", True), ("Consulting", "Advice on site", "SVC-STD", False),
    ("Support", "Included as a matter of course", "SVC-STD", False), ("Training portal", None, "DIG-STD", False)])
def test_112_the_approver_is_warned_and_can_still_approve_with_a_reason(uk, name, description, code, warned):
    uk.db.add(Product(organization_id=uk.org_id, name=name, code="P-112", description=description, default_price=10))
    uk.db.commit()
    tc = next(c for c in ok(uk.as_("maker").get(f"{CS}/tax-codes"))["items"] if c["code"] == code)
    pid = ok(uk.as_("maker").post(f"{CS}/products", json={"items": [{"product_id": uk.product(name).id,
                                                                     "tax_code_id": tc["tax_code_id"]}]}))["items"][0]["proposal_id"]
    row = next(c for c in ok(uk.as_("finance").get(f"{T}/product-classifications"))["items"] if c["id"] == pid)
    from app.modules.tax.finance_approvals_inbox import collect

    waiting = next(i for i in collect(uk.db, uk.org_id) if i["key"] == f"product_classification:{pid}")
    expected = STANDARD_RATE_WARNING if warned else None
    assert (row["warning"], waiting["warning"]) == (expected, expected)
    approve = f"{T}/product-classifications/{pid}/approve"
    assert uk.as_("finance").post(approve, json={"reason": "ok"}).status_code in (400, 422)
    assert ok(uk.as_("finance").post(approve, json=WHY))["warning"] is None      # decided: nothing left to warn about


# ── 113, 114: the receipt email and the amount in words ──────────────────────────────────────────────────────────

def test_113_the_receipt_email_has_no_empty_payment_method(uk):
    cust = customer(uk)
    pay(uk, cust, sent(uk, cust, SAAS), "120.00")
    mail = next(m for m in reversed(uk.mails) if "ayment received" in m.subject)
    assert "120.00" in mail.text and "Payment Method" not in mail.text and "{{" not in mail.html
    from app.services.email_service import send_payment_receipt_email

    send_payment_receipt_email("someone@example.com", "Someone", "PAY-77", "2026-12-29", "5.00", "GBP", payment_method="Bank transfer",
                               organization_id=uk.org_id, db=uk.db)
    assert "Payment Method Bank transfer" in uk.mails[-1].text


def test_114_an_invoice_with_the_design_before_397_says_the_amount_in_plain_words(uk, monkeypatch):
    """The design of item 397 has no amount in words; the invoices issued before it keep theirs."""
    monkeypatch.setattr("app.modules.billing.services.vat_invoice._design", lambda db, invoice: (False, False))
    assert "One hundred and twenty pounds only" in flat(download(uk, "invoices", sent(uk, customer(uk), SAAS)))


@pytest.mark.parametrize("amount,currency,words", [
    ("120", "GBP", "One hundred and twenty pounds only"), ("1", "GBP", "One pound only"), ("0.01", "GBP", "Zero pounds and one penny only"),
    ("1020.45", "USD", "One thousand and twenty dollars and forty-five cents only"), ("1000000", "EUR", "One million euros only"),
    ("118000", "INR", "One lakh eighteen thousand rupees only"), ("23000105.5", "INR", "Two crore thirty lakh one hundred and five rupees and fifty paise only"),
    ("100.5", "SEK", "One hundred SEK and 50/100 only"), ("-5", "GBP", "Minus five pounds only")])
def test_114_words(amount, currency, words):
    assert _amount_in_words(amount, currency) == words
