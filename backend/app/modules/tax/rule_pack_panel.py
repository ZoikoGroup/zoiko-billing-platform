"""What the rule-pack panel shows about ONE registry version (28 Dec 2026, items 24, 25 and 28).

Read-only. Everything is taken from the version the row itself runs (``code_version_of``), never from the catalogue
default: the panel used to show version 1's sources and version 1's checklist beside version 3.

* ``panel_view``: the registry row, the coded pack it runs, newer coded versions, and the live status of every source
  that version declares in code.
* ``checklist``: the Tax Lead's sign-off checklist, written from the version's own declarations. An item is OK or FAILED
  only where live data can decide it; everything a person must judge stays MANUAL. It ticks nothing, stores nothing and
  opens no gate: the publish checks are in ``RulePackService``.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.modules.tax.engines import rule_pack_class
from app.modules.tax.enums import PlatformVersionStatus, TaxOperatingMode
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion, TaxRulePackVersion, code_version_of
from app.modules.tax.policy_service import source_dependency_status, view_rule_pack
from app.modules.tax.registry_models import TaxJurisdiction
from app.modules.tax.rule_pack_signoff import fixture_counts

OK, FAILED, MANUAL = "OK", "FAILED", "MANUAL"


def _words(value) -> str:
    return str(value or "").replace("_", " ").lower()


def declared_sources(row: TaxRulePackVersion) -> list:
    """The source refs the version's own code declares; the row's recorded refs when that code no longer ships."""
    pack = rule_pack_class(row.code, code_version_of(row))
    if pack is not None:
        return list(getattr(pack, "source_refs", ()) or ())
    return [d.get("handoff_ref") for d in (row.source_dependencies or []) if isinstance(d, dict)]


def live_sources(db: Session, row: TaxRulePackVersion) -> list:
    return [source_dependency_status(db, ref) for ref in declared_sources(row)]


def _people(db: Session, view: dict) -> dict:
    """{user id: "Name (email)"} for everyone the version names, so the panel never shows a raw id. Someone who has left
    the tax team is still named: the staff list the screen loads holds current tax staff only."""
    from app.core.people import person_label
    from app.modules.auth.models import User

    ids = {view.get(k) for k in ("created_by_user_id", "maker_user_id", "checker_user_id", "publisher_user_id", "scheduled_by_user_id")}
    for nested in (view.get("pending_cancellation"), view.get("rollback")):
        ids |= {v for k, v in (nested or {}).items() if k in ("proposed_by", "decided_by")}
    return {uid: person_label(db.get(User, uid), "a removed account") for uid in ids - {None}}


def _versions_in_use(db: Session, row: TaxRulePackVersion) -> list:
    """The other published versions of the same pack, so a draft beside them is never read as the one in force."""
    return [v for (v,) in db.query(TaxRulePackVersion.version).filter(
        TaxRulePackVersion.code == row.code, TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE,
        TaxRulePackVersion.id != row.id).order_by(TaxRulePackVersion.id)]


def panel_view(db: Session, row: TaxRulePackVersion, registered: Optional[set] = None) -> dict:
    """The one shape every rule-pack response has, so nothing is blank after registering or validating."""
    from app.modules.tax.rule_pack_integrity import newer_unregistered, runs_view

    if registered is None:
        registered = {str(v) for (v,) in db.query(TaxRulePackVersion.version).filter(
            TaxRulePackVersion.code == row.code, TaxRulePackVersion.status != PlatformVersionStatus.WITHDRAWN)}
    view = view_rule_pack(row)
    return {**view, "people": _people(db, view), "versions_in_use": _versions_in_use(db, row), "runs": runs_view(row),
            "newer_code_versions": newer_unregistered(row.code, registered), "live_sources": live_sources(db, row)}


# ── checklist ──────────────────────────────────────────────────────────

def _item(key: str, label: str, state: str, detail: Optional[str] = None) -> dict:
    return {"key": key, "label": label, "state": state, "detail": detail}


def _jurisdiction(db: Session, code: str) -> Optional[TaxJurisdiction]:
    return db.query(TaxJurisdiction).filter(TaxJurisdiction.code == code).first()


def _rate_items(db: Session, row: TaxRulePackVersion, pack) -> list:
    """One item per (component, tax code) the pack reads. A standard rate must be published; for another treatment a
    missing row is a person's decision, because the pack then holds those lines instead of charging them."""
    from app.modules.tax.registry_service import RegistryReadService, jurisdiction_local_today

    components = (row.coverage or {}).get("registry_component")
    components = components if isinstance(components, list) else [components]
    components = [c for c in components if c and "<" not in c]
    markets = row.markets or []
    if not components or len(markets) != 1:
        return [_item("rates", "Rates published for each country the pack covers", MANUAL,
                      "This pack reads the rate of each buyer country. Check them on the Rates tab.")]
    where = _jurisdiction(db, markets[0].get("jurisdiction_code"))
    if where is None:
        return [_item("rates", "Rates published", FAILED, "The jurisdiction is not in the registry.")]
    as_of = row.valid_from or jurisdiction_local_today(where) or datetime.now(timezone.utc).date()
    found = RegistryReadService(db).lookup_rates(jurisdiction_id=where.id, as_of=as_of)["items"]
    treatments = getattr(pack, "treatments", None) or {"GENERAL": ("STANDARD", None, "STANDARD", True)}
    out = []
    for component in components:
        for scope, (tax_code, _outcome, _reporting, _positive) in treatments.items():
            rows = [i for i in found if (i["component_code"], i["tax_code"], i["product_scope"]) == (component, tax_code, scope)]
            required = scope == "GENERAL"
            if len(rows) == 1:
                from app.modules.tax.rate_format import rate_text

                state, detail = OK, f"{rate_text(rows[0]['rate_percent'])} on {as_of.isoformat()}"
            else:
                state = FAILED if required else MANUAL
                detail = (f"No published rate on {as_of.isoformat()}."
                          + ("" if required else " Lines with this treatment are held, never charged 0%."))
            out.append(_item(f"rate:{component}:{tax_code}", f"Rate published: {component} {_words(tax_code)}", state, detail))
    return out


