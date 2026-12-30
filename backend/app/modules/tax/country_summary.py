"""Set up a country, once it runs (item 329, 30 Dec 2026): the facts of the "Country summary" card, what to do next, who did each
of the seven steps and when, and which country may come next. Read only: it approves nothing, changes nothing and stores nothing."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.modules.tax import country_setup as cs, number_check
from app.modules.tax.enums import TenantApprovalStatus

INCLUSIVE_LIMIT = 500          # what one bulk "Set price includes tax" takes


def _iso(at) -> Optional[str]:
    if at is None:
        return None
    if isinstance(at, str) or not isinstance(at, datetime):
        return at if isinstance(at, str) else at.isoformat()
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).isoformat()


def _names(db: Session, organization_id: int, ids) -> Dict[int, str]:
    """The person's name for somebody of this organization; everybody else is only "Zoiko"."""
    from app.modules.auth.models import User

    ids = {i for i in ids if i is not None}
    if not ids:
        return {}
    return {u.id: (u.full_name or "a person in your organization") if u.organization_id == organization_id else "Zoiko"
            for u in db.query(User).filter(User.id.in_(ids))}


def _switched_on(db: Session, organization_id: int, entity) -> tuple:
    """(the day automatic tax started, who confirmed it, when) from the move or the older regime change; (None, None, None) if unknown."""
    from app.modules.tax.models import TaxRegimeChange as Change
    from app.modules.tax.tenant_migration import TenantRegimeMigration as Move

    if entity.tax_regime.name != "GOVERNED":
        return None, None, None
    m = (db.query(Move).filter(Move.organization_id == organization_id, Move.seller_entity_id == entity.id, Move.status == "APPLIED")
         .order_by(Move.id.desc()).first())
    if m is not None:
        return m.effective_date, m.confirmed_by or m.approver_id, m.applied_at or m.confirmed_at
    c = (db.query(Change).filter(Change.organization_id == organization_id, Change.seller_entity_id == entity.id, Change.to_regime == "GOVERNED",
                                 Change.status == TenantApprovalStatus.APPROVED).order_by(Change.id.desc()).first())
    return (c.approved_at.date() if c.approved_at else None, c.approved_by, c.approved_at) if c is not None else (None, None, None)


def _done_by(db: Session, organization_id: int, country: str, entity, d: dict, reg, acts: dict, mine: List[int]) -> Dict[int, tuple]:
    """{step: (user id, when)} of the record that finished it. A step with no such record is simply left out."""
    from app.modules.billing.models import BillingCustomer
    from app.modules.tax.models import CustomerTaxAddress as Address, ProductTaxClassification as PTC

    out: Dict[int, tuple] = {1: (entity.created_by, entity.created_at), 2: (entity.created_by, entity.created_at)}
    if reg is not None:
        out[3] = (reg.checked_by, reg.checked_at) if reg.checked_at else (reg.created_by, reg.created_at)
    approved = [a for a in acts.values() if a.status == TenantApprovalStatus.APPROVED and a.approved_at]
    if approved:
        last = max(approved, key=lambda a: _iso(a.approved_at))
        out[4] = (last.approved_by, last.approved_at)
    code = (db.query(PTC).filter(PTC.organization_id == organization_id, PTC.product_id.in_(mine), PTC.approved_at.isnot(None),
                                 PTC.status == TenantApprovalStatus.APPROVED).order_by(PTC.approved_at.desc()).first()) if mine else None
    if code is not None:
        out[5] = (code.approved_by, code.approved_at)
    address = (db.query(Address).join(BillingCustomer, BillingCustomer.id == Address.customer_id).filter(
        Address.organization_id == organization_id, Address.country_code == country, Address.superseded_at.is_(None),
        BillingCustomer.deleted_at.is_(None)).order_by(Address.created_at.desc(), Address.id.desc()).first())
    if address is not None:
        out[6] = (address.created_by, address.created_at)
    _since, who, at = _switched_on(db, organization_id, entity)
    if at is not None:
        out[7] = (who, at)
    return out


def _waiting_since(db: Session, organization_id: int, d: dict, reg, acts: dict) -> Dict[int, object]:
    """{step: when the request that is waiting got to the person who has it now}"""
    from app.modules.tax.models import ProductTaxClassification as PTC

    out: Dict[int, object] = {}
    if reg is not None:
        out[3] = reg.created_at
    asked = [acts[s["key"]] for s in d["steps"]["sale_types"]["items"] if s["state"] == "waiting" and s["key"] in acts]
    if asked:
        first = asked[0]
        out[4] = first.created_at if first.tenant_check_state == "pending" else (first.tenant_checked_at or first.created_at)
    held = [p["proposal_id"] for p in d["steps"]["products"]["items"] if p["state"] == "waiting" and p.get("proposal_id")]
    if held:
        out[5] = min((at for (at,) in db.query(PTC.created_at).filter(PTC.organization_id == organization_id, PTC.id.in_(held))), default=None)
    review = d["steps"]["review"]
    m = review["migration"]
    if review["opening"]["state"] in ("asked", "confirming"):
        out[7] = review["opening"].get("asked_at")
    elif m is not None:
        out[7] = {"REQUESTED": m.get("requested_at"), "APPROVED": m.get("approved_at"), "CONFIRMED": m.get("confirmed_at")}.get(m["status"])
    return out


