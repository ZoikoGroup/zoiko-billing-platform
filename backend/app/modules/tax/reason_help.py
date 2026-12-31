"""Suggested reasons (item 328, 30 Dec 2026): a sentence built from what the app already knows about the item, and the person's own last
reasons for the same action. It only offers text: the person puts it in the box, edits it and presses the button. Rejections get
nothing, so this module has no words for them. Whether the text was used is recorded by app/core/smart_reason.py.

What a suggestion never holds: a full tax number (the last 4 characters only), a customer's name or address, an e-mail address,
what somebody typed, or anything of another organization. `_safe` is the second check behind the builders."""
from __future__ import annotations

import re
from typing import Optional

from sqlalchemy.orm import Session

from app.core import smart_reason
from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax import reason_help_more, reason_help_rest as rest

RECENT, LOOK_BACK = 3, 300
#: What a flag of approval_advice is called in a suggestion: never its text, which can hold a name, an address or typed words.
_FLAGS = {"warning": "the warning on the card", "over_invoice": "more than what is left on the invoice", "many_credits": "several credits for this customer lately",
          "reason": "a short reason on the request", "closed_period": "its date is in a closed period", "tax_change": "it changes the tax itself",
          "large": "far above the usual amount"}
_LONG_ID = re.compile(r"\b(?:[A-Z]{2} ?)?\d(?: ?\d){7,}\b|\b\d{2}[A-Z]{5}\d{4}[A-Z][A-Z0-9]{3}\b|\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
_EMAIL = re.compile(r"\S+@\S+\.\S+")


def _safe(text: str) -> str:
    text = _EMAIL.sub("", text)
    return re.sub(r"\s+", " ", _LONG_ID.sub(lambda m: "••••" + re.sub(r"\W", "", m[0])[-4:], text)).strip()


def _day(v) -> str:
    return f"{v.day} {v:%b %Y}"


def _iso_day(text: Optional[str]) -> str:
    from datetime import date

    return _day(date.fromisoformat(str(text)[:10]))


def _n(n: int, one: str, many: Optional[str] = None) -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


def _low(text: str) -> str:
    """The first letter small, for the middle of a sentence. "GB VAT" stays."""
    return text[:1].lower() + text[1:] if text[1:2].islower() or text[1:2] == " " else text


# ── the facts ────────────────────────────────────────────────────────────────────────────────────────────────────

def _registration(row) -> str:
    from app.modules.tax import number_check

    said = number_check._by_hand(row.verification_response)
    checked = (f", checked at {number_check.SHORT.get(number_check._country(row), 'the tax office')} on {_iso_day(said['checked_on'])}"
               if said and said.get("result") == "valid" and said.get("checked_on") else "")
    return f"registration ••••{row.registration_number_last4 or ''} {'approved' if row.status.name == 'ACTIVE' else row.status.name.lower()}{checked}"


def move_facts(db: Session, organization_id: int, entity_id: int, dry: Optional[dict]) -> str:
    """"Test Ltd (UK1) moves to governed United Kingdom tax: registration ••••6789 approved, ...". Counts and masked numbers only."""
    from app.modules.billing.models import Product
    from app.modules.tax.enums import RegistrationStatus, TenantApprovalStatus
    from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration, ProductTaxClassification, SellerLegalEntity
    from app.modules.tax.registry_models import TaxJurisdiction

    e = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id).first()
    if e is None:
        raise NotFoundException("Company", entity_id)
    country = db.query(TaxJurisdiction.name).filter(TaxJurisdiction.code == e.country_code).scalar() or e.country_code or ""
    mine = lambda M: (M.organization_id == organization_id, M.seller_entity_id == e.id)  # noqa: E731
    regs = db.query(EntityTaxRegistration).filter(*mine(EntityTaxRegistration), EntityTaxRegistration.status == RegistrationStatus.ACTIVE).order_by(EntityTaxRegistration.id).all()
    sales = db.query(EntityTaxActivation.transaction_class).filter(*mine(EntityTaxActivation), EntityTaxActivation.status == TenantApprovalStatus.APPROVED).distinct().count()
    products = db.query(ProductTaxClassification.product_id).join(Product, Product.id == ProductTaxClassification.product_id).filter(
        ProductTaxClassification.organization_id == organization_id, Product.organization_id == organization_id, Product.is_active == True,  # noqa: E712
        ProductTaxClassification.status == TenantApprovalStatus.APPROVED).distinct().count()
    facts = ([_registration(regs[0]) + (f" and {len(regs) - 1} more" if len(regs) > 1 else "")] if regs else ["no approved registration yet"]) + [
        f"{_n(sales, 'sale type')} approved", f"{_n(products, 'product')} with approved tax codes"]
    if dry:
        facts.append(f"dry run: {dry['checked']} checked, {dry['differ']} differ" if dry["checked"] else "dry run: no invoices yet to compare")
    return f"{e.legal_name} ({e.entity_code}) moves to governed {country} tax: {', '.join(facts)}"