def _market_item(db: Session, row: TaxRulePackVersion) -> dict:
    classes = (row.coverage or {}).get("transaction_classes") or []
    open_ = {(a.jurisdiction.code, a.tax_type.code, a.transaction_class.name) for a in db.query(TaxMarketAvailabilityVersion).filter(
        TaxMarketAvailabilityVersion.status == PlatformVersionStatus.ACTIVE,
        TaxMarketAvailabilityVersion.mode == TaxOperatingMode.NATIVE_RULEPACK_APPROVED) if a.jurisdiction and a.tax_type}
    wanted = [(m.get("jurisdiction_code"), m.get("tax_type"), c) for m in row.markets or [] for c in classes]
    closed = [w for w in wanted if w not in open_]
    listed = ", ".join(f"{j} {_label_class(c)}" for j, _t, c in closed[:4]) + (f" and {len(closed) - 4} more" if len(closed) > 4 else "")
    return _item("market", f"Market open for {', '.join(_label_class(c) for c in classes) or 'its sale types'}",
                 FAILED if closed or not wanted else OK, f"Not open yet: {listed}." if closed else None)


def _label_class(name: str) -> str:
    side, _, what = str(name).partition("_")
    return f"{side} {_words(what)}"


def _people_item(db: Session, row: TaxRulePackVersion) -> dict:
    from app.core.people import person_label
    from app.modules.auth.models import User

    def name(uid):
        return person_label(db.get(User, uid), "a removed account") if uid else None

    makers = [u for u in dict.fromkeys((row.created_by_user_id, row.maker_user_id)) if u]
    who = " and ".join(name(u) for u in makers) or "the system"
    label = "Two different people: one drafts and submits, another approves"
    if row.checker_user_id:
        return _item("people", label, FAILED if row.checker_user_id in makers else OK,
                     f"Drafted or submitted by {who}; decided by {name(row.checker_user_id)}.")
    return _item("people", label, MANUAL, f"Drafted or submitted by {who}. Someone else must approve and publish.")


