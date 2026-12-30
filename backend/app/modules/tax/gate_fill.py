"""Launch gates filled from the app's own records (items 237 and 240, 30 Dec 2026).

Suggestions only. Every text is read from a record that exists (a source revision, a golden report, a signature, an export)
and says where it came from; a record that is missing leaves the gate empty and says what is missing. The person can change
everything before saving, and a filled draft goes through the same checks (gate_sources), the same validation and the same
two people as one that was typed. Nothing here submits, approves or publishes."""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.enums import (
    TRANSACTION_CLASS_LABELS, EvidenceStatus, GateStatus, MarketGate, PlatformVersionStatus, RedistributionPermission,
    SourceTier, TaxOperatingMode, TransactionClass,
)

TCC = "/super-admin/tax"
LIMIT = 1000                                        # GateEvidence.evidence_ref
NO_PROVIDER = "Not applicable: no tax provider is used."
_USABLE = {PlatformVersionStatus.PENDING_REVIEW, PlatformVersionStatus.VALIDATED, PlatformVersionStatus.VALIDATION_FAILED,
           PlatformVersionStatus.IN_APPROVAL, PlatformVersionStatus.APPROVED, PlatformVersionStatus.SCHEDULED,
           PlatformVersionStatus.ACTIVE}
#: One of these is open or live: a second draft of the same sale type would only compete with it.
_TAKEN = _USABLE
_DECISION_REF = re.compile(r"\bDEC-[0-9A-Za-z][0-9A-Za-z-]*")


def _day(value) -> str:
    return f"{value.day} {value:%b %Y}" if value else "no date"


def _who(db: Session, user_id: Optional[int]) -> str:
    from app.core.people import display_name
    from app.modules.auth.models import User

    user = db.get(User, user_id) if user_id else None
    return display_name(user) or getattr(user, "email", None) or "a removed account"


def _filled(text: str, came_from: list, *, status: str = GateStatus.PASSED.name, notes: Optional[str] = None, missing: Optional[str] = None) -> dict:
    if len(text) > LIMIT:
        return _empty(f"The records make {len(text)} characters and the field holds {LIMIT}. Use Insert reference and choose fewer.", came_from)
    return {"evidence_ref": text, "status": status, "notes": notes, "from": came_from, "missing": missing}


def _empty(missing: str, came_from: Optional[list] = None) -> dict:
    return {"evidence_ref": "", "status": GateStatus.NOT_STARTED.name, "notes": None, "from": came_from or [], "missing": missing}


def _link(label: str, path: str) -> dict:
    return {"label": label, "link": f"{TCC}/{path}"}


def short_class(value: TransactionClass) -> str:
    return re.sub(r" \(such as [^)]*\)", "", TRANSACTION_CLASS_LABELS[value]).lower()


def own_reference(row) -> str:
    return f"Market availability #{row.id}, {row.jurisdiction.code} {row.tax_type.code}, {short_class(row.transaction_class)}"


def pack_for(db: Session, country: str, tax_type: str, transaction_class: Optional[TransactionClass] = None):
    """The rule pack a market of this country rests on: the active one, otherwise the newest that is still open."""
    from app.modules.tax.policy_models import TaxRulePackVersion as P

    rows = [p for p in db.query(P).filter(P.status.in_(_USABLE)).order_by(P.id.desc())
            if any((m.get("jurisdiction_code"), m.get("tax_type")) == (country, tax_type) for m in p.markets or [])
            and (transaction_class is None or transaction_class.name in ((p.coverage or {}).get("transaction_classes") or []))]
    return next((p for p in rows if p.status == PlatformVersionStatus.ACTIVE), rows[0] if rows else None)


# ── one gate each ────────────────────────────────────────────────────────

def _sources(db: Session, pack) -> list:
    """(reference, the captured revision in use or None) for every source the pack's own code cites."""
    from app.modules.tax.registry_models import TaxLegalSourceRevision
    from app.modules.tax.rule_pack_panel import live_sources

    out = []
    for s in live_sources(db, pack):
        row = db.get(TaxLegalSourceRevision, s["source_id"]) if s["source_id"] else None
        out.append((s["handoff_ref"], row if row is not None and s["approved"] else None, s["reason"]))
    return out