def _item_facts(db: Session, organization_id: int, item: dict) -> str:
    """The card's own facts, without the customer and without anything a person typed."""
    from app.modules.tax.models import EntityTaxRegistration
    from app.modules.tax.tenant_migration import TenantRegimeMigration

    kind = item["type"]
    if kind == "regime_migration":
        m = db.get(TenantRegimeMigration, item["id"])
        return f"{move_facts(db, organization_id, m.seller_entity_id, (m.readiness or {}).get('dry_run'))}, from {_day(m.effective_date)}"
    out = [_low(item["title"])]
    if kind in ("registration", "number_check"):
        r = db.get(EntityTaxRegistration, item["id"])
        out.append(f"{r.country_code or ''} number ••••{r.registration_number_last4 or ''}".strip())
        out.append("certificate attached" if r.evidence_file_id else "no certificate attached")
    elif kind == "activation":
        out.append(item["summary"])
    elif kind == "product_tax_codes":
        out.append(_n(sum(1 for d in item["diff"] if d["field"] != "Reason given"), "tax code"))
    number = (item.get("document") or {}).get("invoice_number")
    if number:
        out.append(f"invoice {number}")
    if item.get("amount") is not None and item.get("currency"):
        from app.modules.tax.approval_advice import _money

        out.append(_money(item["amount"], item["currency"]))
    return ", ".join(out)


def _chosen_lines(item: dict, lines: set) -> dict:
    """The same request with only the ticked products (item 389), so the reason never says more than what is decided."""
    chosen = [x for x in item["lines"] if x["id"] in lines]
    if not chosen or len(chosen) == len(item["lines"]):
        return item
    return {**item, "title": f"Tax codes for {len(chosen)} of {_n(len(item['lines']), 'product')}",
            "diff": [{"field": x["product"], "old": x["old"], "new": x["new"]} for x in chosen]}


def _number_check(db: Session, item: dict) -> Optional[str]:
    """Item 341: the request IS a check of a tax number, so the reason says what the check showed and whether it fits the company."""
    from app.modules.tax import number_check
    from app.modules.tax.models import EntityTaxRegistration, SellerLegalEntity

    if item["type"] not in ("registration", "number_check"):
        return None
    r = db.get(EntityTaxRegistration, item["id"])
    if item["type"] == "registration" and not number_check._by_hand(number_check.own_changes(r).get("verification_response")):
        return None                                            # a new number, or another change: its own facts
    return number_check.in_words(r, db.get(SellerLegalEntity, r.seller_entity_id))


def _verdict(item: dict) -> str:
    from app.modules.tax.approval_advice import _WIDER, _WIDER_DEFAULT

    said = []
    for f in item["advice"]["flags"]:
        if f["key"] == "needs_code":
            continue
        if f["key"] == "number_check":
            said.append(f"the {f['text'].split(':')[1].split('.')[0].strip()} on the number check differs" if f["text"].startswith("Differs") else "no number check recorded yet")
        elif f["key"] == "wider":
            said.append(_low(_WIDER.get(item["type"], _WIDER_DEFAULT).rstrip(".")))
        else:
            said.append(_FLAGS.get(f["key"], "see the card"))
    return f"Flags reviewed: {'; '.join(dict.fromkeys(said))}." if said else "Looks routine."


