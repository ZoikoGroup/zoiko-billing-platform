"""A list of files and their SHA-256 compared with the captured evidence (item 238, 30 Dec 2026).

One person uploads the manifest; the app compares each row with the source register; a DIFFERENT person confirms what was
found. Both steps are entries in the platform audit log, which nobody can change or delete (no table of its own, like fixture
signatures). Nothing is captured, changed or approved by it, and only a confirmed match is ever cited (gate_fill, gate 02).
A match belongs to one captured revision: a later revision of the same source starts uncompared."""
from __future__ import annotations

import csv
import hashlib
import io
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, ForbiddenException, NotFoundException
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog as L
from app.modules.tax.enums import EvidenceStatus

ENTITY, DECISION = "TaxSourceManifest", "TaxSourceManifestDecision"
MAX_BYTES, MAX_ROWS = 512 * 1024, 300
_COLUMNS = {"reference": ("id", "reference", "ref", "handoff_ref", "source"), "file": ("file", "file name", "filename", "file_name"),
            "sha256": ("sha256", "sha-256", "sha_256", "sha 256")}
MATCH, MISMATCH, MISSING, INVALID = "match", "mismatch", "missing", "invalid"


def parse(content: bytes) -> list:
    if len(content) > MAX_BYTES:
        raise BadRequestException("The manifest is too large (at most 512 KB).")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise BadRequestException("Save the manifest as a CSV file in UTF-8 and try again.")
    reader = csv.DictReader(io.StringIO(text))
    names = {(n or "").strip().lower(): n for n in reader.fieldnames or []}
    found = {key: next((names[a] for a in options if a in names), None) for key, options in _COLUMNS.items()}
    if not found["reference"] or not found["sha256"]:
        raise BadRequestException("The first line must name the columns: a reference (id), the file name and sha256.")
    rows = []
    try:
        for raw in reader:
            row = {k: str(raw.get(col) or "").strip()[:255] if col else "" for k, col in found.items()}
            if any(row.values()):
                rows.append({**row, "sha256": re.sub(r"\s+", "", row["sha256"]).lower()})
            if len(rows) > MAX_ROWS:
                raise BadRequestException(f"The manifest has more than {MAX_ROWS} rows. Split it.")
    except csv.Error:
        raise BadRequestException("This is not a CSV file the app can read.")
    if not rows:
        raise BadRequestException("The manifest has no rows.")
    return rows


def compare(db: Session, rows: list) -> list:
    from app.modules.tax.source_lifecycle import revision_in_use

    out = []
    for r in rows:
        source, known = revision_in_use(db, r["reference"]) if r["reference"] else (None, False)
        captured = source if source is not None and source.evidence_status == EvidenceStatus.CAPTURED and source.sha256 else None
        if not re.fullmatch(r"[0-9a-f]{64}", r["sha256"]) or not r["reference"]:
            result, note = INVALID, "This row has no reference, or its SHA-256 is not 64 characters of 0-9 and a-f."
        elif captured is None:
            result, note = MISSING, "No captured evidence yet." if known else "Not in the source register."
        elif captured.sha256.lower() == r["sha256"]:
            result, note = MATCH, None
        else:
            result, note = MISMATCH, "The captured file is not this file."
        out.append({**r, "result": result, "note": note, "revision_id": captured.id if captured is not None else None,
                    "captured_sha256": captured.sha256 if captured is not None else None})
    return out


def upload(db: Session, actor, *, filename: Optional[str], content: bytes) -> dict:
    rows = compare(db, parse(content))
    e = PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="super_admin", action=PlatformAuditAction.SUBMIT, entity_type=ENTITY,
        new_values={"rows": rows}, metadata={"filename": (filename or "manifest.csv")[:255], "manifest_sha256": hashlib.sha256(content).hexdigest()})
    db.commit()
    return get(db, actor, e.id)


def _entry(db: Session, comparison_id: int) -> L:
    e = db.get(L, comparison_id)
    if e is None or e.entity_type != ENTITY:
        raise NotFoundException("Manifest comparison", comparison_id)
    return e


def _decisions(db: Session, ids: Optional[list] = None) -> dict:
    q = db.query(L).filter(L.entity_type == DECISION)
    if ids is not None:
        q = q.filter(L.entity_id.in_(ids or [0]))
    return {d.entity_id: d for d in q.order_by(L.id.desc())}                 # the first one made is the one that counts


