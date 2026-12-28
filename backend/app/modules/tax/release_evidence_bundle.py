"""Per-scope release evidence bundle and gate evidence view (spec 04 §9.2, spec 05).

Read-only. For one certification scope (country + seller + capability) it assembles what EXISTS into a sealed
JSON bundle plus a plain-HTML summary (printable to PDF). It never creates, signs or approves anything:

* Fields that need a person (tester, independent reviewer, signatures) are emitted as REQUIRED with a null value.
  The system never fills them.
* Redaction by construction: only the masked seller_ref, counts and document numbers are included. No secrets, no
  tax identifiers, no customer names or contact data, no buyer references.
* Inputs that may be absent (JUnit XML from CI, acceptance-matrix rows, drill records) are read defensively and
  reported as "not attached" when missing.
* Every export is audited (PlatformAuditService).
"""
from __future__ import annotations

import glob
import html
import os
import re
import xml.etree.ElementTree as ET  # nosec - local CI files, not user input
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.modules.billing.models import CreditNote, Invoice
from app.modules.super_admin.models import PlatformAuditAction
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.tax import evidence_bundle as eb
from app.modules.tax.certification_models import GATE_NAMES, TaxCertificationScope
from app.modules.tax.certification_service import (
    LIVE_STATES, effective_flags, gate_problem, go_no_go, get_scope,
)

REQUIRED = "REQUIRED"
PERSON_FIELDS = ("tester", "independent_reviewer", "signature_name", "signature_date")

# Which role is answerable for each gate's evidence. Roles are platform roles / functions, never people.
GATE_OWNER_ROLE = {
    "G1": "Legal", "G2": "Finance", "G3": "Tax Lead (tax_publisher)", "G4": "Engineering + QA",
    "G5": "Security", "G6": "Operations", "G7": "Procurement", "G8": "CTO + Release Manager (release_signatory)",
}

_DOCS = Path(__file__).resolve().parents[4] / "docs" / "tax-implementation"
_TAX_ID_LIKE = re.compile(r"\b[A-Z]{0,3}\d[\dA-Z\- ]{7,}\b")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _junit_dir() -> Path:
    return Path(os.environ.get("TAX_JUNIT_DIR") or Path(__file__).resolve().parents[3] / "evidence" / "junit")


def _redact(text: Optional[str]) -> Optional[str]:
    """Free text on gates (notes, evidence refs) may carry an identifier by mistake: mask number-like runs."""
    if text is None:
        return None
    return _TAX_ID_LIKE.sub("[redacted]", str(text))


def gate_evidence_view(db: Session, scope: TaxCertificationScope) -> list:
    """Per gate: is evidence attached, is it current, who owns it. Nothing here is a decision."""
    now = _now()
    rows = []
    for g in sorted(scope.gates, key=lambda x: x.gate.name):
        name = g.gate.name
        problem = gate_problem(g, now)
        attached = bool(g.evidence_ref) or (g.result.name == "NOT_APPLICABLE" and bool(g.na_rationale))
        if g.result.name == "NOT_RUN":
            status_ = "MISSING"
        elif problem == "EXPIRED APPROVAL":
            status_ = "EXPIRED"
        elif not attached:
            status_ = "MISSING"
        else:
            status_ = "ATTACHED"
        rows.append({
            "gate": name, "name": GATE_NAMES[name], "owner_role": GATE_OWNER_ROLE[name],
            "result": g.result.name, "evidence_status": status_,
            "evidence_ref": _redact(g.evidence_ref),
            "signed_by_recorded": g.signed_by is not None,
            "signed_at": g.signed_at.isoformat() if g.signed_at else None,
            "expires_at": g.expires_at.isoformat() if g.expires_at else None,
            "clears": problem is None,
        })
    return rows


def _gate_summary(rows: list) -> dict:
    return {"attached": [r["gate"] for r in rows if r["evidence_status"] == "ATTACHED"],
            "missing": [r["gate"] for r in rows if r["evidence_status"] != "ATTACHED"]}


def gate_view_all(db: Session) -> list:
    """Gate evidence per scope, all scopes (read-only list for the screen)."""
    out = []
    for s in db.query(TaxCertificationScope).order_by(TaxCertificationScope.id).all():
        rows = gate_evidence_view(db, s)
        out.append({"scope_id": s.id, "title": s.title, "jurisdiction_code": s.jurisdiction_code,
                    "seller_ref": s.seller_ref, "state": s.state.name, "gates": rows, **_gate_summary(rows)})
    return out