# ── one builder per action. The action's name is also what "my last reasons" are kept under ─────────────────────────

def _waiting(db: Session, organization_id: int, type_: str, ids: list) -> list:
    from app.modules.tax import approval_advice, finance_approvals_inbox as inbox

    found = [i for i in inbox.collect(db, organization_id) if i["type"] == type_ and i["id"] in ids]
    if not ids or len(found) != len(set(ids)):                 # another organization's id reads the same as one that never existed
        raise NotFoundException("Approval item", next(iter(ids), 0))
    return approval_advice.advise(db, organization_id, found)


#: Requests that start from what happened, which only the person knows: their own last reasons and the item 250 chips, no suggestion.
ONLY_RECENT = ("request:credit_note", "request:debit_note", "request:refund", "request:write_off")


def for_tenant(db: Session, organization_id: int, user, action: str, type_: str, ids: list, *, dry_run: bool = False,
               mode: Optional[str] = None, flag: Optional[str] = None, lines: Optional[list] = None) -> dict:
    key, text = f"{action}:{type_}", None
    if action == "approve":
        items = _waiting(db, organization_id, type_, ids)
        if lines and type_ == "product_tax_codes" and len(items) == 1:
            items = [_chosen_lines(items[0], set(lines))]
        if len(items) == 1:
            text = _number_check(db, items[0]) or f"Checked: {_item_facts(db, organization_id, items[0])}. {_verdict(items[0])}"
        else:
            flagged = sum(1 for i in items if not i["advice"]["routine"])
            text = (f"Checked: {len(items)} requests, each on its own card: {', '.join(_low(i['title']) for i in items[:5])}"
                    f"{f' and {len(items) - 5} more' if len(items) > 5 else ''}. {f'{flagged} with a flag.' if flagged else 'All look routine.'}")
    elif key == "request:regime_migration":
        from app.modules.tax import tenant_migration

        tenant_migration.require_enabled(organization_id)
        if len(ids) != 1:
            raise BadRequestException("Choose one company.")
        tenant_migration._entity(db, organization_id, ids[0])                                    # 404 before anything is worked out
        dry = tenant_migration.dry_run_summary(db, organization_id, ids[0], user) if dry_run else None
        text = move_facts(db, organization_id, ids[0], dry) + "."
    elif key == "request:open_setup":
        from app.modules.tax import country_setup
        from app.modules.tax.tenant_migration import _entity

        e = _entity(db, organization_id, ids[0]) if ids else None
        cfg = country_setup.COUNTRIES.get(e.country_code) if e is not None else None
        text = (f"{e.legal_name} ({e.entity_code}) is ready to start automatic {cfg['tax_label'] if cfg else 'tax'}"
                f"{f' in ' + (cfg.get('in_name') or cfg['name']) if cfg else ''}." if e is not None else None)
    elif key in reason_help_more.TENANT:
        text = reason_help_more.tenant(db, organization_id, key, ids)
    elif key in rest.TENANT:
        text = rest.tenant(key, rest.ask(db, user, ids, mode, flag, organization_id=organization_id))
    elif key not in ONLY_RECENT:
        raise NotFoundException("Reason help", key)
    return _answer(key, text, _recent_tenant(db, organization_id, user.id, key))


def _platform_version(db: Session, kind: str, row_id: int) -> str:
    from app.modules.tax import approvals_inbox as inbox
    from app.modules.tax.policy_models import TaxCodeSetVersion, TaxMarketAvailabilityVersion, TaxRulePackVersion
    from app.modules.tax.registry_models import TaxRateStaging

    Model = {"staged_rate": TaxRateStaging, "tax_code_set": TaxCodeSetVersion, "rule_pack": TaxRulePackVersion,
             "market_availability": TaxMarketAvailabilityVersion}.get(kind)
    row = db.get(Model, row_id) if Model is not None else None
    if row is None:
        raise NotFoundException("Tax change", row_id)
    return inbox.rate_sentence(row) if kind == "staged_rate" else inbox._contents(db, kind, row)["sentence"]


