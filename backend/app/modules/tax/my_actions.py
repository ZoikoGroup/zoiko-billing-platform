"""My actions (items 221, 222, 224 and 235, 29 Dec 2026): one list of what the signed-in person can decide or must do next.

Read-only. It decides nothing and stores nothing: every row comes from the list that already owned it (the two approval
inboxes, the tenant approvals, the rollout changes, the country setup), with the same "may this person decide it" answer that
list gives. A row links to the place where it is decided, and the server there checks everything again.

A row: {key, kind, group, title, who, when, preview, link, button, waits_for, note}
  group  decide   this person can approve or reject it now
         do       this person has the next step
         waiting  somebody else has it: `waits_for` says who, `note` why it isn't this person
         policy   approved by policy, shown so a person at Zoiko can look at it and take it back (never counted)"""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlencode

from sqlalchemy.orm import Session

from app.core.capabilities import has_capability

DECIDE, DO, WAITING, POLICY = "decide", "do", "waiting", "policy"
TCC = "/super-admin/tax"
#: The setup of at most this many companies is read for the list (the rest are on the Set up a country page).
SETUP_LIMIT = 10


def _row(key, kind, group, title, link, button, *, who=None, when=None, preview=None, waits_for=None, note=None) -> dict:
    return {"key": key, "kind": kind, "group": group, "title": title, "who": who, "when": when, "preview": preview,
            "link": link, "button": button, "waits_for": waits_for, "note": note}


def _done(rows: list) -> dict:
    order = {DECIDE: 0, DO: 1, WAITING: 2, POLICY: 3}
    rows = sorted(rows, key=lambda r: (order[r["group"]], r["when"] or "9999", r["kind"] if r["kind"] == "setup" else r["key"]))   # stable: setup steps keep their order
    counts = {g: sum(1 for r in rows if r["group"] == g) for g in order}
    return {"items": rows, "counts": {**counts, "mine": counts[DECIDE] + counts[DO]}}


def sent_to(rows: dict, key: str) -> dict:
    """Item 222: after a request, "Sent to info@example.com and 1 other", from the same row My actions shows."""
    row = next((r for r in rows["items"] if r["key"] in (key, f"zoiko:{key}")), None)
    if row is None:
        return {"key": key, "text": None, "waits_for": None, "link": None}
    if row["group"] == DECIDE:
        text = "You can decide this yourself, under My actions"
    elif (row["waits_for"] or "").startswith("nobody"):
        text = f"Nobody can decide this yet. {row['note'] or ''}".strip()
    else:
        waits = row["waits_for"] or ""                       # emails on staff screens only; an organization sees names and roles
        people = waits.split(", ") if "@" in waits else [waits]
        n = len(people) - 1
        text = f"Sent to {people[0]}" + (f" and {n} other{'' if n == 1 else 's'}" if n else "")
    return {"key": key, "text": text, "waits_for": row["waits_for"], "link": row["link"]}


# ── the organization's people ────────────────────────────────────────────

def tenant(db: Session, organization_id: int, viewer) -> dict:
    from app.modules.tax import finance_approvals_inbox as fa

    rows = []
    for i in fa.view_for(fa.collect(db, organization_id), viewer, db, organization_id):
        waits = i["waits_for"]
        rows.append(_row(i["key"], i["type"], DECIDE if i["can_decide"] else WAITING, i["title"],
                         "/billing/approvals?" + urlencode({"open": i["key"]}, safe=":"), "Review" if i["can_decide"] else "Open",
                         who=i.get("created_by"), when=i["created_at"], preview=i["summary"],
                         waits_for=None if i["can_decide"] else waits["text"],
                         note=None if i["can_decide"] else waits["advice"] or i["cannot_decide_reason"]))
    for i in fa.waiting_for_zoiko(db, organization_id)["items"]:
        rows.append(_row(f"zoiko:{i['key']}", i["type"], WAITING, i["title"], i["link"], "Open", who=i["created_by"],
                         when=i["created_at"], preview=i["summary"], waits_for="Zoiko's Tenant Tax Approver", note=i["note"]))
    if getattr(viewer.role, "value", viewer.role) == "org_admin":
        rows += _setup(db, organization_id, viewer) + _first_invoice(db, organization_id)
        rows += _ready(db, organization_id, rows) + _alerts(db, organization_id, viewer)
    return _done(rows)


