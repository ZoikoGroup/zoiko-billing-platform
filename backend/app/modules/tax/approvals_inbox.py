"""
app/modules/tax/approvals_inbox.py
----------------------------------
The platform tax approvals inbox (Tax Control Center gap B1, screen P8).

Every platform tax change awaiting a checker's decision, across the four
maker-checker workflows: staged rates, tax-code sets, rule packs and market
availability. Each item says whether the calling user may approve it, and if
not, why: a role without the approve capability, or the author, submitter or
adopter of the change. The workflows themselves still enforce this on
approve; the inbox only reflects it.

Platform data only: these records carry no organization, customer or
invoice data.
"""
from app.modules.tax.rate_format import rate_text
from typing import Optional

from sqlalchemy.orm import Session

from app.core.capabilities import has_capability
from app.modules.tax.enums import PlatformVersionStatus, StagedRateStatus
from app.modules.tax.policy_models import TaxCodeSetVersion, TaxMarketAvailabilityVersion, TaxRulePackVersion
from app.modules.tax.registry_models import TaxChangeApproval, TaxRateStaging

KINDS = ("staged_rate", "tax_code_set", "rule_pack", "market_availability", "activation_cancel", "rollback")


def _iso(value) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _words(code) -> str:
    return str(code or "").replace("_", " ").lower().replace("rulepack", "rule pack")


def _long_date(value) -> str:
    """"1 July 2000"."""
    return f"{value.day} {value:%B %Y}" if value else "no start date"


def _country(jurisdiction) -> Optional[str]:
    """"AU" for Australia and for each of its states."""
    return str(jurisdiction.code).split("-")[0] if jurisdiction is not None else None


def _verdict(user, involved: set) -> tuple[bool, Optional[str]]:
    if not has_capability(user, "tax_registry.approve"):
        return False, "Your role cannot approve tax registry changes (TAX_PUBLISHER only)."
    if user.id in involved:
        return False, "You prepared or submitted this change; a different person must approve it."
    return True, None


def rate_sentence(row) -> str:
    source = row.source_revision
    cites = (source.handoff_ref or f"#{source.id}") if source else "not set"
    component = row.component.code if row.component else f"component {row.component_id}"
    return f"{component} {_words(row.tax_code)} rate {rate_text(row.rate_percent, empty='no rate')} from {_long_date(row.valid_from)}, source {cites}"


def _staged_rates(db: Session, user) -> list:
    items = []
    rows = db.query(TaxRateStaging).filter(TaxRateStaging.status == StagedRateStatus.IN_APPROVAL).all()
    changes = {c.id: c for c in db.query(TaxChangeApproval).filter(
        TaxChangeApproval.id.in_([r.change_approval_id for r in rows if r.change_approval_id] or [0]))}
    for row in rows:
        change = changes.get(row.change_approval_id)
        maker = change.maker_user_id if change else None
        can, why = _verdict(user, {maker, row.created_by_user_id, row.adopted_by_user_id} - {None})
        component = row.component.code if row.component else f"component {row.component_id}"
        rate = rate_text(row.rate_percent, empty="no rate")                 # "20%", never "2E+1%"
        items.append({
            "kind": "staged_rate", "id": row.id,
            "title": f"{component} {row.tax_code}/{row.product_scope} {rate} from {row.valid_from or '?'}",
            "submitted_by": maker, "submitted_at": _iso(change.submitted_at if change else None),
            "can_approve": can, "reason_if_not": why, "summary": None,             # the title already says all of it
            "country_code": _country(row.component.jurisdiction) if row.component else None,
            "sentence": rate_sentence(row),
            "reason": change.approval_request.reason if change and change.approval_request else None,
        })
    return items


def _versions(db: Session, user, model, kind: str, title) -> list:
    from app.modules.super_admin.models import ApprovalRequest

    items = []
    rows = db.query(model).filter(model.status == PlatformVersionStatus.IN_APPROVAL).all()
    register = None
    if kind == "market_availability" and rows:
        from app.modules.tax.gate_sources import GateSources

        register = GateSources(db)
    for row in rows:
        request = db.get(ApprovalRequest, row.approval_request_id) if row.approval_request_id else None
        can, why = _verdict(user, {row.maker_user_id, row.created_by_user_id} - {None})
        facts = {}
        if kind == "rule_pack":                              # item 165: who may sign, before the signatures are counted
            facts["can_sign"] = can
        if can and kind == "rule_pack":                      # item 36: every fixture signed first
            from app.modules.tax.rule_pack_signoff import signoff_problem

            why = signoff_problem(db, row, "Approve")
            can = why is None
        if register is not None:                             # item 182: shown, never decided here
            facts.update(gate_warnings=register.findings(row), gate_07=_gate_07(row))
        items.append({
            "kind": kind, "id": row.id, "title": title(row),
            "submitted_by": row.maker_user_id, "submitted_at": _iso(row.submitted_at),
            "can_approve": can, "reason_if_not": why, "reason": request.reason if request is not None else None,
            **_contents(db, kind, row), **facts,
        })
    return items


