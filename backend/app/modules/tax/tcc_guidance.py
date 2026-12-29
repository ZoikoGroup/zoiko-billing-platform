"""Read-only facts that guide the Tax Control Center (29 Dec 2026, items 162 to 168).

Nothing here decides, blocks or changes anything: the commit the server runs, which coded rule-pack versions are kept in
retention.json, who may still decide companies' requests for a market, and the records a launch gate can point to.
"""
import pathlib
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.core.people import person_label
from app.modules.tax.enums import EvidenceStatus, PlatformVersionStatus

# ── item 163: the commit this server runs ────────────────────────────────

_SHA = re.compile(r"^[0-9a-f]{40}$")


def read_commit(start: pathlib.Path) -> Optional[str]:
    """HEAD of the git checkout that holds `start`, read from its files (no git command). None outside a checkout."""
    for folder in (start, *start.parents):
        git = folder / ".git"
        if git.exists():
            break
    else:
        return None
    try:
        if git.is_file():                                                    # a worktree: "gitdir: <path>"
            git = (folder / git.read_text(encoding="utf-8").split(":", 1)[1].strip()).resolve()
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head if _SHA.match(head) else None
        ref = head.split(":", 1)[1].strip()
        common = git / "commondir"
        shared = (git / common.read_text(encoding="utf-8").strip()).resolve() if common.exists() else git
        for base in (git, shared):
            if (base / ref).exists():
                sha = (base / ref).read_text(encoding="utf-8").strip()
                return sha if _SHA.match(sha) else None
        for line in (shared / "packed-refs").read_text(encoding="utf-8").splitlines():
            if line.endswith(f" {ref}"):
                return line.split(" ", 1)[0]
    except (OSError, IndexError, UnicodeDecodeError):
        return None
    return None


#: Read once, when the server starts: a later deploy changes the folder before it restarts the server.
RUNNING_COMMIT = read_commit(pathlib.Path(__file__).resolve().parent)


# ── item 162: versions kept in retention.json ────────────────────────────

def is_retained(code: str, version: str, code_hash: Optional[str]) -> bool:
    """Listed in retention.json, not retired, with the hash of the running code. The file itself, whatever the publish gate."""
    from app.modules.tax.rule_pack_retention import entry

    item = entry(code, version)
    return bool(item and not item.get("retired") and item.get("code_hash") == code_hash)


# ── item 166: who may still decide companies' requests for a market ──────

def tenant_deciders(db: Session, availability, user) -> dict:
    """The same rule `tenant_approvals.market_conflict` enforces, for this version: display only."""
    from app.modules.auth.models import PlatformRole
    from app.modules.tax.tenant_approvals import active_approvers, market_part

    able = [u for u in active_approvers(db) if not market_part(availability, u.id)]
    part = market_part(availability, user.id)
    approver = user.has_platform_role(PlatformRole.TENANT_TAX_APPROVER)
    return {
        "people": [person_label(u) for u in able],
        "you_can": approver and not part,
        "not_you": f"you {part} this market" if part else None if approver else "you don't hold the Tenant Tax Approver role",
        # Who is left if you approve or publish this version.
        "without_you": [person_label(u) for u in able if u.id != user.id],
    }


# ── item 167: what a launch gate can point to ────────────────────────────

def _day(value) -> str:
    return f"{value.day} {value:%b %Y}" if value else "no date"


_EXPORTED = {"TaxLegalSourceRevision": "source", "TaxRateStaging": "rate", "TaxCodeSetVersion": "tax-code set",
             "TaxRulePackVersion": "rule pack", "TaxMarketAvailabilityVersion": "market availability"}