def _legal(db: Session, country: str, cited: list) -> dict:
    from app.modules.tax.gate_sources import GateSources
    from app.modules.tax.registry_models import TaxLegalSourceRevision as S

    def primary(row):
        return row is not None and row.source_tier == SourceTier.PRIMARY_LEGAL_INSTRUMENT

    row = next((r for _, r, _ in cited if primary(r)), None)
    if row is None:
        register = GateSources(db)
        row = next((s for s in db.query(S).filter(S.evidence_status == EvidenceStatus.CAPTURED, S.reviewer_user_id.isnot(None),
                                                 S.source_tier == SourceTier.PRIMARY_LEGAL_INSTRUMENT).order_by(S.id.desc())
                    if (getattr(getattr(s.authority, "jurisdiction", None), "code", None) or "").split("-")[0] == country
                    and s.redistribution_permission != RedistributionPermission.DENIED and not register.replaced_by(s.id)), None)
    if row is None:
        return _empty("No approved primary legal source is in the register for this country.", [_link("Source register", "sources")])
    ref = row.handoff_ref or "Source"
    return _filled(f"{ref}: {row.title} (rev {row.id})", [_link(f"{ref} rev {row.id}", f"sources?source={row.id}")])


def _provenance(db: Session, pack, cited: list) -> dict:
    from app.modules.tax import source_manifest

    if pack is None:
        return _empty("No rule pack covers this market, so its sources are not known.", [_link("Rule packs", "rule-packs")])
    if not cited:
        return _empty(f"{pack.code} v{pack.version} cites no source.", [_link(f"Rule pack #{pack.id}", f"rule-packs?open={pack.id}")])
    bad = [f"{ref} ({why})" for ref, row, why in cited if row is None]
    links = [_link(f"{ref} rev {row.id}", f"sources?source={row.id}") for ref, row, _ in cited if row is not None]
    if bad:
        return _empty(f"Not approved in the source register: {'; '.join(bad)}.", links or [_link("Source register", "sources")])
    text = "; ".join(f"{ref} (rev {row.id}), captured {_day(row.retrieved_at)}" for ref, row, _ in cited)
    checks = source_manifest.confirmed_matches(db)
    groups: dict = {}
    unchecked = []
    for ref, row, _ in cited:
        hit = checks.get(row.id)
        if hit is None:
            unchecked.append(ref)
        else:
            groups.setdefault((hit["by"], hit["day"], hit["id"]), []).append(ref)
    said = [f"SHA-256 of {', '.join(refs)} compared by {by} on {day}" for (by, day, _), refs in groups.items()]
    links += [_link(f"Manifest comparison #{i}", f"sources?manifest={i}") for _, _, i in groups]
    note = f"SHA-256 not compared with a manifest yet: {', '.join(unchecked)}." if unchecked else None
    return _filled(". ".join([text, *said]), links, missing=note)


def _tests(db: Session, pack) -> dict:
    from app.modules.tax.regression_models import TaxRegressionReport as R

    if pack is None:
        return _empty("No rule pack covers this market.", [_link("Rule packs", "rule-packs")])
    name, where = f"rule pack #{pack.id}", f"rule-packs?open={pack.id}"
    report = pack.golden_test_report if isinstance(pack.golden_test_report, dict) else {}
    run = db.query(R).filter(R.subject_kind == "rule_pack", R.subject_id == pack.id).order_by(R.id.desc()).first()
    parts, missing = [], []
    if report.get("commit"):
        ci = f", run {report['ci_run_url']}" if report.get("ci_run_url") else ""
        parts.append(f"Golden report of {pack.code} v{pack.version}: {report.get('suite')}, {report.get('passed')} passed, "
                     f"{report.get('failed')} failed, commit {str(report['commit'])[:12]}{ci}")
        if int(report.get("failed") or 0) or not int(report.get("passed") or 0):
            missing.append(f"The golden report of {name} has failures")
    else:
        missing.append(f"No golden report attached to {name}")
    if run is not None:
        parts.append(f"Regression run {run.id}, {_day(run.generated_at)}: {run.changed_count} difference{'' if run.changed_count == 1 else 's'} "
                     f"in {run.case_count} test cases")
    else:
        missing.append(f"No regression run for {name}")
    said = ". ".join(missing) + "." if missing else None
    if not report.get("commit"):
        return _empty(said, [_link(f"Rule pack #{pack.id}", where)])
    failed = any("failures" in m for m in missing)
    return _filled(". ".join(parts), [_link(f"Rule pack #{pack.id}: golden report", where)], missing=said,
                   status=GateStatus.NOT_STARTED.name if failed else GateStatus.PASSED.name)