def _ready(db: Session, organization_id: int, listed: list) -> list:
    """Item 347: what still blocks a company's first invoice, one row per company. Not for a test company, not when the company's
    own setup steps are in the list already, and not when all that is left is with somebody else."""
    from app.modules.tax import ready_to_invoice

    there = {r["key"].split(":")[1] for r in listed if r["kind"] == "setup"}
    out = []
    for c in ready_to_invoice.build(db, organization_id)["items"]:
        left = [r for r in c["rows"] if r["required"] and not r["done"]]
        mine = [r for r in left if not r["waiting"]]
        if c["test"] or str(c["entity_id"]) in there or not mine:
            continue
        title = f"{c['name']}: {len(left)} {'thing' if len(left) == 1 else 'things'} left before the first invoice" if not c["invoiced"] \
            else f"{c['name']}: {len(left)} setup {'detail' if len(left) == 1 else 'details'} to complete"
        out.append(_row(f"ready:{c['entity_id']}", "ready", DO, title, mine[0]["link"], mine[0]["button"], preview=f"{mine[0]['label']}. {mine[0]['detail']}"))
    return out


#: Notifications that need somebody, with the words for several of the same kind and the list that shows them.
URGENT = {"payment_failed": ("payments failed", "/billing/payments?status=failed"),
          "invoice_overdue": ("invoices are overdue", "/billing/invoices?status=overdue"),
          "email_failed": ("emails could not be delivered", "/organization-admin/notifications")}
URGENT_DAYS = 30


def _alerts(db: Session, organization_id: int, viewer) -> list:
    """Item 347: this person's own unread urgent notifications, one row per kind. `read`: what opening the row marks as read."""
    from datetime import timedelta

    from app.core.time_utils import utc_now_naive
    from app.modules.notifications.models import InAppNotification as N

    found = {}
    for n in db.query(N).filter(N.organization_id == organization_id, N.user_id == viewer.id, N.read_at.is_(None), N.kind.in_(list(URGENT)),
                                N.created_at >= utc_now_naive() - timedelta(days=URGENT_DAYS)).order_by(N.id.desc()).limit(200):
        found.setdefault(n.kind, []).append(n)
    out = []
    for kind in URGENT:
        ns = found.get(kind)
        if not ns:
            continue
        words, listing = URGENT[kind]
        one = ns[0] if len(ns) == 1 else None
        out.append({**_row(f"alert:{kind}", "alert", DO, one.title if one else f"{len(ns)} {words}", (one and one.link) or listing, "Open",
                           when=ns[0].created_at.isoformat() if ns[0].created_at else None, preview=one.body if one else f"Latest: {ns[0].title}"),
                    "read": [n.id for n in ns]})
    return out


def _first_invoice(db: Session, organization_id: int) -> list:
    """Item 251: after a company's move is confirmed, the next step up to its first credit or adjustment note. One at a time."""
    from app.modules.tax import invoice_help

    out = []
    for c in invoice_help.first_invoice(db, organization_id):
        n, step = next(((i, s) for i, s in enumerate(c["steps"], 1) if not s["done"]), (0, None))
        if step is not None:
            out.append(_row(f"first-invoice:{c['entity_id']}:{step['key']}", "setup", DO, step["label"], step["link"] or "/billing/invoices", step["button"],
                            preview=f"{c['company']}: first invoice, step {n} of {len(c['steps'])}"))
    return out


