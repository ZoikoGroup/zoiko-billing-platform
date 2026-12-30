"""Tax review inside the app (18 Dec 2026, Part 1): per-rule comments and fixture signatures.

No new table. Both are entries in the hash-chained platform audit log (``PlatformAuditService``), keyed to the rule-pack
version row they concern, so they inherit its tamper evidence and its retention.

* Comment: TAX_REVIEWER or TAX_PUBLISHER, on a pack version that is not yet published, on a rule that is in the draft
  rules for that pack's market. Comments are append-only.
* Fixture decision (sign / reject): TAX_PUBLISHER only, with MFA step-up (enforced in the route), and never the person
  who drafted the pack (maker-checker). A signature records who, when, fixture id and version, expected vs actual values,
  pack version, the code version that produced the actual values, and code hash. This is the gate-04 evidence. A signature never submits, approves, publishes or activates
  a pack: this module does not call the workflow.

The fixtures and the actual values always belong to the version under review: the registry row's own code version is run
(never the catalogue default), and a fixture that names a ``pack_version`` is offered only for that version. Signing is
refused when the running code is not the code recorded on the row. A decision made on another version's results (before
28 Dec 2026 the default version was always run) is kept in the log and marked ``stale``: it does not count.
"""
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
from app.modules.tax.draft_rules_uk_au import DRAFT_RULES
from app.modules.tax.enums import PlatformVersionStatus
from app.modules.tax.policy_models import TaxRulePackVersion, code_version_of

COMMENT_ENTITY = "TaxRulePackComment"
FIXTURE_ENTITY = "TaxRulePackFixtureDecision"
GATE = "gate-04"
_UNPUBLISHED = {PlatformVersionStatus.PENDING_REVIEW, PlatformVersionStatus.VALIDATION_FAILED,
                PlatformVersionStatus.VALIDATED, PlatformVersionStatus.IN_APPROVAL}
_FIXTURE_DIR = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "golden_draft"
_FIXTURE_FILES = ("uk_au_draft_v1", "uk_b5_draft_v3", "au_b5_draft_v3", "in_b5_draft_v2")
#: The version every decision without a recorded code version was made on (the catalogue default at the time).
_LEGACY_CODE_VERSION = "1"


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


def implementation(row: TaxRulePackVersion, text: str) -> dict:
    """Whether THIS version implements a draft rule, read from the rule's own "implemented by" text (item 31)."""
    version, text = code_version_of(row), text or ""
    if text.startswith("NOT_IMPLEMENTED"):
        return {"state": "NOT_IMPLEMENTED", "label": "Not implemented"}
    named = set(re.findall(r"\bv(\d+)\b", text))
    if named:
        inside = version in named
        return {"state": "IMPLEMENTED" if inside else "OTHER_VERSION",
                "label": f"Implemented by v{version}" if inside else "Not in this version"}
    if row.code in text:                                    # the pack, whatever its version
        return {"state": "IMPLEMENTED", "label": f"Implemented by v{version}"}
    return {"state": "OUTSIDE_PACK", "label": "Handled outside the pack"}


def rules_view(row: TaxRulePackVersion) -> list:
    """The draft rules a reviewer can comment on (this pack's markets), in the order of the review pack."""
    return [{"id": r["id"], "market": r["market"], "topic": r["topic"], "statement": r["statement"],
             "cited_value": r["cited_value"], "sources": list(r["sources"]), "implemented_by": r["implemented_by"],
             "implementation": implementation(row, r["implemented_by"]), "note": r["note"]}
            for r in _rules_of(row).values()]


def commentable(row: TaxRulePackVersion) -> bool:
    return row.status in _UNPUBLISHED