def _junit(scope: TaxCertificationScope) -> dict:
    """Totals and per-test rows from JUnit XML files in the evidence dir. Absent -> not attached."""
    folder = _junit_dir()
    files = sorted(glob.glob(str(folder / "*.xml"))) if folder.is_dir() else []
    if not files:
        return {"attached": False, "files": [], "totals": None, "tests": [],
                "note": "No JUnit XML attached. CI uploads it as a build artifact; place it in the evidence folder."}
    totals = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    tests = []
    for f in files:
        try:
            root = ET.parse(f).getroot()  # nosec
        except (ET.ParseError, OSError):
            continue
        for case in root.iter("testcase"):
            totals["tests"] += 1
            outcome = "PASS"
            if case.find("failure") is not None:
                totals["failures"] += 1
                outcome = "FAIL"
            elif case.find("error") is not None:
                totals["errors"] += 1
                outcome = "ERROR"
            elif case.find("skipped") is not None:
                totals["skipped"] += 1
                outcome = "SKIPPED"
            name = f"{case.get('classname', '')}::{case.get('name', '')}"
            if len(tests) < 500 and (scope.jurisdiction_code or "").lower() in name.lower():
                tests.append({
                    "test": name, "expected": "pass", "actual": outcome.lower(), "evidence_ref": os.path.basename(f),
                    "build": scope.build_sha,
                    "tester": None, "tester_status": REQUIRED,
                    "independent_reviewer": None, "independent_reviewer_status": REQUIRED,
                })
    return {"attached": True, "files": [os.path.basename(f) for f in files], "totals": totals, "tests": tests,
            "note": None}


def _matrix_rows(scope: TaxCertificationScope) -> dict:
    path = _DOCS / "ACCEPTANCE_MATRIX.md"
    if not path.is_file():
        return {"attached": False, "rows": [], "note": "Acceptance matrix not found."}
    needle = (scope.jurisdiction_code or "").upper()
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("|") and needle and re.search(rf"\b{re.escape(needle)}\b", line.upper()):
            rows.append(_redact(line.strip()))
    return {"attached": True, "rows": rows[:100], "note": None if rows else "No matrix rows name this country."}


def _pack_info(db: Session, scope: TaxCertificationScope) -> dict:
    from app.modules.tax.enums import PlatformVersionStatus
    from app.modules.tax.policy_models import TaxRulePackVersion
    from app.modules.tax.rule_pack_integrity import integrity_of

    rows = db.query(TaxRulePackVersion).filter(TaxRulePackVersion.version == scope.pack_version,
                                               TaxRulePackVersion.status != PlatformVersionStatus.WITHDRAWN).all()
    out = []
    for r in rows[:5]:
        info = integrity_of(r)
        out.append({"code": r.code, "version": r.version, "code_hash": info["code_hash"],
                    "running_code_hash": info["running_code_hash"], "integrity": info["integrity"]})
    return {"pack_version": scope.pack_version, "registered": out,
            "note": None if out else "No registered rule-pack version carries this pack_version label."}


def _documents(db: Session, scope: TaxCertificationScope) -> dict:
    """Counts and document numbers for this scope's seller entity only. No customer, buyer or amount-by-person data."""
    if scope.seller_entity_id is None:
        return {"attached": False, "note": "Scope has no seller entity key; nothing can be matched."}
    sid = scope.seller_entity_id
    inv_counts = dict(db.query(Invoice.status, func.count(Invoice.id)).filter(
        Invoice.seller_entity_id == sid).group_by(Invoice.status).all())
    cn_counts = dict(db.query(CreditNote.status, func.count(CreditNote.id)).filter(
        CreditNote.seller_entity_id == sid).group_by(CreditNote.status).all())

    def name(k):
        return getattr(k, "name", str(k))

    sample_inv = [r[0] for r in db.query(Invoice.invoice_number).filter(
        Invoice.seller_entity_id == sid).order_by(Invoice.id.desc()).limit(5).all()]
    sample_cn = [r[0] for r in db.query(CreditNote.credit_note_number).filter(
        CreditNote.seller_entity_id == sid).order_by(CreditNote.id.desc()).limit(5).all()]
    return {"attached": True, "invoices_by_status": {name(k): v for k, v in inv_counts.items()},
            "credit_notes_by_status": {name(k): v for k, v in cn_counts.items()},
            "sample_invoice_numbers": sample_inv, "sample_credit_note_numbers": sample_cn,
            "note": "Numbers only; open the document in the tenant's own screen for content."}


def _reconciliation(db: Session, scope: TaxCertificationScope) -> dict:
    from app.modules.super_admin.models import ReconciliationRun

    rows = db.query(ReconciliationRun).order_by(ReconciliationRun.id.desc()).limit(5).all()
    return {"attached": bool(rows), "latest_runs": [
        {"id": r.id, "state": getattr(r.state, "name", str(r.state)),
         "created_at": r.created_at.isoformat() if getattr(r, "created_at", None) else None} for r in rows],
        "note": None if rows else "No reconciliation run recorded."}


def _file_present(name: str) -> dict:
    p = _DOCS / name
    return {"document": name, "present": p.is_file()}


def _mfa_check() -> dict:
    """FAIL while either MFA server setting is false: MFA must be on before a governed tax release is signed."""
    from app.modules.tax.certification_service import mfa_off_problem

    problem = mfa_off_problem()
    return {"check": "MFA_ON", "status": "FAIL" if problem else "PASS", "detail": problem or "Both MFA settings are on."}


