"""Tax review inside the app (18 Dec 2026, Part 1): per-rule comments and fixture signatures.

No new table. Both are entries in the hash-chained platform audit log (``PlatformAuditService``), keyed to the rule-pack
version row they concern, so they inherit its tamper evidence and its retention.

* Comment: TAX_REVIEWER or TAX_PUBLISHER, on a pack version that is not yet published, on a rule that is in the draft
  rules for that pack's market. Comments are append-only.
* Fixture decision (sign / reject): TAX_PUBLISHER only, with MFA step-up (enforced in the route), and never the person
  who drafted the pack (maker-checker). A signature records who, when, fixture id and version, expected vs actual values,
  pack version and code hash. This is the gate-04 evidence. A signature never submits, approves, publishes or activates
  a pack: this module does not call the workflow.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.draft_rules_uk_au import DRAFT_RULES
from app.modules.tax.enums import PlatformVersionStatus
from app.modules.tax.policy_models import TaxRulePackVersion

COMMENT_ENTITY = "TaxRulePackComment"
FIXTURE_ENTITY = "TaxRulePackFixtureDecision"
GATE = "gate-04"
_UNPUBLISHED = {PlatformVersionStatus.PENDING_REVIEW, PlatformVersionStatus.VALIDATION_FAILED,
                PlatformVersionStatus.VALIDATED, PlatformVersionStatus.IN_APPROVAL}
_FIXTURE_FILE = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "golden_draft" / "uk_au_draft_v1.json"


def _pack(db: Session, version_id: int) -> TaxRulePackVersion:
    row = db.get(TaxRulePackVersion, version_id)
    if row is None:
        raise NotFoundException("TaxRulePackVersion", version_id)
    return row


def _drafter_ids(row: TaxRulePackVersion) -> set:
    return {u for u in (row.created_by_user_id, row.maker_user_id) if u is not None}


def _rules_of(row: TaxRulePackVersion) -> dict:
    markets = {m.get("jurisdiction_code") for m in (row.markets or [])}
    return {r["id"]: r for r in DRAFT_RULES if r["market"] in markets}


def rules_view(row: TaxRulePackVersion) -> list:
    """The draft rules a reviewer can comment on (this pack's markets), in the order of the review pack."""
    return [{"id": r["id"], "market": r["market"], "topic": r["topic"], "statement": r["statement"],
             "cited_value": r["cited_value"], "sources": list(r["sources"]), "implemented_by": r["implemented_by"]}
            for r in _rules_of(row).values()]


def commentable(row: TaxRulePackVersion) -> bool:
    return row.status in _UNPUBLISHED


def _view(e: PlatformAuditLog) -> dict:
    return {"id": e.id, "actor_id": e.actor_id, "actor_role": e.actor_role, "at": e.created_at,
            "pack_version_id": e.entity_id, **(e.new_values or {})}


# ── comments ───────────────────────────────────────────────────────────
def add_comment(db: Session, *, actor, version_id: int, rule_id: str, text: str, actor_role: str,
                parent_id: Optional[int] = None) -> dict:
    row = _pack(db, version_id)
    text = (text or "").strip()
    if not text:
        raise BadRequestException("A comment cannot be empty.")
    if row.status not in _UNPUBLISHED:
        raise ConflictException("Comments are for draft packs; this version is already decided or published.")
    if rule_id not in _rules_of(row):
        raise BadRequestException(f"Rule {rule_id} is not a draft rule of this pack's market.")
    if parent_id is not None:
        parent = db.get(PlatformAuditLog, parent_id)
        if parent is None or parent.entity_type != COMMENT_ENTITY or parent.entity_id != row.id \
                or (parent.new_values or {}).get("rule_id") != rule_id:
            raise BadRequestException("The comment you reply to is not on this rule of this pack version.")
    e = PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role=actor_role, action=PlatformAuditAction.COMMENT, entity_type=COMMENT_ENTITY,
        entity_id=row.id, new_values={"rule_id": rule_id, "text": text, "parent_id": parent_id,
                                      "pack_code": row.code, "pack_version": row.version})
    return _view(e)


