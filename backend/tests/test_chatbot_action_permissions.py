"""Assistant action routes: same permission checks as the screens, and the assistant never approves, issues, finalizes,
posts or releases money for anyone (16 Dec 2026)."""
import pytest
from fastapi import HTTPException

from app.modules.auth.models import UserRole
from app.modules.billing.models import Invoice
from app.modules.chatbot.actions.action_engine import ActionEngine, ActionEngineError
from app.modules.chatbot.context.ai_context import ROLE_PERMISSIONS, AIContext
from app.modules.chatbot.models import (
    AIActionDraft, AIApprovalRequest, AIConversation, ApprovalRequestStatus, RiskClass, TenantContext,
)
from tests.conftest import make_customer
from tests.test_tax_phase2_policy import _user, w  # noqa: F401


def ctx_for(w, role, user, org="org"):
    db = w["db"]
    tc = db.query(TenantContext).filter(TenantContext.tenant_id == w[org].id).first()
    if tc is None:
        tc = TenantContext(tenant_id=w[org].id, context_hash="")
        db.add(tc)
        db.flush()
    return AIContext(user_id=user.id, organization_id=w[org].id, tenant_context_id=tc.id, role=role,
                     permissions=ROLE_PERMISSIONS.get(role, ["billing:read"]), request_id="t")


@pytest.fixture()
def world(w):
    w["admin"] = _user(w["db"], "oa@p2a.example", UserRole.ORG_ADMIN, w["org"].id)
    w["auditor"] = _user(w["db"], "aud@p2a.example", UserRole.AUDITOR, w["org"].id)
    w["cust"] = make_customer(w["db"], w["org"].id)
    w["db"].commit()
    return w


def role_ctx(w, name):
    user = {"org_admin": w["admin"], "billing_admin": w["proposer"], "finance_approver": w["approver"], "auditor": w["auditor"]}[name]
    return ctx_for(w, name, user)


def make_draft(w, ctx, action_type="invoice_draft", params=None, risk_class="R2"):
    """The direct draft route passes no conversation (the column is NOT NULL: noted in the report); the conversation engine does."""
    db = w["db"]
    conv = AIConversation(conversation_uid=f"c-{ctx.user_id}-{db.query(AIConversation).count()}", tenant_context_id=ctx.tenant_context_id,
                          organization_id=ctx.organization_id, user_id=ctx.user_id)
    db.add(conv)
    db.flush()
    return ActionEngine(db).create_draft(ctx=ctx, action_type=action_type, conversation_id=conv.id, risk_class=risk_class,
                                         proposed_params=params if params is not None else {**PARAMS, "customer_id": w["cust"].id})


PARAMS = {"customer_id": None, "currency": "USD", "line_items": [{"description": "x", "quantity": 1, "unit_price": "10"}]}


# ── who may prepare a draft ──

@pytest.mark.parametrize("role", ["org_admin", "billing_admin"])
def test_billing_roles_can_prepare_a_draft(world, role):
    out = make_draft(world, role_ctx(world, role))
    assert out["action_uid"]


@pytest.mark.parametrize("role", ["finance_approver", "auditor"])
def test_finance_approver_and_plain_users_cannot_prepare_a_draft(world, role):
    with pytest.raises(ActionEngineError) as e:
        make_draft(world, role_ctx(world, role))
    assert e.value.status_code == 403 and e.value.error_code == "assistant_role_not_permitted"
    assert world["db"].query(AIActionDraft).count() == 0


def test_execute_rechecks_the_role(world):
    db = world["db"]
    draft = make_draft(world, role_ctx(world, "billing_admin"))
    demoted = ctx_for(world, "auditor", world["proposer"])
    with pytest.raises(ActionEngineError) as e:
        ActionEngine(db).execute_action(ctx=demoted, action_uid=draft["action_uid"], idempotency_key="k1")
    assert e.value.error_code == "assistant_role_not_permitted"


# ── the assistant never issues or moves money ──

@pytest.mark.parametrize("kind", ["credit_note", "refund", "payment_allocation"])
def test_money_actions_are_never_executed_by_the_assistant(world, kind):
    db = world["db"]
    ctx = role_ctx(world, "org_admin")
    draft = make_draft(world, ctx, kind, {"customer_id": world["cust"].id, "amount": "5"})
    with pytest.raises(ActionEngineError) as e:
        ActionEngine(db).execute_action(ctx=ctx, action_uid=draft["action_uid"], idempotency_key="k2")
    assert e.value.status_code == 403 and e.value.error_code == "assistant_cannot_move_money"


def test_an_executed_invoice_action_leaves_a_draft_and_never_issues_it(world):
    db = world["db"]
    ctx = role_ctx(world, "org_admin")
    eng = ActionEngine(db)
    d = make_draft(world, ctx)
    pv = eng.generate_preview(ctx=ctx, action_uid=d["action_uid"])
    eng.confirm_action(ctx=ctx, action_uid=d["action_uid"], preview_uid=pv["preview_uid"], preview_hash=pv["preview_hash"])
    out = eng.execute_action(ctx=ctx, action_uid=d["action_uid"], idempotency_key="k3")
    inv = db.query(Invoice).filter(Invoice.id == out["result"]["invoice_id"]).one()
    assert str(getattr(inv.status, "value", inv.status)).upper() == "DRAFT" and inv.sent_at is None
    assert out["result"]["status"] != "invoice_sent"