def _gate_07(row) -> dict:
    """What gate 07 says, so that a wrong market number shows without opening the gates."""
    from app.modules.tax.enums import MarketGate

    entry = (row.gates or {}).get(MarketGate.AVAILABILITY_REGISTRY_UPDATED.name) or {}
    return {"status": str(entry.get("status") or "NOT_STARTED").upper(), "evidence_ref": entry.get("evidence_ref") or None}


def _short(codes: list, most: int = 6) -> str:
    return ", ".join(codes[:most]) + (f" and {len(codes) - most} more" if len(codes) > most else "")


def _contents(db: Session, kind: str, row) -> dict:
    """28 Dec 2026, item 50: what is inside, so two similar rows are never confused. ``summary`` is the row's text."""
    if kind == "tax_code_set":
        from app.modules.tax.draft_hygiene import code_set_changes

        c = code_set_changes(db, row)
        n = len(c["codes"])
        # Removed codes are never shortened: they are what an approver must not miss.
        parts = [f"Removes: {', '.join(c['removed']) or 'none'}", f"Adds: {_short(c['added']) or 'none'}"]
        if c["changed"]:
            parts.append(f"Changes: {_short(c['changed'])}")
        sentence = (f"{row.code} v{row.version}: {n} tax code{'' if n == 1 else 's'} for tenants, "
                    f"{len(c['added'])} added, {len(c['changed'])} changed, {len(c['removed'])} removed")
        return {"changes": c, "country_code": None, "sentence": sentence, "summary": f"{row.code} v{row.version} · {n} code{'' if n == 1 else 's'}: {_short(c['codes'])}"
                                         f" · {' / '.join(parts)}"}
    if kind == "market_availability":
        from app.modules.tax.enums import TRANSACTION_CLASS_LABELS

        market = " ".join(str(v) for v in (row.jurisdiction.code if row.jurisdiction else row.jurisdiction_id,
                                           row.tax_type.code if row.tax_type else row.tax_type_id))
        what = TRANSACTION_CLASS_LABELS[row.transaction_class].replace(" (such as software or SaaS)", "")
        place = row.jurisdiction.name if row.jurisdiction else market
        tax = row.tax_type.code if row.tax_type else ""
        sentence = f"{place} {tax}, {what[0].lower()}{what[1:]}: set to \"{_words(row.mode.name).capitalize()}\""
        return {"country_code": _country(row.jurisdiction), "summary": f"Market availability #{row.id} · {market} · {what}", "sentence": sentence}
    if kind == "rule_pack":
        from app.modules.tax.rule_pack_signoff import fixture_counts

        c = fixture_counts(db, row)
        markets = [f"{m.get('jurisdiction_code')} {m.get('tax_type')}" for m in row.markets or []]
        signed = f"{c['signed']} of {c['total']} fixtures signed" if c["total"] else "no fixtures to sign"
        countries = {str(m.get("jurisdiction_code") or "").split("-")[0] for m in row.markets or []}
        sentence = f"Rule pack {row.code} v{row.version}, which decides {_short(markets, 3) or 'no market'}; {signed}"
        return {"fixtures": c, "country_code": countries.pop() if len(countries) == 1 else None,
                "summary": f"{row.code} v{row.version} · {_short(markets, 3)} · {signed}", "sentence": sentence}
    return {"summary": None}


def _availability_title(row) -> str:
    jurisdiction = row.jurisdiction.code if row.jurisdiction else row.jurisdiction_id
    tax_type = row.tax_type.code if row.tax_type else row.tax_type_id
    return f"{jurisdiction} {tax_type} {row.transaction_class.name} -> {row.mode.name}"


def _cancellations(db: Session, user) -> list:
    """Phase 8 PR 2: proposed cancellations of scheduled activations."""
    from app.modules.tax.policy_models import TaxActivationCancellation

    items = []
    for c in db.query(TaxActivationCancellation).filter(TaxActivationCancellation.status == "PROPOSED").all():
        model = TaxRulePackVersion if c.version_kind == "rule_pack" else TaxMarketAvailabilityVersion
        row = db.get(model, c.version_id)
        if row is None:
            continue
        subject = f"rule pack {row.code} v{row.version}" if c.version_kind == "rule_pack" else _availability_title(row)
        can, why = _verdict(user, {c.proposed_by} - {None})
        items.append({
            "kind": "activation_cancel", "id": c.id,
            "title": f"Cancel the scheduled activation of {subject} ({row.activate_at_local} {row.activate_tz})",
            "submitted_by": c.proposed_by, "submitted_at": _iso(c.created_at),
            "can_approve": can, "reason_if_not": why,
            "version_kind": c.version_kind, "version_id": c.version_id, "reason": c.reason,
        })
    return items