def gate_references(db: Session, country: Optional[str] = None) -> dict:
    """Groups of ready-made references, newest first. With a country (GB, AU, …): its own records and those of no country."""
    from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion, TaxRulePackVersion
    from app.modules.tax.rate_format import rate_text
    from app.modules.tax.regression_models import TaxRegressionReport
    from app.modules.tax.registry_models import TaxLegalSourceRevision, TaxRateStaging, TaxRateVersion
    from app.modules.tax.rule_pack_signoff import fixture_counts
    from app.modules.tax.source_lifecycle import retired_ids

    wanted = (country or "").split("-")[0].upper() or None

    def here(*jurisdictions) -> bool:
        codes = {str(j).split("-")[0] for j in jurisdictions if j}
        return not wanted or not codes or wanted in codes

    sources = db.query(TaxLegalSourceRevision).filter(
        TaxLegalSourceRevision.evidence_status == EvidenceStatus.CAPTURED).order_by(TaxLegalSourceRevision.id.desc()).all()
    gone = retired_ids(db, [s.id for s in sources])
    place = lambda s: getattr(getattr(s.authority, "jurisdiction", None), "code", None)      # noqa: E731
    source_refs = [f"{s.handoff_ref + ': ' if s.handoff_ref else 'Source: '}{s.title} (rev {s.id}), captured {_day(s.retrieved_at)}"
                   for s in sources if s.id not in gone and here(place(s))]

    rates = {}
    for r in db.query(TaxRateVersion).order_by(TaxRateVersion.id.desc()):
        if here(r.jurisdiction.code if r.jurisdiction else None):
            rates[r.id] = (f"{r.component.code} {r.tax_code} {rate_text(r.rate_percent)} from {_day(r.valid_from)} "
                           f"(rate version {r.id}, {r.status.name.lower()})")

    packs = [p for p in db.query(TaxRulePackVersion).filter(TaxRulePackVersion.status != PlatformVersionStatus.WITHDRAWN)
             .order_by(TaxRulePackVersion.id.desc()) if here(*[m.get("jurisdiction_code") for m in p.markets or []])]
    pack_refs = []
    for p in packs:
        c = fixture_counts(db, p)
        state = f"{c['signed']} of {c['total']} fixtures signed" if c["total"] else "no fixtures to sign"
        report = p.golden_test_report if isinstance(p.golden_test_report, dict) else None
        tests = f"; golden report {report.get('passed')} passed, {report.get('failed')} failed" if report else ""
        pack_refs.append(f"{p.code} v{p.version} (rule pack {p.id}, {p.status.name.replace('_', ' ').lower()}): {state}{tests}")

    named = {("rule_pack", p.id): f"{p.code} v{p.version}" for p in packs}
    for s in db.query(TaxRateStaging):
        if s.component is not None and here(s.component.jurisdiction.code if s.component.jurisdiction else None):
            named[("rate", s.id)] = f"{s.component.code} {s.tax_code} {rate_text(s.rate_percent, empty='no rate')}"
    runs = [f"Regression run {r.id} of {named[(r.subject_kind, r.subject_id)]}: {r.changed_count} of {r.case_count} test cases "
            f"changed, {_day(r.generated_at)}"
            for r in db.query(TaxRegressionReport).order_by(TaxRegressionReport.id.desc()) if (r.subject_kind, r.subject_id) in named]

    mine = {("TaxRulePackVersion", p.id) for p in packs} | {("TaxRateStaging", i) for kind, i in named if kind == "rate"}
    mine |= {("TaxLegalSourceRevision", s.id) for s in sources if here(place(s))}
    mine |= {("TaxMarketAvailabilityVersion", m.id) for m in db.query(TaxMarketAvailabilityVersion)
             if here(m.jurisdiction.code if m.jurisdiction else None)}
    exports = []
    for e in db.query(PlatformAuditLog).filter(PlatformAuditLog.action == PlatformAuditAction.TAX_EVIDENCE_BUNDLE_EXPORTED,
                                               PlatformAuditLog.entity_type.in_(list(_EXPORTED))).order_by(PlatformAuditLog.id.desc()).limit(200):
        sha = (e.metadata_ or {}).get("bundle_sha256")
        if sha and (e.entity_type == "TaxCodeSetVersion" or (e.entity_type, e.entity_id) in mine):
            exports.append(f"Evidence export of {_EXPORTED[e.entity_type]} {e.entity_id}, {_day(e.created_at)}, SHA-256 {sha[:12]}")

    groups = (("sources", "Sources with evidence", source_refs), ("rates", "Rate versions", list(rates.values())),
              ("rule_packs", "Rule packs", pack_refs), ("regression", "Regression runs", runs),
              ("exports", "Evidence exports", exports))
    return {"groups": [{"key": key, "label": label, "items": list(dict.fromkeys(items))} for key, label, items in groups]}