def _signed(db: Session, pack) -> dict:
    from app.modules.tax.rule_pack_review import counting_decisions, signable_fixtures

    if pack is None:
        return _empty("No rule pack covers this market.", [_link("Rule packs", "rule-packs")])
    where = [_link(f"Rule pack #{pack.id}: fixtures", f"rule-packs?open={pack.id}&section=fixtures")]
    ids = [f["fixture_id"] for f in signable_fixtures(pack)]
    if not ids:
        return _empty(f"Rule pack #{pack.id} has no fixture to sign.", where)
    done = counting_decisions(db, pack)
    signed = [done[i] for i in ids if done.get(i, {}).get("decision") == "signed"]
    if len(signed) < len(ids):
        return _empty(f"{len(signed)} of {len(ids)} fixtures of rule pack #{pack.id} are signed.", where)
    people = list(dict.fromkeys(_who(db, d["actor_id"]) for d in signed))
    refs = list(dict.fromkeys(m for d in signed for m in _DECISION_REF.findall(d.get("reason") or "")))
    entry = max(signed, key=lambda d: d["id"])
    return _filled(f"{pack.code} v{pack.version}: {len(signed)} of {len(ids)} fixtures signed by {' and '.join(people)}, "
                   f"{_day(entry['at'])}, " + (f"decision {', '.join(refs)}" if refs else f"audit entry {entry['id']}"), where)


def _provider(mode: TaxOperatingMode) -> dict:
    if mode == TaxOperatingMode.NATIVE_RULEPACK_APPROVED:
        return _filled("", [], status=GateStatus.NOT_APPLICABLE.name, notes=NO_PROVIDER)
    if mode == TaxOperatingMode.PROVIDER_APPROVED:
        return _empty("The app holds no provider contract or recovery-test record. Write the reference yourself.",
                      [_link("Provider operations", "provider-operations")])
    return _empty("Nothing is recorded about a provider for this mode.")


def _export(db: Session, pack) -> dict:
    from app.modules.super_admin.models import PlatformAuditAction, PlatformAuditLog as L

    if pack is None:
        return _empty("No rule pack covers this market.", [_link("Rule packs", "rule-packs")])
    where = [_link(f"Rule pack #{pack.id}: evidence", f"rule-packs?open={pack.id}&section=evidence")]
    e = db.query(L).filter(L.action == PlatformAuditAction.TAX_EVIDENCE_BUNDLE_EXPORTED, L.entity_type == "TaxRulePackVersion",
                           L.entity_id == pack.id).order_by(L.id.desc()).first()
    meta = (e.metadata_ or {}) if e is not None else {}
    if not meta.get("bundle_sha256"):
        return _empty(f"The evidence of rule pack #{pack.id} has not been exported yet.", where)
    size = f", {meta['size_bytes']:,} bytes" if meta.get("size_bytes") else ""
    return _filled(f"Evidence export of rule pack {pack.id}, {_day(e.created_at)}: "
                   f"{meta.get('filename') or f'tax-evidence-rule_pack-{pack.id}.json'}{size}, SHA-256 {meta['bundle_sha256']}", where)


def fill(db: Session, *, jurisdiction, tax_type, transaction_class: TransactionClass, mode: TaxOperatingMode, existing=None) -> dict:
    """{gate: {evidence_ref, status, notes, from: [{label, link}], missing}} for one market."""
    country = (jurisdiction.country_code or jurisdiction.code or "").split("-")[0]
    pack = pack_for(db, jurisdiction.code, tax_type.code, transaction_class)
    cited = _sources(db, pack) if pack is not None else []
    G = MarketGate
    gates = {G.LEGAL_AUTHORITY_AND_USAGE_RIGHTS: _legal(db, country, cited), G.SOURCE_PROVENANCE_AND_FRESHNESS: _provenance(db, pack, cited),
             G.RESOLUTION_AND_DETERMINATION_TESTS: _tests(db, pack), G.GOLDEN_TESTS_SIGNED_OFF: _signed(db, pack),
             G.PROVIDER_CONTRACTS_AND_RECOVERY: _provider(mode), G.UI_AND_AUDIT_EVIDENCE: _export(db, pack),
             G.AVAILABILITY_REGISTRY_UPDATED: _filled(own_reference(existing), [_link(f"Market #{existing.id}", f"availability?open={existing.id}")])
             if existing is not None else _empty("Filled with the market's own number when the draft is saved.")}
    return {"rule_pack": {"id": pack.id, "code": pack.code, "version": pack.version, "status": pack.status.name} if pack is not None else None,
            "gates": {g.name: v for g, v in gates.items()}}