def _setup(db: Session, organization_id: int, viewer) -> list:
    """The next steps of each country setup that was started: a company with a tax number or a sale type of its own country,
    still on manual tax. A company nobody started to set up is not nagged about."""
    from app.modules.tax import country_setup
    from app.modules.tax.enums import EntityTaxRegime
    from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration, SellerLegalEntity as E

    started = {i for M in (EntityTaxActivation, EntityTaxRegistration)
               for (i,) in db.query(M.seller_entity_id).filter(M.organization_id == organization_id).distinct()}
    out = []
    for e in db.query(E).filter(E.organization_id == organization_id, E.id.in_(started or {0}),
                                E.country_code.in_(list(country_setup.COUNTRIES)),
                                E.tax_regime == EntityTaxRegime.LEGACY_MANUAL).order_by(E.id).limit(SETUP_LIMIT):
        d = country_setup.detail(db, organization_id, e.country_code, e.id, viewer)
        if not d.get("left"):
            continue
        name = e.display_name or e.legal_name
        for s in d["left"]:
            if s["waits_for"] and s["key"] != "open":            # its own request is already in the list
                continue
            link = "/billing/tax/governance/country-setup?" + urlencode({"country": e.country_code, "entity": e.id, "step": s["step"]})
            out.append(_row(f"setup:{e.id}:{s['key']}", "setup", WAITING if s["waits_for"] else DO, s["label"], link,
                            s["button"], preview=f"{name}, {d['config']['name']}: step {s['step']} of 7", waits_for=s["waits_for"],
                            note=s["advice"]))
    return out


# ── Zoiko's staff ────────────────────────────────────────────────────────

_SECTION = {"staged_rate": "rates", "tax_code_set": "tax-codes", "rule_pack": "rule-packs", "market_availability": "availability",
            "activation_cancel": "inbox", "rollback": "inbox"}
NO_PUBLISHER = "nobody yet: every Tax Publisher prepared or submitted it"


def _registry_link(kind: str, id_: int) -> str:
    section = _SECTION.get(kind, "inbox")
    return f"{TCC}/{section}" + (f"?open={id_}" if section != "inbox" else f"?item={kind}-{id_}")


def _publishers(db: Session) -> list:
    from app.modules.auth.models import PlatformRole, User, UserRole

    return db.query(User).filter(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True),
                                 User.holds_platform_role(PlatformRole.TAX_PUBLISHER)).order_by(User.email).all()


def _labels(db: Session, ids) -> dict:
    from app.core.people import person_label
    from app.modules.auth.models import User

    ids = {i for i in ids if i}
    return {u.id: person_label(u) for u in db.query(User).filter(User.id.in_(ids))} if ids else {}


def _registry(db: Session, user) -> list:
    """Sources, rates, tax codes, rule packs, fixtures and markets."""
    from app.core.people import person_label
    from app.modules.tax import approvals_inbox as ai

    publishers = _publishers(db)
    items = ai.approvals_inbox(db, user)
    others = [u for u in publishers if u.id != user.id]
    may = {}
    if any(not i["can_approve"] for i in items):
        for u in others:
            for i in ai.approvals_inbox(db, u):
                if i["can_approve"] or i.get("can_sign"):
                    may.setdefault(ai.item_key(i), []).append(person_label(u))
    names = _labels(db, [i["submitted_by"] for i in items])
    rows, listed = [], set()
    for i in items:
        key, unsigned = ai.item_key(i), i["kind"] == "rule_pack" and i.get("can_sign") and not i["can_approve"]
        who = names.get(i["submitted_by"])
        title = f"#{i['id']} · {i['title']}"
        preview = i.get("sentence") or i.get("summary") or i.get("reason")
        if i["can_approve"]:
            rows.append(_row(key, i["kind"], DECIDE, title, _registry_link(i["kind"], i["id"]), "Review", who=who,
                             when=i["submitted_at"], preview=preview))
        elif unsigned:
            listed.add(i["id"])
            rows.append(_row(f"fixtures:{i['id']}", "fixtures", DO, f"{title}: sign its fixtures",
                             f"{TCC}/rule-packs?open={i['id']}&section=fixtures", "Open the fixtures", who=who, when=i["submitted_at"],
                             preview=i["reason_if_not"]))
        else:
            rows.append(_row(key, i["kind"], WAITING, title, _registry_link(i["kind"], i["id"]), "Open", who=who, when=i["submitted_at"],
                             preview=preview, waits_for=", ".join(may.get(key, [])) or NO_PUBLISHER, note=i["reason_if_not"]))
    return rows + _manifests(db, user) + _next_steps(db, user, publishers, listed)