def _view(db: Session, e: PlatformAuditLog) -> dict:
    """An entry as staff see it: the person as "Name (email)" (these routes are platform tax roles only)."""
    from app.core.people import person_label
    from app.modules.auth.models import User

    who = db.get(User, e.actor_id) if e.actor_id else None
    return {"id": e.id, "actor_id": e.actor_id, "actor_label": person_label(who, "a removed account"),
            "actor_role": e.actor_role, "at": e.created_at, "reason": e.reason,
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
    return _view(db, e)


def list_comments(db: Session, *, version_id: int, rule_id: Optional[str] = None) -> list:
    _pack(db, version_id)
    q = db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == COMMENT_ENTITY,
                                          PlatformAuditLog.entity_id == version_id)
    out = [_view(db, e) for e in q.order_by(PlatformAuditLog.id.asc()).all()]
    return [c for c in out if rule_id is None or c.get("rule_id") == rule_id]


# ── fixtures ───────────────────────────────────────────────────────────
def _load() -> list:
    """[(fixture set name, fixture)] of every draft fixture file."""
    return [(name, f) for name in _FIXTURE_FILES
            for f in json.loads((_FIXTURE_DIR / f"{name}.json").read_text(encoding="utf-8"))["fixtures"]]


def _applies(f: dict, row: TaxRulePackVersion) -> bool:
    if f.get("kind") != "pack" or f.get("blocked") or f["case"]["pack"] != row.code:
        return False
    return f["case"].get("pack_version") in (None, code_version_of(row))


def _pack_code(row: TaxRulePackVersion):
    """The class this registry version runs, or None when it is not in the running code. Never another version."""
    from app.modules.tax.engines import rule_pack_class

    return rule_pack_class(row.code, code_version_of(row))


def _expected(f: dict) -> dict:
    """Expected values per line. A held case may state one outcome for the whole document."""
    exp = f["expected"]
    if "lines" in exp:
        return exp
    return {"tax": exp["tax"], "lines": [{"outcome": exp["outcome"], "rate": None, "tax": None} for _ in f["case"]["lines"]]}


def signable_fixtures(row: TaxRulePackVersion, db: Optional[Session] = None) -> list:
    """Fixtures of this pack's code that can be signed. With ``db``, each also carries the code result today
    (``actual``), the expected values and whether they agree, so a reader sees both side by side."""
    out = []
    for name, f in _load():
        if not _applies(f, row):
            continue
        item = {"fixture_id": f["id"], "fixture_version": name, "title": f["title"],
                "code_version": code_version_of(row)}
        if db is not None:
            item["expected"], item["actual"] = _expected(f), _actual(db, f, row)
            item["matches"] = _same(item["actual"], item["expected"])
        out.append(item)
    return out


def _same(actual: dict, expected: dict) -> bool:
    return actual.get("tax") == expected["tax"] and \
        [(l["outcome"], l["rate"], l["tax"]) for l in actual.get("lines", [])] == \
        [(l["outcome"], l["rate"], l["tax"]) for l in expected["lines"]] and \
        all(a.get("components") == e["components"] for a, e in zip(actual["lines"], expected["lines"]) if "components" in e)


def _actual(db: Session, fx: dict, row: TaxRulePackVersion) -> dict:
    from app.modules.tax.regression import runner

    pack = _pack_code(row)
    if pack is None:
        return {"error": f"{row.code} version {code_version_of(row)} is not in the running code", "tax": None, "lines": []}
    return runner.run_case(db, fx["case"], pack)