def _timeline(db: Session, organization_id: int, d: dict, done_by: dict, since: dict) -> List[dict]:
    left: Dict[int, dict] = {}
    for item in d["left"]:
        left.setdefault(item["step"], item)
    names = _names(db, organization_id, [who for who, _at in done_by.values()])
    out = []
    for n, (key, label) in enumerate(cs._STEP_WORDS, 1):
        done, todo = n == 1 or d["steps"][key]["done"], left.get(n)
        waits = None if done or todo is None else todo["waits_for"]
        who, at = done_by.get(n, (None, None)) if done else (None, None)
        out.append({"n": n, "key": key, "label": label, "state": "done" if done else "waiting" if waits else "todo",
                    "need": None if done or todo is None else todo["label"], "button": None if done or waits or todo is None else todo["button"],
                    "waits_for": waits, "since": _iso(since.get(n)) if waits else None, "by": names.get(who), "at": _iso(at)})
    return out


def _not_inclusive(db: Session, organization_id: int, billed: Dict[int, str]) -> List[int]:
    """Active products that add tax on top, where the organization's prices include it; another company's products are not counted."""
    from app.modules.billing.models import Product
    from app.modules.tax.product_tax_info import includes_tax_default

    if not includes_tax_default(db, organization_id):
        return []
    rows = db.query(Product.id).filter(Product.organization_id == organization_id, Product.is_active.is_(True), Product.deleted_at.is_(None),
                                       Product.tax_inclusive.isnot(True)).order_by(Product.id)
    return [i for (i,) in rows if billed.get(i) != cs.OTHER][:INCLUSIVE_LIMIT]


def _has_logo(db: Session, organization_id: int) -> bool:
    from app.modules.billing.models import BillingConfiguration as Config
    from app.modules.billing.services.logo_service import FIELDS

    row = db.query(Config).filter(Config.organization_id == organization_id).first()
    return row is not None and any((getattr(row, f, None) or "").strip() for f in FIELDS.values())


def _check(reg) -> dict:
    """The number check recorded by a person: {"state": "checked" | "waiting" | "none", "place", "on", "result"}"""
    place = number_check.SHORT.get(number_check._country(reg)) if reg is not None else None
    said = number_check._by_hand(reg.verification_response) if reg is not None else None
    if said is not None:
        return {"state": "checked", "place": place, "on": said.get("checked_on"), "result": said.get("result")}
    beside = number_check.waiting_check(reg) if reg is not None else None          # item 326: recorded while the registration waits
    waiting = number_check._by_hand(((beside or {}).get("changes") or reg.pending_changes or {}).get("verification_response")) if reg is not None else None
    return {"state": "waiting" if waiting else "none", "place": place, "on": (waiting or {}).get("checked_on"), "result": None}


def _do_next(d: dict, *, reg, check: dict, inclusive: List[int], logo: bool, invoices: int) -> List[dict]:
    """Only what applies now, in order. {key, label, button, step?, waits_for?, product_ids?}; the page knows what each key opens."""
    from app.modules.tax.number_check import PLACES

    cfg, here = d["config"], d["steps"]["customers"]["here"]
    out: List[dict] = []

    def add(key, label, button, **more):
        out.append({"key": key, "label": label, "button": button, **more})

    for item in d["left"]:                                     # a step that was reopened by a new product or customer comes first
        if not (item["key"] == "customers" and here["total"] == 0):
            add(f"step-{item['key']}", item["label"], item["button"], step=item["step"], waits_for=item["waits_for"])
    if here["total"] == 0:
        add("first_customer", f"No customer in {cfg['in_name']} yet", "Add your first customer")
    if inclusive:
        n = len(inclusive)
        add("inclusive", f"Your prices include tax, but {n} {'product adds' if n == 1 else 'products add'} it on top",
            f"Fix {n} {'product' if n == 1 else 'products'}", product_ids=inclusive)
    if reg is not None:
        on = check["on"]
        if check["state"] == "none" and d["country"] in PLACES:
            add("number_check", f"Nobody has recorded a check of the {cfg['number_label']}", f"Record the {check['place']} check")
        if reg.evidence_file_id is None:
            paper = {"GB": "VAT certificate", "AU": "GST registration notice"}.get(d["country"], "registration certificate")
            add("certificate", f"The {paper} is not on file", f"Upload the {paper}")
        if on and on == reg.valid_from.isoformat():
            add("registration_date", "The registration starts on the day the number was checked. The certificate shows the real date",
                "Check the registration date")
    if not logo:
        add("logo", "Your invoices have no logo", "Upload your logo")
    if not out and invoices == 0:
        add("first_invoice", "Everything is ready", "Create your first invoice")
    return out