def _manifests(db: Session, user) -> list:
    """Manifest comparisons waiting for the second person (item 238)."""
    from app.modules.tax import source_manifest

    rows, may = [], has_capability(user, "tax_registry.write") or has_capability(user, "tax_registry.approve")
    for m in source_manifest.list_all(db, user):
        if m["state"] != "waiting":
            continue
        mine, c = may and m["can_decide"], m["counts"]
        rows.append(_row(f"manifest:{m['id']}", "manifest", DECIDE if mine else WAITING, f"{m['filename']}: confirm the SHA-256 comparison",
                         f"{TCC}/sources?manifest={m['id']}", "Review" if mine else "Open", who=m["uploaded_by"], when=m["uploaded_at"],
                         preview=f"{c['match']} match, {c['mismatch']} differ, {c['missing'] + c['invalid']} not compared",
                         waits_for=None if mine else "a second Tax Reviewer or Tax Publisher", note=m["reason_if_not"]))
    return rows


def _next_steps(db: Session, user, publishers: list, listed: set) -> list:
    """Approved but not published; checked but not submitted (by the person who drafted it); a draft pack's fixtures; a
    source without evidence."""
    from app.core.people import person_label
    from app.modules.tax import approvals_inbox as ai
    from app.modules.tax.enums import EvidenceStatus, PlatformVersionStatus as P, StagedRateStatus as S
    from app.modules.tax.policy_models import TaxCodeSetVersion, TaxMarketAvailabilityVersion, TaxRulePackVersion
    from app.modules.tax.registry_models import TaxChangeApproval, TaxLegalSourceRevision, TaxRateStaging
    from app.modules.tax.source_lifecycle import revision_in_use, retired_ids

    can_publish, can_write = has_capability(user, "tax_registry.approve"), has_capability(user, "tax_registry.write")
    rows = []

    def add(kind, row, title, makers, approved, when):
        if approved:
            free = [u for u in publishers if u.id not in makers]
            mine = can_publish and user.id not in makers
            rows.append(_row(f"publish:{kind}:{row.id}", kind, DO if mine else WAITING, f"#{row.id} · {title}: approved, ready to publish",
                             _registry_link(kind, row.id), "Publish" if mine else "Open", when=when,
                             waits_for=None if mine else ", ".join(person_label(u) for u in free) or NO_PUBLISHER,
                             note=None if mine else "You prepared or submitted this." if user.id in makers else "Only a Tax Publisher can publish."))
        elif can_write and user.id in makers:
            rows.append(_row(f"submit:{kind}:{row.id}", kind, DO, f"#{row.id} · {title}: checked, not sent for approval yet",
                             _registry_link(kind, row.id), "Submit for approval", when=when))

    for kind, model, title in (
            ("tax_code_set", TaxCodeSetVersion, lambda r: f"Tax codes {r.code} v{r.version}"),
            ("rule_pack", TaxRulePackVersion, lambda r: f"Rule pack {r.code} v{r.version}"),
            ("market_availability", TaxMarketAvailabilityVersion, ai._availability_title)):
        for r in db.query(model).filter(model.status.in_((P.APPROVED, P.VALIDATED))).order_by(model.id):
            add(kind, r, title(r), {r.maker_user_id, r.created_by_user_id} - {None}, r.status == P.APPROVED, ai._iso(r.submitted_at or r.created_at))
    for r in db.query(TaxRateStaging).filter(TaxRateStaging.status.in_((S.APPROVED, S.VALIDATED))).order_by(TaxRateStaging.id):
        change = db.get(TaxChangeApproval, r.change_approval_id) if r.change_approval_id else None
        makers = {change.maker_user_id if change else None, r.created_by_user_id, r.adopted_by_user_id} - {None}
        code = r.component.code if r.component else "component"
        add("staged_rate", r, f"{code} {r.tax_code}", makers, r.status == S.APPROVED, ai._iso(change.submitted_at if change else r.created_at))
    if can_publish:
        from app.modules.tax.rule_pack_signoff import fixture_counts

        for r in db.query(TaxRulePackVersion).filter(TaxRulePackVersion.status.in_((P.PENDING_REVIEW, P.VALIDATED, P.VALIDATION_FAILED))):
            if r.id in listed or user.id in {r.maker_user_id, r.created_by_user_id}:
                continue
            n = fixture_counts(db, r)["pending"]
            if n:
                rows.append(_row(f"fixtures:{r.id}", "fixtures", DO, f"#{r.id} · Rule pack {r.code} v{r.version}: sign its fixtures",
                                 f"{TCC}/rule-packs?open={r.id}&section=fixtures", "Open the fixtures", when=ai._iso(r.created_at),
                                 preview=f"{n} fixture{'' if n == 1 else 's'} to sign"))
    if can_write:
        R = TaxLegalSourceRevision
        empty = db.query(R).filter(R.evidence_status == EvidenceStatus.NOT_CAPTURED).order_by(R.id).all()
        gone, seen = retired_ids(db, [r.id for r in empty]), set()
        for r in reversed(empty):
            if r.id in gone or (r.handoff_ref and r.handoff_ref in seen):
                continue
            seen.add(r.handoff_ref)
            used = revision_in_use(db, r.handoff_ref)[0] if r.handoff_ref else None
            if used is not None and used.id > r.id:                  # a newer revision already has its evidence
                continue
            rows.append(_row(f"source:{r.id}", "source", DO, f"{r.handoff_ref or 'Source'} rev {r.id}: add its evidence",
                             f"{TCC}/sources?source={r.id}", "Add the evidence", when=ai._iso(r.created_at), preview=r.title))
    return rows


