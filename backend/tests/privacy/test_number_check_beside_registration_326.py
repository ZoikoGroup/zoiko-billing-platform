"""Item 326: a number check may be recorded while a new registration waits. It is a request of its own: shown on the registration's
card, decided separately (two audit rows), never by the person who recorded it, and kept when the registration is rejected."""
from datetime import date

import pytest

from app.modules.auth.models import UserRole
from app.modules.billing.models import BillingAuditAction, BillingAuditLog
from app.modules.tax import approval_advice, finance_approvals_inbox as inbox
from app.modules.tax.models import EntityTaxRegistration, TaxEvidenceFile
from app.modules.tax.tenant_tax_service import view_registration
from tests.privacy.test_less_manual_work_203_235 import WHY
from tests.test_tax_phase3b_packs import _user, build_world

TAX, APPROVALS = "/api/v1/tax", "/api/v1/approvals"
PDF = b"%PDF-1.4 what HMRC showed"


@pytest.fixture()
def w(db_session, client_for):
    w = build_world(db_session, org_code="NC326")
    r = client_for(w["admin"]).post(f"{TAX}/legal-entities", json={"entity_code": "UK2", "legal_name": "Albion Two Ltd", "country_code": "GB",
                                                                 "address_line1": "1 High Street", "city": "London", "postal_code": "N1 1AA"})
    assert r.status_code == 201, r.text
    client_for(w["admin"]).post(f"{TAX}/country-setup/GB/registration", json={"seller_entity_id": r.json()["id"], "registration_number": "123456789",
                                                                              "valid_from": "2026-01-01"})
    w["reg"] = w["db"].query(EntityTaxRegistration).filter_by(seller_entity_id=r.json()["id"]).one()
    assert (w["reg"].status.name, w["reg"].check_state) == ("PENDING", "pending")
    w["other_checker"] = _user(w["db"], "second@nc326.example", UserRole.FINANCE_APPROVER, w["org"].id)
    w["db"].commit()
    return w


def record(client, reg, name="Albion Two Ltd", address="1 High Street, London, N1 1AA"):
    return client.post(f"{TAX}/registrations/{reg.id}/number-check", files={"file": ("hmrc.pdf", PDF, "application/pdf")},
                       data={"checked_on": "2026-12-20", "result": "valid", "name": name, "address": address})


def cards(w):
    w["db"].expire_all()
    return {i["type"]: i for i in approval_advice.advise(w["db"], w["org"].id, inbox.collect(w["db"], w["org"].id)) if i["id"] == w["reg"].id
            and i["type"] in ("registration", "number_check")}


def decide(client, w, kind, yes=True, **body):
    return client.post(f"{APPROVALS}/{kind}/{w['reg'].id}/{'approve' if yes else 'reject'}", json={"reason": WHY, **body})


def decisions(w):
    return [(r.action, r.new_values) for r in w["db"].query(BillingAuditLog).filter(
        BillingAuditLog.entity_type == "EntityTaxRegistration", BillingAuditLog.entity_id == w["reg"].id,
        BillingAuditLog.action.in_([BillingAuditAction.APPROVE, BillingAuditAction.REJECT])).order_by(BillingAuditLog.id)]


def test_the_approver_sees_the_check_on_the_registrations_card(w, client_for):
    assert [f["text"] for f in cards(w)["registration"]["advice"]["flags"] if f["key"] == "number_check"] == ["No number check recorded yet"]
    assert record(client_for(w["admin"]), w["reg"], name="Another Trader Ltd").status_code == 200
    both = cards(w)
    assert set(both) == {"registration", "number_check"}
    line = next(d["new"] for d in both["registration"]["diff"] if d["field"] == "Number check")
    assert "Valid" in line and "Another Trader Ltd" in line and line.endswith("(waits for its own decision)")
    for c in both.values():
        assert any(f["text"].startswith("Differs: name.") for f in c["advice"]["flags"])
    assert "123456789" not in str(both)
    assert w["reg"].verification_response is None and w["reg"].status.name == "PENDING"         # nothing took effect
    assert record(client_for(w["admin"]), w["reg"]).status_code == 400                           # one waiting check at a time
    assert client_for(w["checker"]).get(f"{TAX}/registrations/{w['reg'].id}/number-check/file").content == PDF


@pytest.mark.parametrize("first,second", [("registration", "number_check"), ("number_check", "registration")])
def test_two_decisions_in_either_order_and_two_audit_rows(w, client_for, first, second):
    record(client_for(w["admin"]), w["reg"])
    checker = client_for(w["checker"])
    for kind in (first, second):
        r = decide(checker, w, kind, version=cards(w)[kind]["version"])
        assert r.status_code == 200, r.text
    assert cards(w) == {}
    reg = w["reg"]
    assert (reg.status.name, reg.check_state, reg.verification_status.name) == ("ACTIVE", "approved", "VERIFIED")
    assert view_registration(reg)["number_check"]["name"] == "Albion Two Ltd" and view_registration(reg)["number_check_beside"] is None
    said = decisions(w)
    assert len(said) == 2 and sorted("number_check" in v for _a, v in said) == [False, True]
    decided = {h["type"]: h["status"] for h in inbox.history(w["db"], w["org"].id) if h["id"] == reg.id and h["type"] in ("registration", "number_check")}
    assert decided == {"registration": "approved", "number_check": "approved"}


