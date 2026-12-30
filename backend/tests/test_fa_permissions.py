"""What the Finance Approver can and cannot do (16 Dec 2026, Part 2), proved against the real route table.

Every write route of the application is inspected: the role gates on it are run for each tenant role, in each
ROLE_ALIGNMENT_MODE. The Finance Approver may pass only the write routes that are approvals, accounting export runs,
payout reconciliation and India evidence (and the self-service routes every user has). Everything that creates, edits or
issues a billing document, changes tax setup, organization settings, users or payments is refused."""
import inspect
import re
from types import SimpleNamespace

import pytest

import app.main  # noqa: F401  (loads every router)
from app.config import settings
from app.core.exceptions import ForbiddenException, ZoikoException
from app.core.role_alignment import capabilities_for

WRITE = {"POST", "PUT", "PATCH", "DELETE"}
ROLES = ["org_admin", "billing_admin", "finance_approver", "auditor"]


def _walk(deps, acc):
    for d in deps:
        acc.append(d.call)
        _walk(d.dependencies, acc)


def _routes():
    """(methods, path, [dependency callables]) for every API route, including those behind the lazy include layer."""
    from app.main import app

    out = []
    for r in app.routes:
        if type(r).__name__ == "_IncludedRouter":
            for c in r.effective_route_contexts():
                calls = []
                _walk(c.original_route.dependant.dependencies, calls)
                calls += [getattr(d, "dependency", d) for d in (getattr(c, "dependencies", None) or [])]
                out.append((set(c.original_route.methods), c.path, calls))
        elif hasattr(r, "dependant"):
            calls = []
            _walk(r.dependant.dependencies, calls)
            out.append((set(r.methods), r.path, calls))
    return out


def _passes(calls, role, org_id=1):
    """Does a user with this role get through every role gate on the route? (gates = dependencies that take current_user)"""
    user = SimpleNamespace(role=role, organization_id=org_id, id=5)
    for call in calls:
        try:
            params = inspect.signature(call).parameters
        except (TypeError, ValueError):
            continue
        name = getattr(call, "__name__", "")
        if "current_user" not in params or name in ("get_current_user", "get_organization_id"):
            continue
        if not (name.startswith("get_current_") or name.startswith("aligned_gate") or name.startswith("require_")
                or name.startswith("get_tax_") or "gate" in name):
            continue
        try:
            call(current_user=user)
        except (ForbiddenException, ZoikoException):
            return False
        except TypeError:
            continue
    return True


#: Write routes the Finance Approver may pass: approvals and checks, accounting export runs, payout reconciliation, India
#: evidence, plus what every signed-in user has (own account, own notifications, chatbot, public document links).
FA_WRITE_ALLOWED = re.compile(
    r"(/approve|/reject|/check/|/resume-approve|/resume-reject|/mode-change/|/void-approve|/finance-approvals|/api/v1/approvals"
    r"|/accounting-export/|/stripe/connect/reconciliation|/india-evidence|/india-sez|/pseudonym-key/acknowledgements"
    r"|/debit-notes/\{debit_note_id\}/void|/einvoices/\{document_type\}/\{document_id\}/cancel|/finance/period-close"
    r"|^/api/auth/|^/api/notifications|^/api/chatbot|^/api/assistant|/public/|^/api/webhooks|/stripe/webhook"
    r"|/billing/pricing-plans/resolve|/billing/tax-rates/calculate|/product-classifications/impact-preview"
    # Item 245: Finance records a check of a tax number made by hand. It then waits for another Finance Approver, and the only
    # Finance Approver is refused (tests/privacy/test_smart_round2_243_246.py).
    r"|^/api/v1/tax/registrations/\{registration_id\}/number-check$)")


@pytest.fixture(scope="module")
def routes():
    return _routes()


@pytest.mark.parametrize("mode", ["off", "audit", "enforce"])
def test_finance_approver_passes_no_write_route_outside_the_approval_set(routes, monkeypatch, mode):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", mode)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    leaks = sorted({f"{','.join(sorted(m & WRITE))} {p}" for m, p, calls in routes
                    if m & WRITE and not p.startswith("/api/super-admin") and not p.startswith("/api/v1/super-admin")
                    and not FA_WRITE_ALLOWED.search(p) and _passes(calls, "finance_approver")})
    assert leaks == [], "Finance Approver can reach write routes that are not approvals:\n" + "\n".join(leaks)


@pytest.mark.parametrize("mode", ["off", "audit", "enforce"])
def test_the_auditor_passes_no_write_route_outside_self_service(routes, monkeypatch, mode):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", mode)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    self_service = re.compile(r"(^/api/auth/|^/api/notifications|^/api/chatbot|^/api/assistant|/public/|^/api/webhooks"
                              r"|/stripe/webhook|/pricing-plans/resolve|/tax-rates/calculate|/impact-preview)")
    leaks = sorted({f"{','.join(sorted(m & WRITE))} {p}" for m, p, calls in routes
                    if m & WRITE and not p.startswith("/api/super-admin") and not p.startswith("/api/v1/super-admin")
                    and not self_service.search(p) and _passes(calls, "auditor")})
    assert leaks == [], "The auditor can reach write routes:\n" + "\n".join(leaks)


