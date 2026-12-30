"""One page per country: sources, rates, rule pack, tax codes, markets, pilot (item 242, 30 Dec 2026).

Display only. What is done and by whom comes from the pilot readiness list (`country_setup.country_launch`, `readiness_view`);
the next action comes from My actions, so a button never offers what the server would refuse."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

from app.modules.tax import country_setup, my_actions, pilot_service

#: step -> (title, the kinds of My actions rows that belong to it)
STEPS = (("sources", "Sources", {"source"}), ("rates", "Rates", {"staged_rate"}), ("rule_pack", "Rule pack", {"rule_pack", "fixtures"}),
         ("tax_codes", "Tax codes", {"tax_code_set"}), ("market", "Markets", {"market_availability"}), ("pilots", "Pilot readiness", {"pilot"}))


def _country(db: Session, row: dict) -> Optional[str]:
    """The country a My actions row is about, from its record. None for one that belongs to every country (tax codes)."""
    from app.modules.tax.certification_models import TaxCertificationScope, TaxPilotTenant
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion, TaxRulePackVersion
    from app.modules.tax.registry_models import TaxLegalSourceRevision, TaxRateStaging

    tail = row["key"].rsplit(":", 1)[-1]
    if not tail.isdigit():
        return None
    i, kind = int(tail), row["kind"]
    if kind == "source":
        r = db.get(TaxLegalSourceRevision, i)
        place = r.authority.jurisdiction if r is not None and r.authority is not None else None
    elif kind == "staged_rate":
        r = db.get(TaxRateStaging, i)
        place = r.component.jurisdiction if r is not None and r.component is not None else None
    elif kind == "market_availability":
        r = db.get(TaxMarketAvailabilityVersion, i)
        place = r.jurisdiction if r is not None else None
    elif kind in ("rule_pack", "fixtures"):
        r = db.get(TaxRulePackVersion, i)
        return str(((r.markets or [{}])[0]).get("jurisdiction_code") or "").split("-")[0] if r is not None else None
    elif kind == "pilot":
        r = db.get(TaxPilotTenant, i)
        scope = db.get(TaxCertificationScope, r.scope_id) if r is not None else None
        code = (scope.jurisdiction_code or "").upper() if scope is not None else ""
        return {"UK": "GB"}.get(code, code)
    else:
        return None
    return (place.country_code or place.code or "").split("-")[0] if place is not None else None


def _step(key: str, title: str, row: dict, todo: list) -> dict:
    mine = [a for a in todo if a["group"] in ("decide", "do")]
    waiting = [a for a in todo if a["group"] == "waiting"]
    first = (mine or waiting or [None])[0]
    state = "done" if row["done"] else "yours" if mine else "waiting" if waiting else "to_do"
    if row["done"]:
        action = None
    elif first is not None:
        action = {"label": first["button"], "link": first["link"], "text": first["title"], "waits_for": first["waits_for"], "more": len(todo) - 1}
    else:
        action = {"label": row["link_label"], "link": row["link"], "text": row["next"], "waits_for": None, "more": 0}
    return {"key": key, "title": title, "label": row["label"], "state": state, "owner": row["owner"], "detail": row["detail"],
            "done_by": row["evidence"], "action": action}


def progress(db: Session, user, country: Optional[str] = None) -> dict:
    from app.core.capabilities import has_capability

    pilots_too = has_capability(user, "tax_certification.read")      # pilot companies are named on a page of other roles
    wanted = {"UK": "GB"}.get((country or "").upper(), (country or "").upper()) or None
    todo = [a for a in my_actions.staff(db, user)["items"] if a["group"] != "policy"]
    placed = [(a, _country(db, a)) for a in todo if any(a["kind"] in kinds for _, _, kinds in STEPS)]
    out = []
    for code, plan in country_setup.LAUNCH.items():
        if wanted not in (None, code):
            continue
        launch = pilot_service.readiness(db, plan["pilot_country"])["launch"]
        rows = {r["key"]: r for r in launch["rows"]}
        steps = [_step(key, title, rows[key], [a for a, c in placed if a["kind"] in kinds and c in (code, None)]) for key, title, kinds in STEPS]
        if not pilots_too:
            steps[-1].update(done_by=[], action=None)
        now = next((s for s in steps if s["state"] != "done"), None)
        out.append({"country": code, "name": launch["name"], "steps": steps, "done": sum(1 for s in steps if s["state"] == "done"),
                    "total": len(steps), "next": now["key"] if now else None,
                    "other_checks": [{"key": r["key"], "label": r["label"], "done": r["done"], "detail": r["detail"], "link": r["link"], "link_label": r["link_label"]}
                                     for r in (launch["rows"] if pilots_too else []) if r["key"] not in {k for k, _, _ in STEPS}]})
    return {"items": out, "notice": "For information. This page approves nothing and switches nothing on."}