def test_approving_one_leaves_the_other_waiting(w, client_for):
    record(client_for(w["admin"]), w["reg"])
    assert decide(client_for(w["checker"]), w, "registration").status_code == 200
    assert set(cards(w)) == {"number_check"} and w["reg"].status.name == "ACTIVE" and w["reg"].verification_response is None


def test_the_recorder_cannot_approve_their_own_check(w, client_for):
    assert record(client_for(w["checker"]), w["reg"]).status_code == 200                          # a Finance Approver recorded it
    before = w["db"].query(BillingAuditLog).count()
    assert decide(client_for(w["checker"]), w, "number_check").status_code == 403
    assert decide(client_for(w["admin"]), w, "number_check").status_code == 403                   # not a Finance Approver, and the registration's maker
    assert set(cards(w)) == {"registration", "number_check"} and w["reg"].verification_response is None
    assert w["db"].query(BillingAuditLog).filter(BillingAuditLog.action == BillingAuditAction.APPROVE, BillingAuditLog.entity_id == w["reg"].id,
                                                 BillingAuditLog.entity_type == "EntityTaxRegistration").count() == 0 and before
    assert decide(client_for(w["other_checker"]), w, "number_check").status_code == 200
    assert w["reg"].id and view_registration(w["db"].get(EntityTaxRegistration, w["reg"].id))["number_check"]["result"] == "valid"


def test_a_rejected_registration_keeps_the_check_as_history(w, client_for):
    record(client_for(w["admin"]), w["reg"])
    checker = client_for(w["checker"])
    assert decide(checker, w, "registration", yes=False).status_code == 200
    assert cards(w) == {}                                                                        # nothing left to decide
    kept = view_registration(w["reg"])["number_check_beside"]
    assert (kept["state"], kept["name"], kept["filename"]) == ("registration_rejected", "Albion Two Ltd", "hmrc.pdf")
    assert w["db"].query(TaxEvidenceFile).filter_by(organization_id=w["org"].id, filename="hmrc.pdf").count() == 1
    assert checker.get(f"{TAX}/registrations/{w['reg'].id}/number-check/file").content == PDF
    assert w["reg"].verification_response is None and w["reg"].status.name == "PENDING"
    assert decide(checker, w, "number_check").status_code == 409
    assert record(client_for(w["admin"]), w["reg"]).status_code == 400                           # the number is recorded again first


def test_a_newer_check_wins_over_the_one_of_a_registration_that_was_turned_down(w, client_for):
    record(client_for(w["admin"]), w["reg"], name="Old Name Ltd")
    decide(client_for(w["checker"]), w, "registration", yes=False)
    from app.modules.tax import number_check
    from app.modules.tax.models import RegistrationStatus
    from app.modules.tax.tenant_tax_service import TenantTaxService

    assert number_check._newest(w["reg"])["name"] == "Old Name Ltd"
    TenantTaxService(w["db"]).update_registration(w["org"].id, w["admin"].id, w["reg"].id, status=RegistrationStatus.ACTIVE)   # asked again
    assert decide(client_for(w["checker"]), w, "registration").status_code == 200
    assert record(client_for(w["admin"]), w["reg"], name="New Name Ltd").status_code == 200
    w["db"].expire_all()
    assert number_check._newest(w["reg"])["name"] == "New Name Ltd"
    assert decide(client_for(w["checker"]), w, "registration").status_code == 200
    w["db"].expire_all()
    assert number_check._newest(w["reg"])["name"] == view_registration(w["reg"])["number_check"]["name"] == "New Name Ltd"
    assert view_registration(w["reg"])["number_check_beside"]["name"] == "Old Name Ltd"          # still there as history


def test_a_rejected_check_stays_as_history_and_the_registration_still_waits(w, client_for):
    record(client_for(w["admin"]), w["reg"])
    assert decide(client_for(w["checker"]), w, "number_check", yes=False).status_code == 200
    assert set(cards(w)) == {"registration"} and w["reg"].verification_response is None
    assert view_registration(w["reg"])["number_check_beside"]["state"] == "rejected"
    assert record(client_for(w["admin"]), w["reg"]).status_code == 200                           # a new check may be recorded


def test_a_later_change_does_not_lose_the_waiting_check(w, client_for):
    record(client_for(w["admin"]), w["reg"])
    decide(client_for(w["checker"]), w, "registration")
    from app.modules.tax.tenant_tax_service import TenantTaxService

    TenantTaxService(w["db"]).update_registration(w["org"].id, w["admin"].id, w["reg"].id, valid_to=date(2030, 1, 1))
    assert set(cards(w)) == {"registration", "number_check"}
    assert decide(client_for(w["checker"]), w, "registration").status_code == 200
    assert w["reg"].valid_to == date(2030, 1, 1) and set(cards(w)) == {"number_check"}


def test_another_organization_cannot_decide_or_read_it(w, client_for):
    from tests.conftest import make_organization

    record(client_for(w["admin"]), w["reg"])
    other = make_organization(w["db"], code="NCX")
    stranger = _user(w["db"], "fa@ncx.example", UserRole.FINANCE_APPROVER, other.id)
    w["db"].commit()
    assert decide(client_for(stranger), w, "number_check").status_code == 404
    assert client_for(stranger).get(f"{TAX}/registrations/{w['reg'].id}/number-check/file").status_code == 404