def checklist(db: Session, row: TaxRulePackVersion) -> dict:
    from app.modules.tax import tcc_guidance
    from app.modules.tax.regression.runner import currency_problem
    from app.modules.tax.rule_pack_integrity import MATCH, integrity_of
    from app.modules.tax.rule_pack_retention import entry

    pack = rule_pack_class(row.code, code_version_of(row))
    cov = row.coverage or {}
    items = [_item(f"source:{s['handoff_ref']}", f"Source {s['handoff_ref']} approved", OK if s["approved"] else FAILED,
                   s["title"] if s["approved"] else s["reason"]) for s in live_sources(db, row)]
    if not items:
        items.append(_item("sources", "Legal sources", MANUAL, "This version declares no source. Decide whether that is enough."))
    items += _rate_items(db, row, pack)
    items.append(_item("scope", "Scope confirmed", MANUAL, cov.get("summary")))
    limited = cov.get("digital_registry_product_scopes")
    if limited:
        names = ", ".join("general (standard)" if s == "GENERAL" else _words(s) for s in limited)
        items.append(_item("digital", "Digital services confirmed", MANUAL,
                           f"Digital services are decided only at this rate: {names}. Any other digital service is held."))
    if cov.get("location"):
        items.append(_item("location", "Location rules confirmed", MANUAL, cov["location"]))
    if getattr(pack, "unresolved_buyer_as_consumer", False):
        items.append(_item("buyer", "Buyer treatment confirmed", MANUAL,
                           "A buyer without a verified tax number is treated as a consumer; at home both are charged the same way."))
    rounding = f"{_words(row.rounding_rule).capitalize()}, {_words(row.rounding_mode)}" if row.rounding_mode else None
    items.append(_item("rounding", "Rounding declared", OK if row.rounding_rule and rounding else FAILED, rounding))
    items.append(_market_item(db, row))

    report = row.golden_test_report if isinstance(row.golden_test_report, dict) else {}
    good = bool(report.get("commit")) and int(report.get("passed") or 0) > 0 and int(report.get("failed") or 0) == 0
    items.append(_item("golden", "Golden-test report attached", OK if good else FAILED,
                       f"{report.get('passed')} passed, {report.get('failed')} failed at {str(report.get('commit'))[:12]}"
                       if report else "Not attached yet."))
    counts = fixture_counts(db, row)
    if counts["total"]:
        items.append(_item("fixtures", "Fixtures signed", OK if counts["signed"] == counts["total"] else FAILED,
                           f"{counts['signed']} of {counts['total']} signed"
                           + (f", {counts['rejected']} rejected" if counts["rejected"] else "")))
    else:
        items.append(_item("fixtures", "Fixtures signed", MANUAL, "No fixture exists for this version."))
    problem = currency_problem(db, "rule_pack", row.id)
    items.append(_item("regression", "Regression run is current", FAILED if problem else OK,
                       f"{problem[0].upper()}{problem[1:]}." if problem else None))
    matches = integrity_of(row)["integrity"] == MATCH
    items.append(_item("integrity", "Running code matches the recorded hash", OK if matches else FAILED,
                       None if matches else "Register a new version: this one can't be published."))
    listed = entry(row.code, code_version_of(row))           # the file itself, even where the publish gate is switched off
    kept = None
    if listed is None:
        kept = "Not listed in retention.json, so it can't be published."
    elif listed.get("retired") or listed.get("code_hash") != row.code_hash:
        kept = "Marked retired in retention.json." if listed.get("retired") else "The hash in retention.json is different."
    items.append(_item("retention", "Code is kept for this version (retention.json)", FAILED if kept else OK, kept))
    items.append(_people_item(db, row))
    return {"code": row.code, "version": row.version, "code_version": code_version_of(row), "items": items,
            "running_commit": tcc_guidance.RUNNING_COMMIT, "fixtures": counts, "regression_current": problem is None, "regression_problem": problem}