def list_comments(db: Session, *, version_id: int, rule_id: Optional[str] = None) -> list:
    _pack(db, version_id)
    q = db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == COMMENT_ENTITY,
                                          PlatformAuditLog.entity_id == version_id)
    out = [_view(e) for e in q.order_by(PlatformAuditLog.id.asc()).all()]
    return [c for c in out if rule_id is None or c.get("rule_id") == rule_id]


# ── fixtures ───────────────────────────────────────────────────────────
def _load() -> dict:
    return json.loads(_FIXTURE_FILE.read_text(encoding="utf-8"))


def signable_fixtures(row: TaxRulePackVersion, db: Optional[Session] = None) -> list:
    """Fixtures of this pack's code that can be signed. With ``db``, each also carries the code result today
    (``actual``), the expected values and whether they agree, so a reader sees both side by side."""
    doc = _load()
    out = []
    for f in doc["fixtures"]:
        if f.get("kind") != "pack" or f.get("blocked") or f["case"]["pack"] != row.code:
            continue
        item = {"fixture_id": f["id"], "fixture_version": doc["name"], "title": f["title"]}
        if db is not None:
            item["expected"], item["actual"] = f["expected"], _actual(db, f, row)
            item["matches"] = _same(item["actual"], f["expected"])
        out.append(item)
    return out


def _same(actual: dict, expected: dict) -> bool:
    return actual.get("tax") == expected["tax"] and \
        [(l["outcome"], l["rate"], l["tax"]) for l in actual.get("lines", [])] == \
        [(l["outcome"], l["rate"], l["tax"]) for l in expected["lines"]]


def _actual(db: Session, fx: dict, row: TaxRulePackVersion) -> dict:
    from app.modules.tax.engines import registered_rule_packs
    from app.modules.tax.regression import runner

    pack = registered_rule_packs()[fx["case"]["pack"]]
    return runner.run_case(db, fx["case"], pack)


def decide_fixture(db: Session, *, actor, version_id: int, fixture_id: str, decision: str, reason: Optional[str],
                   actor_role: str) -> dict:
    """decision: 'sign' or 'reject'. Never changes the pack's status."""
    if decision not in ("sign", "reject"):
        raise BadRequestException("decision must be 'sign' or 'reject'.")
    row = _pack(db, version_id)
    if actor.id in _drafter_ids(row):
        raise ForbiddenException("The person who drafted this pack cannot sign or reject its fixtures (maker-checker).")
    doc = _load()
    fx = next((f for f in signable_fixtures(row) if f["fixture_id"] == fixture_id), None)
    full = next((f for f in doc["fixtures"] if f["id"] == fixture_id), None)
    if fx is None or full is None:
        raise BadRequestException(f"Fixture {fixture_id} is not a signable fixture of pack {row.code}.")
    if decision == "reject" and not (reason or "").strip():
        raise BadRequestException("A reason is required to reject a fixture.")
    actual = _actual(db, full, row)
    expected = full["expected"]
    matches = _same(actual, expected)
    if decision == "sign" and not matches:
        raise ConflictException("The code result differs from the expected values; reject the fixture with a reason "
                                "instead of signing it. Expected values are never edited to match the code.")
    when = datetime.now(timezone.utc)
    e = PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role=actor_role, action=PlatformAuditAction.SIGN, entity_type=FIXTURE_ENTITY,
        entity_id=row.id, reason=(reason or None),
        new_values={"gate": GATE, "decision": "signed" if decision == "sign" else "rejected",
                    "fixture_id": fixture_id, "fixture_version": doc["name"], "signed_at": when.isoformat(),
                    "expected": expected, "actual": actual, "matches": matches, "pack_code": row.code,
                    "pack_version": row.version, "pack_version_id": row.id, "code_hash": row.code_hash,
                    "pack_status_at_decision": row.status.name})
    return _view(e)


def list_decisions(db: Session, *, version_id: int, fixture_id: Optional[str] = None) -> list:
    _pack(db, version_id)
    q = db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == FIXTURE_ENTITY,
                                          PlatformAuditLog.entity_id == version_id)
    out = [_view(e) for e in q.order_by(PlatformAuditLog.id.asc()).all()]
    return [d for d in out if fixture_id is None or d.get("fixture_id") == fixture_id]