def market_refs(db: Session, jurisdiction_id: int, tax_type_id: int) -> tuple:
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    where, tax = db.get(TaxJurisdiction, jurisdiction_id), db.get(TaxTypeDefinition, tax_type_id)
    if where is None or tax is None:
        raise NotFoundException("Market", f"{jurisdiction_id}/{tax_type_id}")
    return where, tax


# ── after Save draft: gate 07 ────────────────────────────────────────────

def fill_own_number(db: Session, actor_id: int, row):
    """Gate 07 names the market's own number, which exists only once the draft is saved. Left alone when a person wrote it."""
    from app.modules.tax.policy_service import MarketAvailabilityService

    name = MarketGate.AVAILABILITY_REGISTRY_UPDATED.name
    entry = (row.gates or {}).get(name) or {}
    if (entry.get("evidence_ref") or "").strip() or (entry.get("status") or GateStatus.NOT_STARTED.name).upper() != GateStatus.NOT_STARTED.name:
        return row
    return MarketAvailabilityService(db).amend(actor_id=actor_id, version_id=row.id, changes={"gates": {name: {
        **entry, "status": GateStatus.PASSED.name, "evidence_ref": own_reference(row)}}})


# ── item 240: every sale type of a country ──────────────────────────────

def _plan(db: Session, country: str) -> tuple:
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as M
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    country = (country or "").upper()
    where = db.query(TaxJurisdiction).filter(TaxJurisdiction.code == country).first()
    if where is None:
        raise NotFoundException("Country", country)
    pack = tax = None
    for t in db.query(TaxTypeDefinition).order_by(TaxTypeDefinition.id):
        found = pack_for(db, country, t.code)
        if found is not None and (pack is None or found.status == PlatformVersionStatus.ACTIVE):
            pack, tax = found, t
    if pack is None:
        raise BadRequestException(f"No rule pack covers {where.name} yet. Register one first.")
    rows = []
    for name in (pack.coverage or {}).get("transaction_classes") or []:
        cls = TransactionClass[name]
        taken = db.query(M).filter(M.jurisdiction_id == where.id, M.tax_type_id == tax.id, M.transaction_class == cls,
                                   M.status.in_(_TAKEN)).order_by(M.id.desc()).first()
        rows.append((cls, taken))
    return where, tax, pack, rows


def draft_all_preview(db: Session, country: str) -> dict:
    where, tax, pack, rows = _plan(db, country)
    items = []
    for cls, taken in rows:
        items.append({"transaction_class": cls.name, "label": TRANSACTION_CLASS_LABELS[cls],
                      "existing": {"id": taken.id, "status": taken.status.name} if taken is not None else None,
                      "gates": None if taken is not None else fill(db, jurisdiction=where, tax_type=tax, transaction_class=cls,
                                                                  mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED)["gates"]})
    return {"country": where.code, "name": where.name, "tax_type": tax.code, "rule_pack": {"id": pack.id, "code": pack.code, "version": pack.version},
            "items": items, "to_draft": sum(1 for i in items if i["existing"] is None)}


def draft_all(db: Session, actor_id: int, country: str, classes: list) -> list:
    """One ordinary draft per chosen sale type. Each still has to be validated, submitted, approved and published on its own."""
    from app.modules.tax.policy_service import MarketAvailabilityService

    where, tax, _, rows = _plan(db, country)
    open_ = {cls for cls, taken in rows if taken is None}
    wanted = [TransactionClass[c] for c in dict.fromkeys(classes)]
    if not wanted:
        raise BadRequestException("Tick at least one sale type first.")
    wrong = [c.name for c in wanted if c not in open_]
    if wrong:
        raise BadRequestException(f"Already open or live, or not covered by the rule pack: {', '.join(wrong)}. Reload and try again.")
    svc, out = MarketAvailabilityService(db), []
    for cls in wanted:
        gates = fill(db, jurisdiction=where, tax_type=tax, transaction_class=cls, mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED)["gates"]
        row = svc.draft(actor_id=actor_id, jurisdiction_id=where.id, tax_type_id=tax.id, transaction_class=cls,
                        mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED, notes="Gates filled from records; check each one before submitting.",
                        gates={k: {"status": g["status"], "evidence_ref": g["evidence_ref"], "notes": g["notes"] or ""} for k, g in gates.items()})
        out.append(fill_own_number(db, actor_id, row))
    return out
