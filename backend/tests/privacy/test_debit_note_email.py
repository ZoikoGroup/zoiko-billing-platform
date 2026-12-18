"""Part 4 (next release): emailing a debit note, on the credit-note path: same permission (org admin / billing admin),
same ZB template family, PDF attached, one audit entry, own organization only, SMTP off behaves like credit notes."""
import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingAuditAction, BillingAuditLog, BillingCustomer
from tests.conftest import make_organization
from tests.privacy.test_india_documents import TAX, _debit, _ready  # noqa: F401
from tests.test_tax_india_einvoice import _cert_flags_off, fake, india, w  # noqa: F401  (fixtures)
from tests.test_tax_phase3a_governed import _user, finalize


def _note(india):
    issued = finalize(india, _ready(india))
    return issued, _debit(india, issued)


def _customer(india, note, email="buyer@example.test"):
    cust = india["db"].get(BillingCustomer, note.customer_id)
    cust.email = email
    india["db"].commit()
    return cust


def _audit(db, note):
    db.expire_all()
    return db.query(BillingAuditLog).filter(BillingAuditLog.entity_type == "DebitNote", BillingAuditLog.entity_id == note.id,
                                            BillingAuditLog.action == BillingAuditAction.SEND).all()


@pytest.fixture()
def sent(monkeypatch):
    calls = []

    def fake_send(email, template_name, context, **kw):
        calls.append({"email": email, "template": template_name, "context": context, **kw})
        return True

    monkeypatch.setattr("app.services.email_service.send_approval_email", fake_send)
    return calls


def test_a_billing_admin_emails_the_debit_note_with_the_pdf(india, fake, client_for, sent):
    _, note = _note(india)
    _customer(india, note)
    r = client_for(india["maker"]).post(f"{TAX}/debit-notes/{note.id}/send-email")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["debit_note_number"] == note.debit_note_number and body["email_delivered"] is True
    (call,) = sent
    assert call["template"] == "debit_note_issued.html" and call["event_name"] == "debit_note.issued"
    assert call["context"]["debit_note_number"] == note.debit_note_number
    ((filename, pdf),) = call["attachments"]
    assert filename.endswith(".pdf") and pdf.startswith(b"%PDF")


def test_the_send_is_audited_once_per_send(india, fake, client_for, sent):
    _, note = _note(india)
    _customer(india, note)
    client_for(india["maker"]).post(f"{TAX}/debit-notes/{note.id}/send-email")
    (entry,) = _audit(india["db"], note)
    assert entry.action.value == "send" and entry.new_values["email_delivered"] is True
    assert entry.organization_id == india["org"].id


def test_other_roles_cannot_send(india, fake, client_for, sent, db_session):
    _, note = _note(india)
    _customer(india, note)
    for role in (UserRole.FINANCE_APPROVER, UserRole.AUDITOR):
        user = _user(db_session, f"{role.value}@dn-mail.example", role, india["org"].id)
        assert client_for(user).post(f"{TAX}/debit-notes/{note.id}/send-email").status_code == 403
    assert not sent and not _audit(india["db"], note)


def test_another_tenant_gets_404_and_nothing_is_sent(india, fake, client_for, sent, db_session):
    _, note = _note(india)
    _customer(india, note)
    other = make_organization(db_session, code="DNMX", name="Other tenant")
    intruder = _user(db_session, "dnmx@example.com", UserRole.ORG_ADMIN, other.id)
    assert client_for(intruder).post(f"{TAX}/debit-notes/{note.id}/send-email").status_code == 404
    assert not sent and not _audit(india["db"], note)


def test_a_customer_without_an_email_is_a_400_like_credit_notes(india, fake, client_for, sent):
    _, note = _note(india)
    _customer(india, note, email="")
    r = client_for(india["maker"]).post(f"{TAX}/debit-notes/{note.id}/send-email")
    assert r.status_code == 400 and "valid email" in r.text
    assert not sent and not _audit(india["db"], note)


def test_a_voided_debit_note_is_not_emailed(india, fake, client_for, sent):
    _, note = _note(india)
    _customer(india, note)
    note.status = type(note.status).VOIDED
    india["db"].commit()
    assert client_for(india["maker"]).post(f"{TAX}/debit-notes/{note.id}/send-email").status_code == 400
    assert not sent


def test_email_off_smtp_blank_answers_200_with_delivered_false_like_credit_notes(india, fake, client_for, monkeypatch):
    from app.config import settings

    monkeypatch.setattr("app.services.email_service.time.sleep", lambda *_: None)      # no retry waits
    for name in ("SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD"):
        if hasattr(settings, name):
            monkeypatch.setattr(settings, name, "", raising=False)
    _, note = _note(india)
    _customer(india, note)
    r = client_for(india["maker"]).post(f"{TAX}/debit-notes/{note.id}/send-email")
    assert r.status_code == 200, r.text
    assert r.json()["email_delivered"] is False
    (entry,) = _audit(india["db"], note)
    assert entry.new_values["email_delivered"] is False