STAFF_VERBS = {"submit": "Ready for approval", "approve": "Checked", "publish": "Approved and ready to publish"}


def for_staff(db: Session, user, action: str, type_: str, ids: list, *, mode: Optional[str] = None, flag: Optional[str] = None,
              roles: Optional[list] = None) -> dict:
    """The caller's right to read each kind is checked by the route."""
    key, org = f"{action}:{type_}", None
    if type_ in ("staged_rate", "tax_code_set", "rule_pack", "market_availability") and action in STAFF_VERBS:
        if not ids:
            raise NotFoundException("Tax change", 0)
        said = [_platform_version(db, type_, i) for i in ids[:25]]
        text = f"{STAFF_VERBS[action]}: {said[0]}." if len(said) == 1 else f"{STAFF_VERBS[action]}: {len(said)} changes, each on its own: {'; '.join(said[:5])}{f'; and {len(said) - 5} more' if len(said) > 5 else ''}."
    elif action == "approve" and type_ in ("activation", "regime_change", "legal_basis", "einvoice_obligation"):
        from app.modules.tax import tenant_approvals

        rows = [tenant_approvals.load_proposal(db, type_, i) for i in ids]
        if not rows or len({r.organization_id for r in rows}) != 1:
            raise BadRequestException("Choose requests of one organization.")
        org, text = rows[0].organization_id, f"Checked: {'; '.join(_proposal(db, type_, r) for r in rows)}."
    elif key == "approve:regime_migration":
        from app.modules.tax.tenant_migration import TenantRegimeMigration

        m = db.get(TenantRegimeMigration, ids[0]) if len(ids) == 1 else None
        if m is None:
            raise NotFoundException("Migration", next(iter(ids), 0))
        org = m.organization_id
        text = f"Checked: {move_facts(db, org, m.seller_entity_id, (m.readiness or {}).get('dry_run'))}, from {_day(m.effective_date)}."
    elif type_ == "rollout":
        org, text = _rollout(db, action, ids, mode, flag)
    elif key in reason_help_more.STAFF:
        org, text = reason_help_more.staff(db, key, ids, mode, flag, roles or [])
    elif key in rest.STAFF:
        org, text = rest.staff(key, rest.ask(db, user, ids, mode, flag, roles))
    else:
        raise NotFoundException("Reason help", key)
    return _answer(key, text, _recent_staff(db, user.id, key, org))


def _proposal(db: Session, kind: str, row) -> str:
    from app.modules.tax import tenant_approvals as ta
    from app.modules.tax.enums import TRANSACTION_CLASS_LABELS

    v = ta._view(db, kind, row)
    e, market = v.get("seller_entity") or {}, v.get("market") or {}
    what = {"activation": "sale type", "regime_change": "change of tax regime", "legal_basis": "legal basis", "einvoice_obligation": "e-invoice obligation"}[kind]
    if kind == "activation" and row.transaction_class in TRANSACTION_CLASS_LABELS:
        what = f"sale type {_low(TRANSACTION_CLASS_LABELS[row.transaction_class])}"
    start = getattr(row, "effective_from", None) or getattr(row, "valid_from", None)
    return " ".join(str(p) for p in (v.get("organization_name"), f"({e['entity_code']})" if e.get("entity_code") else None, market.get("jurisdiction_code"),
                                     market.get("tax_type"), what, f"from {_day(start)}" if start else None) if p)