def _tenants(db: Session, user) -> list:
    """What organizations asked Zoiko's Tenant Tax Approver for: one row per company when several things came together."""
    from app.modules.tax import policy_approval, setup_bundle, tenant_approvals as ta, tenant_migration as tm

    rows, taken = [], set()
    who = lambda emails: ", ".join(emails) or "nobody yet: name a Tenant Tax Approver who did not publish this market"  # noqa: E731
    link = "/super-admin/tax-approvals"
    decides = has_capability(user, "tenant_tax.decide")
    for b in setup_bundle.bundles(db, user):
        taken |= {p["key"] for p in b["parts"]}
        mine = decides and b["can_decide"]
        left = next((p for p in b["parts"] if not p["can_decide"]), b["parts"][0])
        rows.append(_row(f"bundle:{b['id']}", "bundle", DECIDE if mine else WAITING, b["title"], f"{link}?bundle={b['id']}",
                         "Review" if mine else "Open", who=b["proposed_by_label"], when=b["proposed_at"], preview=b["organization_name"],
                         waits_for=None if mine else "the organization's Finance Approver" if left["waits_for_organization"]
                         else who(left["who_can_decide"]), note=None if mine else left["reason_if_not"]))
    for v in ta.list_pending(db, user):
        key = f"{v['kind']}:{v['id']}"
        if key in taken:
            continue
        m, mine = v.get("market") or {}, decides and v["can_decide"]
        what = {"activation": "Sale type", "regime": "Tax regime change", "legal_basis": "Legal basis",
                "einvoice_obligation": "E-invoice obligation"}.get(v["kind"], "Request")
        from app.modules.tax.enums import TRANSACTION_CLASS_LABELS, TransactionClass

        said = " · ".join(filter(None, (m.get("jurisdiction_code"), m.get("tax_type"),
                                       TRANSACTION_CLASS_LABELS.get(TransactionClass[m["transaction_class"]]) if m.get("transaction_class") else None)))
        rows.append(_row(key, v["kind"], DECIDE if mine else WAITING, f"#{v['id']} · {said or what}", f"{link}?item={key}",
                         "Review" if mine else "Open", who=v.get("proposed_by_label"), when=v.get("proposed_at"),
                         preview=" · ".join(filter(None, (what if said else None, (v.get("seller_entity") or {}).get("legal_name"), v.get("organization_name")))),
                         waits_for=None if mine else who(v["who_can_decide"]["emails"]), note=None if mine else v["reason_if_not"]))
    for c in tm.pending_confirmations(db, user)["items"]:
        if f"regime_migration:{c['id']}" in taken:
            continue
        mine = decides and c["can_decide"]
        rows.append(_row(f"regime_migration:{c['id']}", "regime_migration", DECIDE if mine else WAITING,
                         f"{c['seller_entity']['legal_name']}: move to automatic tax from {c['effective_date']}", f"{link}?item=regime_migration:{c['id']}",
                         "Review" if mine else "Open", when=c["chain"][0]["at"], preview=c["organization_name"],
                         waits_for=None if mine else who(c["who_can_decide"]), note=None if mine else c["reason_if_not"]))
    for a in policy_approval.approved_by_policy(db):
        v = ta.activation_view(db, a)
        rows.append(_row(f"policy:{a.id}", "policy", POLICY, f"#{a.id} · {v['seller_entity']['legal_name']}: approved by policy",
                         f"{link}?policy={a.id}", "Look at it", when=v["decided_at"], preview=v["decision_reason"], who=v["organization_name"]))
    return rows