def _rollbacks(db: Session, user) -> list:
    """Phase 8 PR 3: proposed emergency rollbacks."""
    from app.modules.tax.policy_models import TaxRollbackRequest

    items = []
    for r in db.query(TaxRollbackRequest).filter(TaxRollbackRequest.status == "PROPOSED").all():
        model = TaxRulePackVersion if r.kind == "rule_pack" else TaxMarketAvailabilityVersion
        v = db.get(model, r.version_id)
        if v is None:
            continue
        subject = f"rule pack {v.code} v{v.version}" if r.kind == "rule_pack" else _availability_title(v)
        target = "quarantine only" if r.restore_to_id is None else f"restore version {r.restore_to_id}"
        can, why = _verdict(user, {r.proposed_by} - {None})
        items.append({
            "kind": "rollback", "id": r.id, "title": f"{r.severity} rollback of {subject} ({target})",
            "submitted_by": r.proposed_by, "submitted_at": _iso(r.created_at), "can_approve": can,
            "reason_if_not": why, "version_kind": r.kind, "version_id": r.version_id, "reason": r.reason,
            "severity": r.severity, "cancel_schedule": r.cancel_schedule,
        })
    return items


def approvals_inbox(db: Session, user, kind: Optional[str] = None) -> list:
    """All items awaiting approval, oldest submission first (ties: kind, id)."""
    sources = {
        "staged_rate": lambda: _staged_rates(db, user),
        "tax_code_set": lambda: _versions(db, user, TaxCodeSetVersion, "tax_code_set",
                                          lambda r: f"Tax codes {r.code} v{r.version}"),
        "rule_pack": lambda: _versions(db, user, TaxRulePackVersion, "rule_pack",
                                       lambda r: f"Rule pack {r.code} v{r.version}"),
        "market_availability": lambda: _versions(db, user, TaxMarketAvailabilityVersion, "market_availability",
                                                 _availability_title),
        "activation_cancel": lambda: _cancellations(db, user),
        "rollback": lambda: _rollbacks(db, user),
    }
    items = []
    for name in ([kind] if kind else KINDS):
        items += sources[name]()
    return sorted(items, key=lambda i: (i["submitted_at"] or "", i["kind"], i["id"]))


def item_key(item: dict) -> str:
    return f"{item['kind']}:{item['id']}"


# ── Decided history (24 Dec 2026, item 19) ───────────────────────────────
# One entry per decision (approved, rejected, published or scheduled, applied), newest first: who decided, when, why
# and the value it was about. Reasons come from the approval record (ApprovalRequest.evidence["decisions"], kept
# since 24 Dec 2026), a rejection reason, or a rollback / cancellation's own decision_reason. Platform records only.

def _decisions(request) -> dict:
    """The latest {by_user_id, at, reason} per action ("approve", "reject", "publish") on an approval record."""
    out = {}
    for d in ((request.evidence or {}).get("decisions") or []) if request is not None else []:
        if isinstance(d, dict) and d.get("action"):
            out[d["action"]] = d
    return out


def _event(kind, subject_id, title, value, outcome, by, at, reason, **extra) -> dict:
    return {"kind": kind, "id": subject_id, "title": title, "value": value, "outcome": outcome,
            "decided_by": by, "decided_at": at if isinstance(at, str) or at is None else _iso(at), "reason": reason, **extra}


def _staged_history(db: Session) -> list:
    rows = db.query(TaxRateStaging).filter(
        TaxRateStaging.status.in_([StagedRateStatus.APPROVED, StagedRateStatus.REJECTED, StagedRateStatus.PUBLISHED]),
        TaxRateStaging.change_approval_id.isnot(None),
    ).all()
    changes = {c.id: c for c in db.query(TaxChangeApproval).filter(
        TaxChangeApproval.id.in_([r.change_approval_id for r in rows] or [0]))}
    events = []
    for row in rows:
        change = changes.get(row.change_approval_id)
        if change is None:
            continue
        said = _decisions(change.approval_request)
        component = row.component.code if row.component else f"component {row.component_id}"
        value = rate_text(row.rate_percent, empty="no rate")
        title = f"{component} {row.tax_code}/{row.product_scope} {value} from {row.valid_from or '?'}"
        if change.decided_at is not None and change.checker_user_id is not None:
            rejected = row.status == StagedRateStatus.REJECTED
            reason = (said.get("reject", {}).get("reason") or getattr(change.approval_request, "rejection_reason", None)) \
                if rejected else said.get("approve", {}).get("reason")
            events.append(_event("staged_rate", row.id, title, value, "REJECTED" if rejected else "APPROVED",
                                 change.checker_user_id, change.decided_at, reason, submitted_by=change.maker_user_id))
        if change.published_at is not None and change.publisher_user_id is not None:
            events.append(_event("staged_rate", row.id, title, value, "PUBLISHED", change.publisher_user_id,
                                 change.published_at, said.get("publish", {}).get("reason"),
                                 submitted_by=change.maker_user_id, version_id=row.published_rate_version_id))
    return events