REFUSED_FOR_FA = [  # (method, path fragment): create/edit/issue billing documents, tax setup, org settings, users, payments
    ("POST", "/billing/invoices"), ("POST", "/billing/invoices/{invoice_id}/finalize"), ("POST", "/billing/customers"),
    ("PUT", "/billing/customers/{customer_id}"), ("POST", "/billing/products"), ("POST", "/billing/quotations"),
    ("POST", "/billing/credit-notes"), ("POST", "/billing/credit-notes/{cn_id}/issue"), ("POST", "/billing/refunds"),
    ("POST", "/billing/write-offs"), ("POST", "/billing/stripe/connect/onboarding-url"), ("POST", "/billing/stripe/connect/disconnect"),
    ("POST", "/api/v1/tax/legal-entities"), ("POST", "/api/v1/tax/registrations"), ("POST", "/api/v1/tax/activations"),
    ("POST", "/api/v1/tax/legal-bases"), ("POST", "/auth/admin/users"), ("PUT", "/auth/admin/users/{user_id}"),
    # Subscriptions are read-only for the Finance Approver (16 Dec 2026).
    ("POST", "/subscriptions"), ("PUT", "/subscriptions/{subscription_id}"), ("POST", "/subscriptions/{subscription_id}/cancel"),
    ("POST", "/subscriptions/{subscription_id}/pause"), ("POST", "/subscriptions/plans"),
]


@pytest.mark.parametrize("mode", ["off", "audit", "enforce"])
def test_named_refusals_for_the_finance_approver(routes, monkeypatch, mode):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", mode)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    table = {(m, p): calls for ms, p, calls in routes for m in ms}
    missing, allowed = [], []
    for method, frag in REFUSED_FOR_FA:
        hits = [(k, v) for k, v in table.items() if k[0] == method and k[1].endswith(frag)]
        if not hits:
            missing.append((method, frag))
            continue
        allowed += [k for k, calls in hits if _passes(calls, "finance_approver")]
    assert not missing, f"route not found (renamed?): {missing}"
    assert allowed == []


def test_the_finance_approver_still_passes_what_it_is_given(routes):
    table = {(m, p): calls for ms, p, calls in routes for m in ms}
    for method, frag in [("POST", "/billing/credit-notes/{cn_id}/approve"), ("POST", "/billing/refunds/{refund_id}/approve"),
                         ("POST", "/billing/refunds/{refund_id}/reject"), ("POST", "/billing/write-offs/{write_off_id}/approve"),
                         ("POST", "/api/v1/tax/finance-approvals/{request_id}/approve"),
                         ("POST", "/api/v1/tax/registrations/{registration_id}/check/approve"),
                         ("POST", "/api/v1/tax/activations/{activation_id}/check/approve"),
                         ("POST", "/billing/accounting-export/v2/download"), ("POST", "/api/v1/tax/india-evidence")]:
        hits = [calls for (m, p), calls in table.items() if m == method and p.endswith(frag)]
        assert hits and all(_passes(c, "finance_approver") for c in hits), (method, frag)


@pytest.mark.parametrize("mode", ["off", "audit", "enforce"])
def test_capability_list_for_the_finance_approver(monkeypatch, mode):
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "enforce")          # the two new features have their own flags
    monkeypatch.setattr(settings, "APPROVAL_THRESHOLD_MODE", "enforce")
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODE", mode)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {})
    c = capabilities_for("finance_approver")
    for yes in ("invoice.read", "customer.read", "accounting_export.use", "payout_reconciliation.manage", "tax_reports.read",
                "india_evidence.manage", "approvals.view", "approvals.decide", "finance_approval.decide",
                "period_close.view", "period_close.decide", "approval_threshold.decide", "tax_evidence.read"):
        assert c[yes] is True, yes
    for no in ("invoice.issue", "billing_document.write", "debit_note.create", "org_settings.write", "users.manage",
               "stripe_connect.manage", "tax_registration.write", "tax_activation.propose", "legal_basis.propose",
               "period_close.request", "approval_threshold.propose", "audit_log.read", "customer.hard_delete"):
        assert c[no] is False, no


def test_org_admin_sees_the_inbox_but_cannot_decide_and_makes_the_requests(monkeypatch):
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "enforce")
    monkeypatch.setattr(settings, "APPROVAL_THRESHOLD_MODE", "enforce")
    c = capabilities_for("org_admin")
    assert (c["approvals.view"], c["approvals.decide"], c["period_close.request"], c["period_close.decide"],
            c["approval_threshold.propose"], c["approval_threshold.decide"]) == (True, False, True, False, True, False)


@pytest.mark.parametrize("role", ["billing_admin", "auditor"])
def test_billing_admin_and_auditor_have_no_approval_capability(role):
    c = capabilities_for(role)
    assert not any(c[k] for k in ("approvals.view", "approvals.decide", "period_close.request", "period_close.decide",
                                  "approval_threshold.propose", "approval_threshold.decide"))


def test_the_two_new_features_are_invisible_to_every_role_while_their_flags_are_off(monkeypatch):
    monkeypatch.setattr(settings, "TENANT_PERIOD_CLOSE", "off")
    monkeypatch.setattr(settings, "APPROVAL_THRESHOLD_MODE", "off")
    for role in ROLES:
        c = capabilities_for(role)
        assert not any(c[k] for k in ("period_close.view", "period_close.request", "period_close.decide",
                                      "approval_threshold.propose", "approval_threshold.decide"))


def test_the_finance_approver_reads_subscriptions(routes):
    """List and detail are open to the Finance Approver (read-only); the writes above are refused."""
    table = {(m, p): calls for ms, p, calls in routes for m in ms}
    for frag in ("/subscriptions", "/subscriptions/{subscription_id}"):
        hits = [v for k, v in table.items() if k[0] == "GET" and k[1].endswith(frag)]
        assert hits, f"GET {frag} not found"
        assert all(_passes(c, "finance_approver") for c in hits), f"GET {frag} refused for the Finance Approver"