def decide_fixture(db: Session, *, actor, version_id: int, fixture_id: str, decision: str, reason: Optional[str],
                   actor_role: str) -> dict:
    """decision: 'sign' or 'reject'. Never changes the pack's status."""
    if decision not in ("sign", "reject"):
        raise BadRequestException("decision must be 'sign' or 'reject'.")
    row = _pack(db, version_id)
    if row.status not in _UNPUBLISHED:
        raise ConflictException(f"This version is {row.status.name}: its fixtures are decided and can't be signed or rejected.")
    if actor.id in _drafter_ids(row):
        raise ForbiddenException("The person who drafted this pack cannot sign or reject its fixtures (maker-checker).")
    name, full = next(((n, f) for n, f in _load() if f["id"] == fixture_id and _applies(f, row)), (None, None))
    if full is None:
        raise BadRequestException(f"Fixture {fixture_id} is not a signable fixture of pack {row.code} v{row.version}.")
    if decision == "reject" and not (reason or "").strip():
        raise BadRequestException("A reason is required to reject a fixture.")
    actual = _actual(db, full, row)
    expected = _expected(full)
    matches = _same(actual, expected)
    if decision == "sign" and not matches:
        raise ConflictException("The code result differs from the expected values; reject the fixture with a reason "
                                "instead of signing it. Expected values are never edited to match the code.")
    pack = _pack_code(row)
    if decision == "sign":
        from app.modules.tax.rule_pack_integrity import code_hash

        if not row.code_hash or code_hash(pack) != row.code_hash:
            raise ConflictException("The running code is not the code recorded on this pack version (code hash differs), "
                                    "so its results cannot be signed. Register a new pack version.")
    when = datetime.now(timezone.utc)
    e = PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role=actor_role, action=PlatformAuditAction.SIGN, entity_type=FIXTURE_ENTITY,
        entity_id=row.id, reason=(reason or None),
        new_values={"gate": GATE, "decision": "signed" if decision == "sign" else "rejected",
                    "fixture_id": fixture_id, "fixture_version": name, "signed_at": when.isoformat(),
                    "expected": expected, "actual": actual, "matches": matches, "pack_code": row.code,
                    "pack_version": row.version, "pack_version_id": row.id, "code_hash": row.code_hash,
                    "code_version": code_version_of(row), "code_class": pack.__name__ if pack else None,
                    "pack_status_at_decision": row.status.name})
    return _view(db, e)


def counting_decisions(db: Session, row: TaxRulePackVersion) -> dict:
    """{fixture id: the latest decision that counts for this version}."""
    return {d["fixture_id"]: d for d in list_decisions(db, version_id=row.id) if not d["stale"]}


def sign_all(db: Session, *, actor, version_id: int, fixture_ids: list, reason: str, actor_role: str) -> list:
    """Sign the listed pending fixtures with one reason: all of them or none (the route commits once), and still one
    audit entry per fixture through the same checks as a single signature. The caller sends the ids the person saw and
    confirmed, so a fixture that appeared since is never signed unseen."""
    row = _pack(db, version_id)
    if row.status not in _UNPUBLISHED:
        raise ConflictException("This version is already decided; its fixtures can't be signed together.")
    if len(set(fixture_ids)) != len(fixture_ids):
        raise BadRequestException("A fixture is listed twice.")
    done = sorted(set(fixture_ids) & set(counting_decisions(db, row)))
    if done:
        raise ConflictException(f"Already decided: {', '.join(done)}. Reload the panel and try again.")
    return [decide_fixture(db, actor=actor, version_id=version_id, fixture_id=fid, decision="sign", reason=reason,
                           actor_role=actor_role) for fid in fixture_ids]


def _stale(decision: dict, row: TaxRulePackVersion) -> bool:
    """Whether the decision was made on results of other code than this version's: it stays in the log, never counts."""
    return (decision.get("code_version") or _LEGACY_CODE_VERSION) != code_version_of(row) \
        or decision.get("code_hash") != row.code_hash


def list_decisions(db: Session, *, version_id: int, fixture_id: Optional[str] = None) -> list:
    row = _pack(db, version_id)
    q = db.query(PlatformAuditLog).filter(PlatformAuditLog.entity_type == FIXTURE_ENTITY,
                                          PlatformAuditLog.entity_id == version_id)
    out = [_view(db, e) for e in q.order_by(PlatformAuditLog.id.asc()).all()]
    out = [{**d, "stale": _stale(d, row)} for d in out]
    return [d for d in out if fixture_id is None or d.get("fixture_id") == fixture_id]
