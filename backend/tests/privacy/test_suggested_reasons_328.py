"""Item 328 (30 Dec 2026): a suggested reason says what the records say, holds masked numbers only and nothing of another
organization; asking for one saves nothing; and the audit log says whether it was used unchanged, edited, or not used."""
import json
import re

import pytest

from app.core import rollout, smart_reason
from app.modules.billing.models import BillingAuditLog, CreditNote
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditLog
from app.modules.tax import reason_help
from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity
from tests.privacy.test_less_manual_work_203_235 import WHY, _ask_move, _ready_company, w  # noqa: F401
from tests.test_fa_inbox import _credit_note, world  # noqa: F401
from tests.test_rollout_controls import world as rollout_world  # noqa: F401
from tests.test_tax_phase2_policy import registration, w as policy_w  # noqa: F401

HELP, STAFF_HELP = "/api/v1/reason-help", "/api/v1/super-admin/reason-help"
H = smart_reason.HEADER


@pytest.fixture()
def cn(request, db_session):
    """The inbox's own world: one organization with a Finance Approver, another one next to it."""
    from tests import test_fa_inbox, test_tax_phase2_policy

    monkeypatch = request.getfixturevalue("monkeypatch")
    return test_fa_inbox.world.__wrapped__(test_tax_phase2_policy.w.__wrapped__(db_session), monkeypatch)


def ask(client, url=HELP, **params):
    r = client.get(url, params=params)
    assert r.status_code == 200, r.text
    return r.json()


def said(db, entity_type, entity_id):
    db.expire_all()
    rows = db.query(BillingAuditLog).filter_by(entity_type=entity_type, entity_id=entity_id).order_by(BillingAuditLog.id.desc()).all()
    return next(((r.new_values or {}).get(smart_reason.KEY) for r in rows if (r.new_values or {}).get(smart_reason.KEY)), None)


def test_an_approval_repeats_the_cards_facts_and_never_the_customer_or_typed_words(cn, client_for):
    c = _credit_note(cn)
    cn["cust"].company_name = cn["cust"].display_name = "Private Person"
    c.reason = "Private Person moved to 1 Hidden Lane"
    cn["db"].commit()
    out = ask(client_for(cn["approver"]), action="approve", type="credit_note", id=c.id)
    assert out["suggestion"] == "Checked: credit note CN-1, GBP 100.00. Looks routine."
    c.reason = "Goodwill"
    cn["db"].commit()
    assert ask(client_for(cn["approver"]), action="approve", type="credit_note", id=c.id)["suggestion"].endswith("Flags reviewed: a short reason on the request.")


def test_asking_saves_nothing_and_decides_nothing(cn, client_for):
    c = _credit_note(cn)
    before = cn["db"].query(BillingAuditLog).count()
    ask(client_for(cn["approver"]), action="approve", type="credit_note", id=c.id)
    cn["db"].expire_all()
    assert cn["db"].get(CreditNote, c.id).status.name == "DRAFT" and cn["db"].query(BillingAuditLog).count() == before


@pytest.mark.parametrize("picked,edit,use", [("1", "", "suggested, used as-is"), ("1", " Called the customer too.", "suggested, edited"), ("0", None, "typed")])
def test_the_audit_says_how_the_reason_was_written(cn, client_for, picked, edit, use):
    c = _credit_note(cn)
    client = client_for(cn["approver"])
    out = ask(client, action="approve", type="credit_note", id=c.id)
    reason = "Agreed with the customer on the phone" if edit is None else out["suggestion"] + edit
    r = client.post(f"/api/v1/approvals/credit_note/{c.id}/approve", json={"reason": reason}, headers={H: f"{out['token']}.{picked}"})
    assert r.status_code == 200, r.text
    assert said(cn["db"], "CreditNote", c.id) == {"action": "approve:credit_note", "use": use}