def _rollout(db: Session, action: str, ids: list, mode: Optional[str], flag: Optional[str]) -> tuple:
    """Setting a flag (`ids` = the organizations, none = everyone) or confirming a change (`ids` = the change)."""
    from datetime import date, timedelta

    from sqlalchemy import func

    from app.core import rollout
    from app.core.role_alignment import RoleAlignmentEvent
    from app.modules.organizations.models import Organization

    if action == "approve":
        ch = db.get(rollout.RolloutChange, ids[0]) if len(ids) == 1 else None
        if ch is None:
            raise NotFoundException("Rollout change", next(iter(ids), 0))
        flag, was, mode, orgs = ch.flag_key, ch.from_mode, ch.to_mode, [ch.organization_id] if ch.organization_id else []
        verb = "Checked"
    elif action == "request" and flag and mode:
        orgs, verb = ids, "Change"
        was = rollout.effective(db, flag, orgs[0] if len(orgs) == 1 else None)[0]
    else:
        raise BadRequestException("Choose a flag and a mode.")
    d = rollout.definition(flag)
    name = db.query(Organization.organization_name).filter(Organization.id == orgs[0]).scalar() if len(orgs) == 1 else None
    if len(orgs) == 1 and name is None:
        raise NotFoundException("Organization", orgs[0])
    who = name or (f"{len(orgs)} organizations" if orgs else "everyone")          # several: each keeps this reason, so no names
    since = date.today() - timedelta(days=30)
    q = db.query(func.sum(RoleAlignmentEvent.would_refuse_count)).filter(RoleAlignmentEvent.action == flag, RoleAlignmentEvent.day >= since)
    n = int((q.filter(RoleAlignmentEvent.organization_id.in_(orgs)) if orgs else q).scalar() or 0)
    # An on/off switch counts nothing, so it says nothing about counts.
    seen = "" if d["kind"] == "bool" or "audit" not in d["modes"] else f" In the last 30 days it would have stopped {_n(n, 'action')}."
    asked = f" Asked on {_day(ch.requested_at)}." if action == "approve" and ch.requested_at else ""
    change = f"from {was} to {mode}" if len(orgs) < 2 else f"to {mode}"
    return (orgs[0] if len(orgs) == 1 else None), f"{verb}: {d['label']}, {change} for {who}.{asked}{seen}"


# ── the person's own last reasons ───────────────────────────────────────────────────────────────────────────────────

def _pick(rows) -> list:
    """(how it was written, the row's reason) newest first → the last ones the person wrote. Never a suggestion used before:
    that one holds the facts of another item."""
    out = []
    for said, reason in rows:
        text = (said.get("reason") or reason or "").strip()
        if said.get("use") in (smart_reason.UNCHANGED, smart_reason.EDITED) or not text or _LONG_ID.search(text) or _EMAIL.search(text) or text in out:
            continue
        out.append(text)
        if len(out) == RECENT:
            break
    return out


def _recent_tenant(db: Session, organization_id: int, user_id: int, key: str) -> list:
    from app.modules.billing.models import BillingAuditLog as A

    rows = db.query(A.new_values).filter(A.organization_id == organization_id, A.actor_id == user_id).order_by(A.id.desc()).limit(LOOK_BACK)
    return _pick((v[smart_reason.KEY], v.get("reason")) for (v,) in rows if isinstance(v, dict) and (v.get(smart_reason.KEY) or {}).get("action") == key)


def _recent_staff(db: Session, user_id: int, key: str, organization_id: Optional[int]) -> list:
    """About one organization: only what was written about that same one. A reason about another never shows here."""
    from app.modules.super_admin.models import PlatformAuditLog as A

    rows = db.query(A.metadata_, A.reason).filter(A.actor_id == user_id, A.organization_id == organization_id if organization_id else A.organization_id.is_(None))
    return _pick((m[smart_reason.KEY], r) for m, r in rows.order_by(A.id.desc()).limit(LOOK_BACK)
                 if isinstance(m, dict) and (m.get(smart_reason.KEY) or {}).get("action") == key)


def _answer(key: str, text: Optional[str], recent: list) -> dict:
    text = _safe(text)[:1900] if text else None
    return {"suggestion": text, "token": smart_reason.token(key, text), "recent": recent}