def build(db: Session, organization_id: int, d: dict) -> Optional[dict]:
    """`d` is what country_setup.detail() gave for one company; None when no company is chosen."""
    from app.modules.billing.models import Invoice, InvoiceStatus

    if not d.get("steps"):
        return None
    country, e = d["country"], cs._entity(db, organization_id, d["company"]["id"])
    j, t = cs._refs(db, country)
    reg = cs._registration(db, organization_id, e.id, j, t) if (j and t) else None
    acts = cs._activations(db, organization_id, e.id, j, t) if (j and t) else {}
    billed = cs.billed_by(db, organization_id, e)["products"]
    products, here = d["steps"]["products"], d["steps"]["customers"]["here"]
    # a company that has sold nothing yet has no products of its own: then every product of the organization is counted
    of = products if products["total"] else {"total": products["others"]["total"], "missing": products["others"]["missing"]}
    mine = [i for i, who in billed.items() if who == cs.THIS]
    if not products["total"]:
        from app.modules.billing.models import Product
        mine = [i for (i,) in db.query(Product.id).filter(Product.organization_id == organization_id, Product.is_active.is_(True),
                                                         Product.deleted_at.is_(None))]
    invoices = db.query(Invoice.id).filter(Invoice.organization_id == organization_id, Invoice.seller_entity_id == e.id,
                                           Invoice.deleted_at.is_(None), Invoice.status != InvoiceStatus.DRAFT,
                                           Invoice.tax_quote_id.isnot(None)).count()
    check = _check(reg)
    done_by = _done_by(db, organization_id, country, e, d, reg, acts, mine)
    timeline = _timeline(db, organization_id, d, done_by, _waiting_since(db, organization_id, d, reg, acts))
    since = _switched_on(db, organization_id, e)[0]
    return {
        "complete": all(s["state"] == "done" for s in timeline), "automatic": e.tax_regime.name == "GOVERNED", "since": _iso(since),
        "company": {"code": e.entity_code, "legal_name": e.legal_name},
        "registration": None if reg is None else {
            "id": reg.id, "number": cs._masked(reg.registration_number), "country_code": country, "valid_from": reg.valid_from.isoformat(),
            "check": check},
        "tiles": {"sale_types": sum(1 for a in acts.values() if a.status == TenantApprovalStatus.APPROVED),
                  "products": {"approved": of["total"] - of["missing"], "total": of["total"]},
                  "customers": here["total"] - here["missing"], "invoices": invoices},
        "do_next": _do_next(d, reg=reg, check=check, inclusive=_not_inclusive(db, organization_id, billed),
                            logo=_has_logo(db, organization_id), invoices=invoices),
        "timeline": timeline,
        "waiting": any(x["waits_for"] for x in d["left"]),
    }


def other_countries(db: Session, organization_id: int, countries: List[dict], started) -> List[dict]:
    """The countries a person can set up next: offered here, not started yet, the ones with customers or addresses first, each with
    one line on why. `countries` is list_countries()."""
    from app.modules.auth.country_currency import resolve_country_code
    from app.modules.billing.models import BillingCustomer as C
    from app.modules.tax.models import CustomerTaxAddress as A

    located = dict(db.query(A.customer_id, A.country_code).filter(A.organization_id == organization_id, A.superseded_at.is_(None),
                                                                  A.country_code.isnot(None)).all())
    count: Dict[str, int] = {}
    for cid, typed in db.query(C.id, C.billing_country).filter(C.organization_id == organization_id, C.deleted_at.is_(None), C.is_active.is_(True)):
        code = located.get(cid)
        if code is None and (typed or "").strip():
            try:
                code = resolve_country_code(typed.strip())
            except Exception:
                code = None
        if code:
            count[code] = count.get(code, 0) + 1
    out = []
    for c in countries:
        if c["status"] == cs.NOT_AVAILABLE or c["country"] in started:
            continue
        cfg, n = cs.COUNTRIES[c["country"]], count.get(c["country"], 0)
        ready = c["status"] == cs.READY
        reason = (f"You have {n} {'customer' if n == 1 else 'customers'} in {cfg['in_name']}." if n
                  else f"No customer there yet. {cfg['tax_label']} can be worked out automatically." if ready
                  else "No customer there yet.")
        if not ready:
            reason += " Zoiko is still preparing it; you can do your steps now."
        out.append({"country": c["country"], "name": c["name"], "status": c["status"], "customers": n, "reason": reason})
    return sorted(out, key=lambda r: (-r["customers"], r["status"] != cs.READY, r["name"]))