def test_unchanged_is_checked_here_and_a_forged_or_missing_token_is_ignored(cn, client_for):
    client = client_for(cn["approver"])
    for n, header in enumerate((None, "nonsense", "a.b.1", smart_reason.token("approve:credit_note", "Another text")[:-1] + "x.1")):
        c = _credit_note(cn, number=f"CN-{n}")
        r = client.post(f"/api/v1/approvals/credit_note/{c.id}/approve", json={"reason": "Checked with the delivery log"}, headers={H: header} if header else {})
        assert r.status_code == 200, r.text
        assert said(cn["db"], "CreditNote", c.id) is None
    c = _credit_note(cn, number="CN-9")                       # the browser says "picked", the text says otherwise
    client.post(f"/api/v1/approvals/credit_note/{c.id}/approve", json={"reason": "Something else entirely"},
                headers={H: smart_reason.token("approve:credit_note", "Checked: it.") + ".1"})
    assert said(cn["db"], "CreditNote", c.id)["use"] == "suggested, edited"


def test_my_last_three_reasons_are_mine_for_this_action_and_never_an_old_suggestion(cn, client_for):
    client = client_for(cn["approver"])
    typed = ["First reason of mine", "Second reason of mine", "Third reason of mine", "Fourth reason of mine", "VAT number GB123456789 is right"]
    for n, reason in enumerate(typed + [None]):
        c = _credit_note(cn, number=f"CN-{n}")
        out = ask(client, action="approve", type="credit_note", id=c.id)
        client.post(f"/api/v1/approvals/credit_note/{c.id}/approve", json={"reason": reason or out["suggestion"]}, headers={H: out["token"] + (".0" if reason else ".1")})
    c = _credit_note(cn, number="CN-X")
    params = dict(action="approve", type="credit_note", id=c.id)
    assert ask(client, **params)["recent"] == typed[3:0:-1]                           # not the suggestion, not the one with a full number
    assert ask(client_for(cn["fa2"]), **params)["recent"] == []                       # another person's
    assert ask(client_for(cn["admin"]), action="request", type="refund")["recent"] == []   # another action


def test_another_organization_and_other_roles_get_nothing(cn, client_for):
    theirs = _credit_note(cn, org="other", creator="other_user", cust="cust_b", number="CN-B")
    r = client_for(cn["approver"]).get(HELP, params={"action": "approve", "type": "credit_note", "id": theirs.id})
    assert r.status_code == 404 and "CN-B" not in r.text
    assert client_for(cn["proposer"]).get(HELP, params={"action": "approve", "type": "credit_note", "id": 1}).status_code == 403
    r = client_for(cn["admin"]).get(HELP, params={"action": "request", "type": "open_setup", "id": cn["other_entity"].id})
    assert r.status_code == 404
    for u in ("approver", "admin", "proposer"):
        assert client_for(cn[u]).get(STAFF_HELP, params={"action": "approve", "type": "activation", "id": 1}).status_code == 403


def test_a_registration_shows_only_the_last_four_characters(cn, client_for):
    reg = registration(cn, held=True)
    text = ask(client_for(cn["approver"]), action="approve", type="registration", id=reg.id)["suggestion"]
    assert "••••6789" in text and "123456789" not in text
    assert "no number check recorded yet" in text and "no certificate attached" in text


def test_the_second_check_masks_numbers_and_drops_addresses():
    safe = reason_help._safe("GB 123 4567 89, 80 000 000 001, 27ABCDE1234F1Z5 and me@example.com on 30 Dec 2026 for INV/2026/00012 and INV-2026-00012")
    assert not re.search(r"4567|000 000|ABCDE|@", safe) and "30 Dec 2026" in safe and "INV/2026/00012 and INV-2026-00012" in safe