def build_bundle(db: Session, scope_id: int, actor) -> dict:
    scope = get_scope(db, scope_id)
    now = _now()
    verdict = go_no_go(scope, now)
    gates = gate_evidence_view(db, scope)
    bundle = {
        "kind": "release_evidence_bundle", "generated_at": now.isoformat(), "generated_by_id": actor.id,
        "read_only_notice": "Generated from existing records. Nothing in this bundle was approved, signed or "
                            "filled in by the system.",
        "scope": {
            "id": scope.id, "title": scope.title, "state": scope.state.name,
            "jurisdiction_code": scope.jurisdiction_code, "seller_ref": scope.seller_ref,
            "scenario": scope.scenario, "tax_route": scope.tax_route, "fx_policy": scope.fx_policy,
            "payment_model": scope.payment_model, "document_capability": scope.document_capability,
            "decision": verdict["decision"], "blocking": verdict["blocking"],
            "live_eligible_state": scope.state in LIVE_STATES,
            "effective_flags": effective_flags(scope, now),
        },
        "build": {"release_id": scope.release_id, "build_sha": scope.build_sha, "config_hash": scope.config_hash,
                  "environment": os.environ.get("ENVIRONMENT") or os.environ.get("APP_ENV") or "unspecified"},
        "mfa_switches": _mfa_check(),
        "rule_pack": _pack_info(db, scope),
        "gates": gates, "gate_summary": _gate_summary(gates),
        "test_results": _junit(scope),
        "acceptance_matrix": _matrix_rows(scope),
        "reconciliation": _reconciliation(db, scope),
        "sample_documents": _documents(db, scope),
        "supporting_documents": [_file_present(n) for n in (
            "DRILL_CHECKLISTS.md", "RESTORE_DRILL.md", "CLOSEOUT_REGISTER.md", "OPEN_ROWS_TRIAGE.md",
            "STRIPE_SANDBOX_EVIDENCE.md")],
        "drill_records": {"attached": False, "note": "Drill outcomes are recorded by people against "
                          "DRILL_CHECKLISTS.md; none are imported automatically."},
        "defect_dispositions": {"attached": False, "note": "Defect dispositions are recorded by Engineering + QA "
                                "(G4); none are imported automatically."},
        "data_isolation_tests": {"attached": True, "tests": [
            "tests/test_tax_tenant_isolation_guards.py", "tests/privacy/test_idor_r314.py",
            "tests/privacy/test_idor_billing_r314b.py"]},
        "sign_off": {f: None for f in PERSON_FIELDS} | {f"{f}_status": REQUIRED for f in PERSON_FIELDS},
    }
    PlatformAuditService(db).log_no_commit(
        actor_id=actor.id, action=PlatformAuditAction.TAX_CERTIFICATION_CHANGE,
        entity_type="tax_release_evidence_bundle", entity_id=scope.id,
        metadata={"kind": "release_evidence_export", "scope_id": scope.id, "decision": verdict["decision"],
                  "gates_missing": bundle["gate_summary"]["missing"]},
        reason="Release evidence bundle exported (read-only)")
    db.commit()
    return eb.seal(bundle)


def render_summary_html(bundle: dict) -> str:
    esc = lambda v: html.escape("—" if v is None or v == "" else str(v))  # noqa: E731
    s = bundle["scope"]
    parts = [
        "<!doctype html><meta charset='utf-8'><title>Release evidence summary</title>",
        f"<h1>Release evidence — {esc(s['title'])}</h1>",
        f"<p>{esc(bundle['read_only_notice'])}</p>",
        f"<p>Country {esc(s['jurisdiction_code'])} · seller {esc(s['seller_ref'])} · state {esc(s['state'])} · "
        f"decision {esc(s['decision'])} · build {esc(bundle['build']['build_sha'])}</p>",
        "<h2>Gates G1–G8</h2><table border='1' cellpadding='4'><tr><th>Gate</th><th>Owner role</th>"
        "<th>Result</th><th>Evidence</th><th>Reference</th></tr>",
    ]
    for g in bundle["gates"]:
        parts.append(f"<tr><td>{esc(g['gate'])} {esc(g['name'])}</td><td>{esc(g['owner_role'])}</td>"
                     f"<td>{esc(g['result'])}</td><td>{esc(g['evidence_status'])}</td><td>{esc(g['evidence_ref'])}</td></tr>")
    parts.append("</table>")
    tr = bundle["test_results"]
    parts.append(f"<h2>Test results</h2><p>{esc(tr['note'] or tr['totals'])}</p>")
    parts.append("<h2>Sign-off (people only)</h2><ul>")
    for f in PERSON_FIELDS:
        parts.append(f"<li>{esc(f.replace('_', ' '))}: <b>REQUIRED</b> — empty until a person completes it</li>")
    parts.append("</ul>")
    parts.append(f"<p>Seal (sha-256): {esc(bundle.get('bundle_sha256'))}</p>")
    return "".join(parts)