def test_the_assistant_has_no_code_path_that_issues_finalizes_or_approves():
    import inspect
    import app.modules.chatbot.actions.action_engine as m

    src = inspect.getsource(m)
    for forbidden in ('invoice.status = "SENT"', "finalize_invoice", ".send_invoice(", "approve_credit_note", "approve_refund",
                      "approve_write_off", "FinanceApprovalService", "decide_registration_check"):
        assert forbidden not in src, forbidden


# ── approval decisions ──

def pending_approval(w, requester, ctx):
    db = w["db"]
    draft = make_draft(w, ctx, risk_class="R3")
    return ActionEngine(db).request_approval(ctx=ctx, action_uid=draft["action_uid"])["approval_uid"]


def test_only_org_admin_or_finance_approver_can_decide_and_not_the_maker(world):
    db = world["db"]
    maker = role_ctx(world, "billing_admin")
    uid = pending_approval(world, world["proposer"], maker)
    eng = ActionEngine(db)
    for who in (maker, ctx_for(world, "auditor", world["auditor"])):
        with pytest.raises(ActionEngineError) as e:
            eng.decide_approval(ctx=who, approval_uid=uid, decision="approve")
        assert e.value.status_code == 403
    ok = eng.decide_approval(ctx=role_ctx(world, "finance_approver"), approval_uid=uid, decision="approve")
    assert ok["status"] == "approved"


def test_the_maker_cannot_approve_their_own_request_even_as_org_admin(world):
    db = world["db"]
    admin = role_ctx(world, "org_admin")
    uid = pending_approval(world, world["admin"], admin)
    with pytest.raises(ActionEngineError) as e:
        ActionEngine(db).decide_approval(ctx=admin, approval_uid=uid, decision="approve")
    assert e.value.error_code == "self_approval_forbidden"


def test_another_organizations_approver_cannot_see_or_decide_it(world):
    db = world["db"]
    uid = pending_approval(world, world["proposer"], role_ctx(world, "billing_admin"))
    stranger = _user(db, "fa@p2b.example", UserRole.FINANCE_APPROVER, world["other"].id)
    db.commit()
    with pytest.raises(ActionEngineError) as e:
        ActionEngine(db).decide_approval(ctx=ctx_for(world, "finance_approver", stranger, org="other"), approval_uid=uid, decision="approve")
    assert e.value.status_code == 404
    assert db.query(AIApprovalRequest).filter(AIApprovalRequest.approval_uid == uid).one().request_status == ApprovalRequestStatus.PENDING


def test_a_draft_belongs_to_its_maker_in_its_organization(world):
    db = world["db"]
    ctx = role_ctx(world, "org_admin")
    d = make_draft(world, ctx)
    other_admin = _user(db, "oa2@p2a.example", UserRole.ORG_ADMIN, world["org"].id)
    db.commit()
    with pytest.raises(ActionEngineError) as e:
        ActionEngine(db).cancel_action(ctx=ctx_for(world, "org_admin", other_admin), action_uid=d["action_uid"])
    assert e.value.status_code == 404


# ── the route table ──

def test_every_assistant_action_route_resolves_a_context_and_is_listed():
    from app.modules.chatbot.router import router

    routes = {(r.path, tuple(sorted(r.methods))) for r in router.routes if "/actions" in r.path}
    assert {p for p, _ in routes} == {
        "/chatbot/actions/draft", "/chatbot/actions/{action_uid}/preview", "/chatbot/actions/{action_uid}/confirm",
        "/chatbot/actions/{action_uid}/approval-request", "/chatbot/actions/{action_uid}/approve",
        "/chatbot/actions/{action_uid}/execute", "/chatbot/actions/{action_uid}/cancel"}
    for r in router.routes:
        if "/actions" in r.path:
            assert any(getattr(d.call, "__name__", "") == "get_ai_context" for d in r.dependant.dependencies), r.path


# ── the direct draft route (16 Dec afternoon): no 500 ──

def test_the_direct_draft_call_creates_its_own_conversation(world):
    ctx = role_ctx(world, "billing_admin")
    out = ActionEngine(world["db"]).create_draft(ctx=ctx, action_type="invoice_draft",
                                                 proposed_params={**PARAMS, "customer_id": world["cust"].id})
    draft = world["db"].query(AIActionDraft).filter_by(action_uid=out["action_uid"]).one()
    assert draft.conversation_id is not None
    assert world["db"].get(AIConversation, draft.conversation_id).user_id == ctx.user_id


def test_the_direct_draft_call_without_assistant_context_is_a_clear_400(world):
    ctx = role_ctx(world, "billing_admin")
    import dataclasses

    ctx = dataclasses.replace(ctx, tenant_context_id=None)
    with pytest.raises(ActionEngineError) as e:
        ActionEngine(world["db"]).create_draft(ctx=ctx, action_type="invoice_draft", proposed_params=PARAMS)
    assert e.value.status_code == 400