def test_a_move_lists_the_records_and_is_audited_at_every_step(w, client_for):  # noqa: F811
    db, admin = w["db"], client_for(w["admin"])
    eid = _ready_company(w, admin)
    e = db.get(SellerLegalEntity, eid)
    text = ask(admin, action="request", type="regime_migration", id=eid)["suggestion"]
    reg = db.query(EntityTaxRegistration).filter_by(seller_entity_id=eid).first()
    assert text.startswith(f"{e.legal_name} ({e.entity_code}) moves to governed ")
    assert f"registration ••••{reg.registration_number_last4}" in text and reg.registration_number not in text
    assert re.search(r"\d+ sale types? approved, \d+ products? with approved tax codes", text) and "dry run" not in text
    assert "dry run: " in ask(admin, action="request", type="regime_migration", id=eid, dry_run=True)["suggestion"]
    move = _ask_move(w, eid)
    fa = client_for(w["checker"])
    out = ask(fa, action="approve", type="regime_migration", id=move.id)
    assert "dry run: " in out["suggestion"] and "Flags reviewed:" in out["suggestion"]
    r = fa.post(f"/api/v1/approvals/regime_migration/{move.id}/approve", json={"reason": out["suggestion"]}, headers={H: out["token"] + ".1"})
    assert r.status_code == 200, r.text
    assert said(db, "TenantRegimeMigration", move.id)["use"] == "suggested, used as-is"
    staff = ask(client_for(w["tta"]), STAFF_HELP, action="approve", type="regime_migration", id=move.id)
    assert staff["suggestion"].startswith("Checked: ") and reg.registration_number not in json.dumps(staff)


def test_rollout_suggests_counts_and_the_platform_chain_stays_valid(rollout_world, client_for):  # noqa: F811
    x = rollout_world
    db, client = x["db"], client_for(x["p1"])
    out = ask(client, STAFF_HELP, action="request", type="rollout", id=x["a"].id, flag="debit_note.approval", mode="audit")
    assert "from off to audit for Rollout A." in out["suggestion"] and "0 actions" in out["suggestion"] and "Rollout B" not in out["suggestion"]
    several = client.get(STAFF_HELP, params={"action": "request", "type": "rollout", "id": [x["a"].id, x["b"].id], "flag": "debit_note.approval", "mode": "audit"}).json()
    assert "2 organizations" in several["suggestion"] and "Rollout" not in several["suggestion"]
    smart_reason._current.set(smart_reason.read(out["token"] + ".1", out["suggestion"]))
    try:
        rollout.request_change(db, x["p1"], "debit_note.approval", x["a"].id, "audit", out["suggestion"])
    finally:
        smart_reason._current.set(None)
    row = db.query(PlatformAuditLog).order_by(PlatformAuditLog.id.desc()).first()
    assert row.metadata_[smart_reason.KEY] == {"action": "request:rollout", "use": "suggested, used as-is"}
    assert PlatformAuditService(db).verify_chain() is None
    rollout.request_change(db, x["p1"], "debit_note.approval", x["b"].id, "audit", "Rollout B asked for it by phone")
    assert ask(client, STAFF_HELP, action="request", type="rollout", id=x["a"].id, flag="debit_note.approval", mode="off")["recent"] == []


def test_a_tax_change_is_described_by_its_own_contents_for_staff(policy_w, client_for):  # noqa: F811
    from app.modules.tax.enums import SupplyCategory
    from app.modules.tax.policy_service import TaxCodeSetService

    w = policy_w
    svc = TaxCodeSetService(w["db"])
    row = svc.draft(actor_id=w["reviewer"].id)
    svc.upsert_code(actor_id=w["reviewer"].id, version_id=row.id, code="SVC-GEN", name="Services", supply_category=SupplyCategory.SERVICES)
    out = ask(client_for(w["reviewer"]), STAFF_HELP, action="submit", type="tax_code_set", id=row.id)
    assert out["suggestion"].startswith(f"Ready for approval: {row.code} v{row.version}: 1 tax code for tenants, 1 added")
    assert client_for(w["reviewer"]).get(STAFF_HELP, params={"action": "approve", "type": "rollout", "id": 1}).status_code == 403
    assert client_for(w["reviewer"]).get(STAFF_HELP, params={"action": "approve", "type": "rule_pack", "id": 999}).status_code == 404