def _view(db: Session, e: L, decision: Optional[L], viewer, *, rows: bool) -> dict:
    from app.core.people import person_label
    from app.modules.auth.models import User

    who = lambda uid: person_label(db.get(User, uid) if uid else None, "a removed account")  # noqa: E731
    found = (e.new_values or {}).get("rows") or []
    state = "waiting" if decision is None else decision.metadata_["decision"]
    mine = viewer is not None and viewer.id == e.actor_id
    return {"id": e.id, "filename": (e.metadata_ or {}).get("filename"), "manifest_sha256": (e.metadata_ or {}).get("manifest_sha256"),
            "uploaded_by": who(e.actor_id), "uploaded_at": e.created_at.isoformat() if e.created_at else None, "state": state,
            "counts": {k: sum(1 for r in found if r["result"] == k) for k in (MATCH, MISMATCH, MISSING, INVALID)},
            "decided_by": who(decision.actor_id) if decision is not None else None,
            "decided_at": decision.created_at.isoformat() if decision is not None and decision.created_at else None,
            "reason": decision.reason if decision is not None else None,
            "can_decide": decision is None and not mine,
            "reason_if_not": "You uploaded this manifest, so someone else must confirm it." if decision is None and mine else None,
            **({"rows": found} if rows else {})}


def get(db: Session, viewer, comparison_id: int) -> dict:
    e = _entry(db, comparison_id)
    return _view(db, e, _decisions(db, [e.id]).get(e.id), viewer, rows=True)


def list_all(db: Session, viewer, limit: int = 20) -> list:
    rows = db.query(L).filter(L.entity_type == ENTITY).order_by(L.id.desc()).limit(limit).all()
    decided = _decisions(db, [r.id for r in rows])
    return [_view(db, r, decided.get(r.id), viewer, rows=False) for r in rows]


def decide(db: Session, actor, comparison_id: int, *, confirm: bool, reason: Optional[str]) -> dict:
    """The second person: confirms what was found (mismatches included, they stay mismatches), or sets it aside."""
    # One decision per comparison: the uploader's entry is locked while the second person decides.
    if db.query(L.id).filter(L.id == comparison_id, L.entity_type == ENTITY).with_for_update().first() is None:
        raise NotFoundException("Manifest comparison", comparison_id)
    e = _entry(db, comparison_id)
    if e.actor_id == actor.id:
        raise ForbiddenException("You uploaded this manifest, so someone else must confirm it.")
    if e.id in _decisions(db, [e.id]):
        raise ConflictException("This comparison is already decided.")
    reason = (reason or "").strip()
    if not confirm and len(reason) < 5:
        raise BadRequestException("Say why you are setting it aside.")
    if confirm and not any(r["result"] == MATCH for r in e.new_values["rows"]):
        raise BadRequestException("Nothing matches in this comparison, so there is nothing to confirm. Set it aside with a reason.")
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, actor_role="super_admin", action=PlatformAuditAction.SIGN if confirm else PlatformAuditAction.REJECT,
        entity_type=DECISION, entity_id=e.id, reason=reason or None, metadata={"decision": "confirmed" if confirm else "set_aside"})
    db.commit()
    return get(db, actor, e.id)


def confirmed_matches(db: Session) -> dict:
    """{captured revision id: {by, day, id}} from the newest confirmed comparison that matched it."""
    from app.core.people import display_name
    from app.modules.auth.models import User

    decisions = {i: d for i, d in _decisions(db).items() if (d.metadata_ or {}).get("decision") == "confirmed"}
    out: dict = {}
    for e in db.query(L).filter(L.entity_type == ENTITY, L.id.in_(list(decisions) or [0])).order_by(L.id):
        d = decisions[e.id]
        user = db.get(User, d.actor_id) if d.actor_id else None
        by = display_name(user) or getattr(user, "email", None) or "a removed account"
        for r in e.new_values["rows"]:
            if r["result"] == MATCH:
                out[r["revision_id"]] = {"by": by, "day": f"{d.created_at.day} {d.created_at:%b %Y}", "id": e.id}
    return out