def _rollouts(db: Session, user) -> list:
    from app.core import rollout

    rows, manages = [], has_capability(user, "rollout.manage")
    for c in rollout.waiting_changes(db):
        mine = manages and c["requested_by"] != user.id
        rows.append(_row(f"rollout:{c['id']}", "rollout", DECIDE if mine else WAITING, f"{c['label']}: {c['from']} to {c['to']}",
                         f"/super-admin/rollout-controls?change={c['id']}", "Review" if mine else "Open", who=c["requested_by_label"],
                         when=c["requested_at"], preview=f"For {c['organization'] or 'everyone'}. {c['reason'] or ''}".strip(),
                         waits_for=None if mine else ", ".join(c["who_can_confirm"]) or "nobody yet: a second platform administrator is needed",
                         note=None if mine else "You asked for this change." if manages else "Only a platform administrator can confirm it."))
    for c in rollout.waiting_changes(db, rollout.ASKED):
        rows.append(_row(f"ask:{c['id']}", "rollout_ask", DO if manages else WAITING, f"{c['organization']} asks to open: {c['label']}",
                         f"/super-admin/rollout-controls?ask={c['id']}", "Open the request" if manages else "Open",
                         who=c["requested_by_label"], when=c["requested_at"], preview=c["reason"],
                         waits_for=None if manages else "a platform administrator"))
    return rows


def _pilots(db: Session, user) -> list:
    from app.modules.auth.models import PlatformRole
    from app.modules.tax import certification_service as cs, pilot_service as ps

    rows = []
    for p in ps.list_pilot_tenants(db, named=True):
        if p["status"] != "AWAITING_SIGNATURE":
            continue
        first, second = not p["publisher_signed"], not p["signatory_signed"]
        signed = {p["publisher_signed_by"], p["signatory_signed_by"]} - {None}
        mine = user.id not in signed and (
            (first and user.has_platform_role(PlatformRole.TAX_PUBLISHER))
            or (second and user.has_platform_role(PlatformRole.RELEASE_SIGNATORY) and "G8" in cs.assigned_gates(db, user.id)))
        rows.append(_row(f"pilot:{p['id']}", "pilot", DECIDE if mine else WAITING, f"{p['organization_name']}: pilot company for {p['country']}",
                         f"/super-admin/pilot-readiness?country={p['country']}&pilot={p['id']}", "Review and sign" if mine else "Open",
                         who=p["created_by_label"], when=p["created_at"], preview=p["reason"],
                         waits_for=None if mine else " and ".join(filter(None, ("a Tax Publisher" if first else None,
                                                                              "a release signatory holding G8" if second else None)))))
    return rows


def staff(db: Session, user) -> dict:
    """By capability: nobody is shown a list they could not open before."""
    rows = []
    for capability, part in (("tax_registry.read", _registry), ("tenant_tax.read", _tenants), ("rollout.read", _rollouts),
                             ("tax_certification.read", _pilots)):
        if has_capability(user, capability):
            rows += part(db, user)
    return _done(rows)