_DECIDED_VERSION_STATUSES = (PlatformVersionStatus.APPROVED, PlatformVersionStatus.SCHEDULED, PlatformVersionStatus.ACTIVE,
                             PlatformVersionStatus.SUPERSEDED, PlatformVersionStatus.ROLLED_BACK, PlatformVersionStatus.REJECTED)


def _version_history(db: Session, model, kind: str, title, value) -> list:
    from app.modules.super_admin.models import ApprovalRequest

    events = []
    for row in db.query(model).filter(model.status.in_(_DECIDED_VERSION_STATUSES)).all():
        request = db.get(ApprovalRequest, row.approval_request_id) if row.approval_request_id else None
        said = _decisions(request)
        if row.status == PlatformVersionStatus.REJECTED:
            d = said.get("reject", {})
            if d or row.checker_user_id is not None:
                events.append(_event(kind, row.id, title(row), value(row), "REJECTED", d.get("by_user_id") or row.checker_user_id,
                                     d.get("at") or getattr(request, "approved_at", None), d.get("reason") or row.rejection_reason,
                                     submitted_by=row.maker_user_id))
            continue
        if row.approved_at is not None:
            events.append(_event(kind, row.id, title(row), value(row), "APPROVED", row.checker_user_id, row.approved_at,
                                 said.get("approve", {}).get("reason"), submitted_by=row.maker_user_id))
        if row.published_at is not None or row.status == PlatformVersionStatus.SCHEDULED:
            d = said.get("publish", {})
            events.append(_event(kind, row.id, title(row), value(row),
                                 "SCHEDULED" if row.status == PlatformVersionStatus.SCHEDULED else "PUBLISHED",
                                 row.publisher_user_id or d.get("by_user_id"), row.published_at or d.get("at"),
                                 d.get("reason"), submitted_by=row.maker_user_id))
    return events


def _proposal_history(db: Session, model, kind: str, approved_outcome: str) -> list:
    events = []
    for c in db.query(model).filter(model.status.in_(["APPROVED", "REJECTED"])).all():
        version_kind = getattr(c, "version_kind", None) or getattr(c, "kind", None)
        version_model = TaxRulePackVersion if version_kind == "rule_pack" else TaxMarketAvailabilityVersion
        v = db.get(version_model, c.version_id)
        subject = (f"rule pack {v.code} v{v.version}" if version_kind == "rule_pack" else _availability_title(v)) if v else \
            f"{version_kind} {c.version_id}"
        title = (f"Cancel the scheduled activation of {subject}" if kind == "activation_cancel"
                 else f"{getattr(c, 'severity', '')} rollback of {subject}".strip())
        events.append(_event(kind, c.id, title, None, approved_outcome if c.status == "APPROVED" else "REJECTED",
                             c.decided_by, c.decided_at, c.decision_reason, submitted_by=c.proposed_by,
                             proposal_reason=c.reason))
    return events


def approvals_history(db: Session, kind: Optional[str] = None) -> list:
    """Every decision on a platform tax change, newest first (ties: kind, id)."""
    from app.modules.tax.policy_models import TaxActivationCancellation, TaxRollbackRequest

    sources = {
        "staged_rate": lambda: _staged_history(db),
        "tax_code_set": lambda: _version_history(db, TaxCodeSetVersion, "tax_code_set",
                                                 lambda r: f"Tax codes {r.code} v{r.version}", lambda r: None),
        "rule_pack": lambda: _version_history(db, TaxRulePackVersion, "rule_pack",
                                              lambda r: f"Rule pack {r.code} v{r.version}", lambda r: f"v{r.version}"),
        "market_availability": lambda: _version_history(db, TaxMarketAvailabilityVersion, "market_availability",
                                                        _availability_title, lambda r: r.mode.name if r.mode else None),
        "activation_cancel": lambda: _proposal_history(db, TaxActivationCancellation, "activation_cancel", "APPROVED"),
        "rollback": lambda: _proposal_history(db, TaxRollbackRequest, "rollback", "APPLIED"),
    }
    events = []
    for name in ([kind] if kind else KINDS):
        events += sources[name]()
    events.sort(key=lambda e: (e["kind"], e["id"]))
    later = {"PUBLISHED": 1, "SCHEDULED": 1}                 # same instant: publishing follows approving
    return sorted(events, key=lambda e: (e["decided_at"] or "", later.get(e["outcome"], 0)), reverse=True)
