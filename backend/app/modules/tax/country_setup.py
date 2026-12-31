"""
app/modules/tax/country_setup.py
--------------------------------
UK Part D, D3: "Set up a country". One guided page for an organization admin: choose a country, pick or add the company,
record its tax number, choose what it sells, then products, customers, and the request to switch on governed tax.

This module only READS state and calls the existing services (TenantTaxService, ClassificationService,
BuyerEvidenceService, tenant_migration). It approves nothing, publishes nothing and adds no shortcut: every step still
goes through the approvals those services already require.

A country's status is worked out from real records, never stored:
  ready            Zoiko has an active rule pack, active rates and an open market for every sale type offered
  preparing        the country is offered here but one of those is still missing (the missing items are listed)
  not_available    the country is not offered by this setup yet
Only a country in COUNTRIES may go past step 1.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.modules.tax.approval_fallback import waits_for, zoiko_waits
from app.modules.tax.enums import (
    PlatformVersionStatus, RateVersionStatus, RegistrationStatus, TaxOperatingMode, TenantApprovalStatus,
    TransactionClass,
)

#: The countries this setup offers. Only what Zoiko has built a rule pack for. Goods, exports and foreign currency are
#: outside this setup (they stay held on the invoice with a reason).
COUNTRIES: Dict[str, dict] = {
    "GB": {
        "name": "United Kingdom",
        "in_name": "the United Kingdom",
        "tax_type": "VAT",
        "currency": "GBP",
        "tax_label": "VAT",
        "rule_pack": "GB-VAT-DOMESTIC-SERVICES",
        "number_label": "VAT registration number",
        "number_hint": "9 digits, or 12 for a group branch. The GB at the start is optional.",
        "checker": "HMRC",
        "sale_types": [
            {"key": "B2B_SERVICES", "label": "Services to UK businesses"},
            {"key": "B2C_SERVICES", "label": "Services to UK consumers"},
            {"key": "B2B_DIGITAL", "label": "Digital services (such as software or SaaS) to UK businesses"},
            {"key": "B2C_DIGITAL", "label": "Digital services (such as software or SaaS) to UK consumers"},
        ],
    },
    "AU": {
        "name": "Australia",
        "in_name": "Australia",
        "tax_type": "GST",
        "currency": "AUD",
        "tax_label": "GST",
        "rule_pack": "AU-GST-DOMESTIC-SERVICES",
        "number_label": "Australian business number (ABN)",
        "number_hint": "11 digits, for example 51 824 753 556. Spaces are fine.",
        "checker": "the Australian Business Register",
        "sale_types": [
            {"key": "B2B_SERVICES", "label": "Services to Australian businesses"},
            {"key": "B2C_SERVICES", "label": "Services to Australian consumers"},
            {"key": "B2B_DIGITAL", "label": "Digital services (such as software or SaaS) to Australian businesses"},
            {"key": "B2C_DIGITAL", "label": "Digital services (such as software or SaaS) to Australian consumers"},
        ],
    },
    "IN": {
        "name": "India",
        "in_name": "India",
        "tax_type": "GST",
        "currency": "INR",
        "tax_label": "GST",
        "rule_pack": "IN-GST-DOMESTIC-SERVICES",
        "number_label": "GSTIN",
        "number_hint": "15 characters. The first two digits are the GST code of the company's own State.",
        "checker": "the GST portal",
        "sale_types": [
            {"key": "B2B_SERVICES", "label": "Services to Indian businesses"},
            {"key": "B2C_SERVICES", "label": "Services to Indian consumers"},
            {"key": "B2B_DIGITAL", "label": "Digital services (such as software or SaaS) to Indian businesses"},
            {"key": "B2C_DIGITAL", "label": "Digital services (such as software or SaaS) to Indian consumers"},
        ],
        # Each of these must be in force. The SGST rate is not one of them: without it only sales within a State are held.
        "rates": ("IN-CGST", "IN-IGST", "IN-UTGST"),
        "needs_state": True,          # the State decides between IGST and CGST with SGST or UTGST
        "needs_sac": True,            # rule 46(g): the service code is on every invoice line
        # The two pre-checks of docs/tax/IN_PRODUCTION_SETUP.md (Tax Lead, 29 Dec 2026)
        "company_note": "Not for every company yet. If its turnover was above Rs 5 crore in any financial year since 2017-18, or it "
                        "is exempt from e-invoicing under a notified category, ask Zoiko before you go on.",
        "customers_note": "A customer with a GSTIN is taxed in the State of that GSTIN. Check it on the GST portal and record the "
                          "result in Customer tax evidence: until then, its invoices are held.",
    },
}

#: Shown in the country list as "Not available yet", so admins can see they are planned. Nothing can be set up for them.
LISTED_ONLY = {"US": "United States", "CA": "Canada", "IE": "Ireland"}

READY, PREPARING, NOT_AVAILABLE = "ready", "preparing", "not_available"
BULK_LIMIT = 200
_LIVE_ACT = (TenantApprovalStatus.PROPOSED, TenantApprovalStatus.APPROVED)
_GOODS = {TransactionClass.B2B_GOODS, TransactionClass.B2C_GOODS}


# ── platform side ───────────────────────────────────────────────────────────────────────────────────────────────────

def _refs(db: Session, country: str):
    from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

    cfg = COUNTRIES[country]
    j = db.query(TaxJurisdiction).filter(TaxJurisdiction.code == country).first()
    t = db.query(TaxTypeDefinition).filter(TaxTypeDefinition.code == cfg["tax_type"]).first()
    return j, t


def platform_missing(db: Session, country: str, on_date: Optional[date] = None) -> List[str]:
    """What Zoiko still has to do before this country is ready, in plain words. Empty = ready."""
    from app.modules.tax.policy_models import TaxMarketAvailabilityVersion, TaxRulePackVersion
    from app.modules.tax.registry_models import TaxComponent, TaxRateVersion

    cfg = COUNTRIES[country]
    j, t = _refs(db, country)
    if j is None or t is None:
        return [f"The {cfg['name']} tax registry is not loaded."]
    day = on_date or date.today()
    missing = []
    pack = db.query(TaxRulePackVersion).filter(TaxRulePackVersion.code == cfg["rule_pack"],
                                               TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE).first()
    if pack is None:
        missing.append(f"Zoiko has not switched on the {cfg['name']} {cfg['tax_label']} rules yet.")
    rate = (db.query(TaxRateVersion.id).join(TaxComponent, TaxComponent.id == TaxRateVersion.component_id)
            .filter(TaxComponent.jurisdiction_id == j.id, TaxComponent.tax_type_id == t.id,
                    TaxRateVersion.status == RateVersionStatus.ACTIVE, TaxRateVersion.valid_from <= day)
            .filter((TaxRateVersion.valid_to.is_(None)) | (TaxRateVersion.valid_to > day)).first())
    if rate is None:
        missing.append(f"Zoiko has no approved {cfg['name']} {cfg['tax_label']} rates in force today.")
    elif cfg.get("rates"):
        absent = [c for c in cfg["rates"] if not _rate_in_force(db, c, day)]
        if absent:
            missing.append(f"Zoiko has not approved all {cfg['name']} {cfg['tax_label']} rates yet: "
                           + ", ".join(c.split("-")[-1] for c in absent) + ".")
    open_classes = {r.transaction_class for r in db.query(TaxMarketAvailabilityVersion).filter(
        TaxMarketAvailabilityVersion.jurisdiction_id == j.id, TaxMarketAvailabilityVersion.tax_type_id == t.id,
        TaxMarketAvailabilityVersion.status == PlatformVersionStatus.ACTIVE,
        TaxMarketAvailabilityVersion.mode == TaxOperatingMode.NATIVE_RULEPACK_APPROVED).all()}
    closed = [s["label"] for s in cfg["sale_types"] if TransactionClass[s["key"]] not in open_classes]
    if closed:
        missing.append("Zoiko has not opened these sale types yet: " + "; ".join(closed) + ".")
    return missing


def _rate_in_force(db: Session, component: str, day: date) -> bool:
    from app.modules.tax.registry_models import TaxComponent, TaxRateVersion as R

    return db.query(R.id).join(TaxComponent, TaxComponent.id == R.component_id).filter(
        TaxComponent.code == component, R.status == RateVersionStatus.ACTIVE, R.valid_from <= day,
        (R.valid_to.is_(None)) | (R.valid_to > day)).first() is not None


def country_status(db: Session, country: str) -> dict:
    country = (country or "").upper()
    if country in COUNTRIES:
        missing = platform_missing(db, country)
        return {"country": country, "name": COUNTRIES[country]["name"], "status": PREPARING if missing else READY,
                "missing": missing}
    return {"country": country, "name": LISTED_ONLY.get(country, country), "status": NOT_AVAILABLE,
            "missing": ["Zoiko does not work out tax for this country yet. You can keep entering tax yourself."]}


def list_countries(db: Session) -> List[dict]:
    rows = [country_status(db, c) for c in COUNTRIES] + [country_status(db, c) for c in LISTED_ONLY]
    return sorted(rows, key=lambda r: ({READY: 0, PREPARING: 1}.get(r["status"], 2), r["name"]))


#: The page has seven steps; choosing the country is the first, the other six are detail()["steps"].
STEP_COUNT = 7


def _worked_on(db: Session, organization_id: int) -> List[tuple]:
    """(country, company id, when) for every company whose setup was started, newest first. Started = a tax number, a tax
    request or a move to governed tax was recorded, or a further company was added in a country offered here."""
    from app.modules.tax.models import EntityTaxActivation, EntityTaxRegistration, SellerLegalEntity
    from app.modules.tax.registry_models import TaxJurisdiction
    from app.modules.tax.tenant_migration import TenantRegimeMigration

    seen: Dict[tuple, str] = {}

    def note(country, entity_id, *when):
        key = ((country or "").upper(), entity_id)
        if key[0] in COUNTRIES:
            seen[key] = max([seen.get(key, "")] + [w.strftime("%Y-%m-%dT%H:%M:%S") for w in when if w is not None])

    entities = db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id,
                                                  SellerLegalEntity.is_active.is_(True)).all()
    country_of = {e.id: e.country_code for e in entities}
    for e in entities:
        if not e.is_default:
            note(e.country_code, e.id, e.created_at, e.updated_at)
    for model in (EntityTaxRegistration, EntityTaxActivation):
        for r, code in (db.query(model, TaxJurisdiction.code).join(TaxJurisdiction, TaxJurisdiction.id == model.jurisdiction_id)
                        .filter(model.organization_id == organization_id)):
            if r.seller_entity_id in country_of:
                note(code, r.seller_entity_id, r.created_at, getattr(r, "updated_at", None))
    for m in db.query(TenantRegimeMigration).filter(TenantRegimeMigration.organization_id == organization_id):
        if m.seller_entity_id in country_of:
            note(country_of[m.seller_entity_id], m.seller_entity_id, m.requested_at, m.approved_at, m.applied_at)
    return [(c, e, w) for (c, e), w in sorted(seen.items(), key=lambda kv: (kv[1], kv[0][1]), reverse=True)]


def progress(db: Session, organization_id: int) -> dict:
    """Where the organization left off (item 73): {"countries": {code: {...}}, "resume": {...} | None}. One entry per
    country: its newest company that is not finished, or else its newest finished one. "resume" is the newest unfinished
    company of all, or else the newest finished one, so the page opens where the person last worked."""
    countries: Dict[str, dict] = {}
    newest_done = None
    resume = None
    for country, entity_id, when in _worked_on(db, organization_id):
        if country in countries and not countries[country]["finished"]:
            continue
        d = detail(db, organization_id, country, entity_id)
        done = 1 + sum(1 for s in d["steps"].values() if s["done"])
        row = {"seller_entity_id": entity_id, "company": d["company"]["name"], "done": done, "total": STEP_COUNT,
               "finished": done == STEP_COUNT, "last_worked_at": when or None}
        if country not in countries or not row["finished"]:
            countries[country] = row
        here = {"country": country, "seller_entity_id": entity_id}
        if row["finished"]:
            newest_done = newest_done or here
        else:
            resume = resume or here
    return {"countries": countries, "resume": resume or newest_done}


_STEP_WORDS = (("country", "Country"), ("company", "Company"), ("registration", "Tax number"), ("sale_types", "What you sell"),
               ("products", "Product tax codes"), ("customers", "Customer addresses"), ("review", "Move to automatic tax"))


def companies_progress(db: Session, organization_id: int, viewer) -> dict:
    """Item 300: for the Tax overview, where every company is in the same seven steps this page shows, and who has the next one.
    A country not offered here has no steps ("steps": None): its tax is entered by hand, or already governed."""
    from app.modules.tax.approval_fallback import org_admin_label
    from app.modules.tax.models import SellerLegalEntity

    acts = getattr(viewer.role, "value", viewer.role) == "org_admin"
    admin = "you" if acts else org_admin_label(db, organization_id)
    out = []
    for e in db.query(SellerLegalEntity).filter(SellerLegalEntity.organization_id == organization_id,
                                                SellerLegalEntity.is_active.is_(True)).order_by(SellerLegalEntity.id):
        country = (e.country_code or "").upper()
        row = {"entity_id": e.id, "name": e.display_name or e.legal_name, "country": country or None,
               "country_name": (COUNTRIES.get(country) or {}).get("name") or LISTED_ONLY.get(country) or country or None,
               "governed": e.tax_regime.name == "GOVERNED", "steps": None, "done": None, "total": None, "next": None, "link": None}
        out.append(row)
        if country not in COUNTRIES:
            continue
        d = detail(db, organization_id, country, e.id, viewer)
        left: Dict[int, dict] = {}
        for item in d["left"]:
            left.setdefault(item["step"], item)
        base = f"/billing/tax/governance/country-setup?country={country}&entity={e.id}"
        steps = []
        for n, (key, label) in enumerate(_STEP_WORDS, 1):
            todo = left.get(n)
            done = n == 1 or d["steps"][key]["done"]
            steps.append({"n": n, "key": key, "label": label, "state": "done" if done else "waiting" if todo and todo["waits_for"] else "todo",
                          "who": None if done else (todo or {}).get("waits_for") or admin})
        first = d["left"][0] if d["left"] else None
        row.update(steps=steps, done=sum(1 for s in steps if s["state"] == "done"), total=STEP_COUNT, link=base,
                   next=first and {"step": first["step"], "label": first["label"], "button": first["button"],
                                   "waits_for": first["waits_for"] or admin, "mine": acts and first["waits_for"] is None,
                                   "advice": first["advice"], "link": f"{base}&step={first['step']}"})
    return {"items": out}


def _supported(country: str) -> str:
    country = (country or "").upper()
    if country not in COUNTRIES:
        raise BadRequestException(f"{LISTED_ONLY.get(country, country)} can't be set up here yet: Zoiko does not work "
                                  "out tax for it. You can keep entering tax yourself.")
    return country


# ── the tenant's records ────────────────────────────────────────────────────────────────────────────────────────────

def _entity(db: Session, organization_id: int, entity_id: int):
    from app.modules.tax.models import SellerLegalEntity

    e = db.query(SellerLegalEntity).filter(SellerLegalEntity.id == entity_id,
                                           SellerLegalEntity.organization_id == organization_id).first()
    if e is None:
        raise NotFoundException("Company", entity_id)
    return e


def _masked(number: str) -> str:
    n = re.sub(r"\s", "", number or "")
    return ("•" * max(len(n) - 4, 0)) + n[-4:]


def _refused(reg) -> bool:
    """A new number the Finance Approver turned down: it never came into force, so it can be recorded again (item 212)."""
    return reg.status == RegistrationStatus.PENDING and reg.check_state == "rejected"


def _refused_registration(db: Session, organization_id: int, entity_id: int, j, t):
    from app.modules.tax.models import EntityTaxRegistration as Reg

    rows = db.query(Reg).filter(Reg.organization_id == organization_id, Reg.seller_entity_id == entity_id,
                                Reg.jurisdiction_id == j.id, Reg.tax_type_id == t.id).order_by(Reg.id.desc()).all()
    return next((r for r in rows if _refused(r)), None)


def _registration(db: Session, organization_id: int, entity_id: int, j, t):
    from app.modules.tax.models import EntityTaxRegistration as Reg

    rows = db.query(Reg).filter(Reg.organization_id == organization_id, Reg.seller_entity_id == entity_id,
                                Reg.jurisdiction_id == j.id, Reg.tax_type_id == t.id).order_by(Reg.id.desc()).all()
    usable = [r for r in rows if r.status in (RegistrationStatus.ACTIVE, RegistrationStatus.PENDING)
              and not _refused(r)]
    return usable[0] if usable else None


def _activations(db: Session, organization_id: int, entity_id: int, j, t) -> Dict[str, object]:
    """Newest activation per sale type for this company, country and tax type."""
    from app.modules.tax.models import EntityTaxActivation as Act

    out: Dict[str, object] = {}
    for a in db.query(Act).filter(Act.organization_id == organization_id, Act.seller_entity_id == entity_id,
                                  Act.jurisdiction_id == j.id, Act.tax_type_id == t.id).order_by(Act.id).all():
        key = a.transaction_class.name
        prev = out.get(key)
        # a live one (proposed or approved) wins over an older rejected or withdrawn one
        if prev is None or a.status in _LIVE_ACT or prev.status not in _LIVE_ACT:
            out[key] = a
    return out


_ACT_WORD = {TenantApprovalStatus.PROPOSED: "waiting", TenantApprovalStatus.APPROVED: "approved",
             TenantApprovalStatus.REJECTED: "rejected", TenantApprovalStatus.WITHDRAWN: "withdrawn",
             TenantApprovalStatus.SUPERSEDED: "replaced"}


def _activation_view(a, db: Optional[Session] = None) -> dict:
    waiting_for = advice = None
    if a.status == TenantApprovalStatus.PROPOSED:
        w = (waits_for(db, a.organization_id, "activation", a.proposed_by)
             if db is not None and getattr(a, "tenant_check_state", None) == "pending" else zoiko_waits(db, a))
        waiting_for, advice = w["text"], w["advice"]
    return {"activation_id": a.id, "state": _ACT_WORD.get(a.status, a.status.name.lower()), "waiting_for": waiting_for,
            "advice": advice, "reason": getattr(a, "decision_reason", None) or getattr(a, "rejection_reason", None)}


THIS, OTHER, NOBODY = "this", "other", "none"


def billed_by(db: Session, organization_id: int, entity) -> dict:
    """Which of the organization's products and customers this company bills (28 Dec 2026, item 58), from records that already
    exist: {"products": {id: who}, "customers": {id: who}} with who = "this" | "other"; an id that is missing is billed by
    nobody yet.

    The link is the seller recorded on invoices and quotations (cancelled, deleted, rejected and expired ones don't count).
    A company chosen on the product ("Sold by") or the customer ("Billed by") is used first (item 82).
    A document with no seller, an active subscription and an active contract are billed by the organization's default
    company: that is what LegalEntityService.resolve_issuing_entity gives them. Something billed by two companies counts
    for both, so "this" wins over "other"."""
    from app.modules.billing.models import (
        BillingCustomer, BillingSubscriptionStatus, Contract, ContractItem, ContractStatus, Invoice, InvoiceItem, InvoiceStatus,
        PricingPlan, Product, Quotation, QuotationItem, QuoteStatus, Subscription,
    )
    from app.modules.tax.models import SellerLegalEntity

    default_id = (db.query(SellerLegalEntity.id).filter(SellerLegalEntity.organization_id == organization_id,
                                                        SellerLegalEntity.is_default.is_(True)).scalar())
    products: Dict[int, str] = {}
    customers: Dict[int, str] = {}

    def mark(into, record_id, seller_id):
        if record_id is None:
            return
        if (seller_id or default_id) == entity.id:
            into[record_id] = THIS
        else:
            into.setdefault(record_id, OTHER)

    documents = (
        (Invoice, InvoiceItem, InvoiceItem.invoice_id,
         [Invoice.deleted_at.is_(None), Invoice.status != InvoiceStatus.CANCELLED]),
        (Quotation, QuotationItem, QuotationItem.quotation_id,
         [Quotation.status.notin_([QuoteStatus.REJECTED, QuoteStatus.EXPIRED, QuoteStatus.CANCELLED])]),
    )
    for doc, line, fk, live in documents:
        for cid, seller in db.query(doc.customer_id, doc.seller_entity_id).filter(
                doc.organization_id == organization_id, *live).distinct():
            mark(customers, cid, seller)
        for pid, seller in (db.query(line.product_id, doc.seller_entity_id).join(doc, doc.id == fk)
                            .filter(doc.organization_id == organization_id, line.product_id.isnot(None), *live).distinct()):
            mark(products, pid, seller)
    for cid, pid, plan_pid in (db.query(Subscription.customer_id, Subscription.product_id, PricingPlan.product_id)
                               .outerjoin(PricingPlan, PricingPlan.id == Subscription.pricing_plan_id)
                               .filter(Subscription.organization_id == organization_id,
                                       Subscription.status.in_([BillingSubscriptionStatus.ACTIVE, BillingSubscriptionStatus.PAUSED,
                                                                BillingSubscriptionStatus.PAST_DUE])).distinct()):
        mark(customers, cid, None)
        mark(products, pid or plan_pid, None)
    for cid, pid in (db.query(Contract.customer_id, ContractItem.product_id)
                     .outerjoin(ContractItem, ContractItem.contract_id == Contract.id)
                     .filter(Contract.organization_id == organization_id, Contract.deleted_at.is_(None),
                             Contract.status == ContractStatus.ACTIVE).distinct()):
        mark(customers, cid, None)
        mark(products, pid, None)
    # "Sold by" and "Billed by", when somebody chose them, come before what the history says (item 82).
    for into, model, column in ((products, Product, Product.sold_by_entity_id),
                                (customers, BillingCustomer, BillingCustomer.billed_by_entity_id)):
        for record_id, seller in db.query(model.id, column).filter(model.organization_id == organization_id, column.isnot(None)):
            into[record_id] = THIS if seller == entity.id else OTHER
    return {"products": products, "customers": customers}


def _split(ids: List[int], todo: list, who: Dict[int, str], view, limit: int) -> dict:
    """The counts and rows of this company, and everything else under "others" (never hidden from the total, only apart)."""
    mine = [r for r in todo if who.get(r.id) == THIS]
    rest = [r for r in todo if who.get(r.id) != THIS]
    total = sum(1 for i in ids if who.get(i) == THIS)
    return {"total": total, "missing": len(mine), "items": [view(r) for r in mine[:limit]],
            "others": {"total": len(ids) - total, "missing": len(rest),
                       "items": [{**view(r), "billed_by": who.get(r.id, NOBODY)} for r in rest[:limit]]}}


def _step_done(step: dict) -> bool:
    """Nothing of this company is missing. A company that has billed nothing yet has no list of its own, so then the step
    is done only when nothing in the whole organization is missing: an empty list must never look finished."""
    return step["missing"] == 0 and (step["total"] > 0 or step["others"]["missing"] == 0)


_DIGITAL = re.compile(r"\b(saas|software|apps?|cloud|platform|digital|online|web|hosting|hosted|licen[cs]es?|downloads?|e-?books?|api|"
                      r"streaming)\b", re.IGNORECASE)
_SERVICE = re.compile(r"\b(consult\w*|advis\w*|advice|support|maintenance|installation|implementation|design|repairs?|cleaning|"
                      r"onboarding|professional services?)\b", re.IGNORECASE)


def suggested_code(product, codes: List[dict]) -> Optional[dict]:
    """Item 217: the published tax code this product most likely needs, only when exactly one fits: {tax_code_id, code, why}.
    A suggestion the person accepts and the Finance Approver still approves; nothing is chosen for them."""
    from app.modules.tax.product_tax_codes import telecom_word

    if getattr(product.product_type, "value", product.product_type) == "good" or telecom_word(product):     # item 247
        return None
    text = " ".join(filter(None, (product.name, product.description)))
    digital, service = _DIGITAL.search(text), _SERVICE.search(text)
    if bool(digital) == bool(service):
        return None
    word, category = (digital, "DIGITAL") if digital else (service, "SERVICES")
    fits = [c for c in codes if c["supply_category"] == category]
    if len(fits) != 1:
        return None
    return {"tax_code_id": fits[0]["tax_code_id"], "code": fits[0]["code"], "name": fits[0]["name"],
            "why": f'"{word[0]}" in its name or description'}


def unclassified_products(db: Session, organization_id: int, who: Dict[int, str], limit: int = BULK_LIMIT,
                          needs_sac: bool = False) -> dict:
    """needs_sac (India): an approved tax code without a service code is not enough, unless another company sells the product."""
    from app.modules.billing.models import Product
    from app.modules.tax.models import ProductTaxClassification as PTC

    rows = {}
    for c in db.query(PTC).filter(PTC.organization_id == organization_id,
                                  PTC.status.in_(_LIVE_ACT)).order_by(PTC.id).all():
        if c.status == TenantApprovalStatus.APPROVED or c.product_id not in rows:
            rows[c.product_id] = c
    prods = (db.query(Product.id, Product.name, Product.code, Product.currency, Product.product_type, Product.description).filter(
        Product.organization_id == organization_id, Product.is_active.is_(True), Product.deleted_at.is_(None))
        .order_by(Product.name, Product.id).all())
    no_sac = {p.id for p in prods if needs_sac and who.get(p.id) != OTHER and p.id in rows
              and rows[p.id].status == TenantApprovalStatus.APPROVED and not rows[p.id].hsn_sac_code}
    asked = {c.product_id: c for c in db.query(PTC).filter(PTC.organization_id == organization_id, PTC.product_id.in_(no_sac),
                                                          PTC.status == TenantApprovalStatus.PROPOSED)} if no_sac else {}
    current = {pid: rows[pid].tax_code_id for pid in no_sac}
    for pid in no_sac:                       # the code with the SAC is a new request, which may be waiting already
        rows.pop(pid)
        if pid in asked:
            rows[pid] = asked[pid]
    todo = [p for p in prods if p.id not in rows or rows[p.id].status != TenantApprovalStatus.APPROVED]
    codes = published_tax_codes(db) if todo else []
    return _split([p.id for p in prods], todo, who, lambda p: {
        "product_id": p.id, "name": p.name, "code": p.code, "state": "waiting" if p.id in rows else "missing",
        "currency": p.currency, "suggested_code": None if p.id in rows else suggested_code(p, codes),
        "waiting_for": (waits_for(db, organization_id, "product_classification", rows[p.id].proposed_by)["text"]
                        if p.id in rows else None),
        "proposal_id": rows[p.id].id if p.id in rows else None,
        **({"current_tax_code_id": current.get(p.id)} if needs_sac else {})}, limit)


def _customers_done(step: dict) -> bool:
    """Done when every customer this country needs is confirmed. With none to look at, the earlier rule applies (an empty list
    never looks finished while somebody in the organization still has no address)."""
    here = step["here"]
    return here["missing"] == 0 and (here["total"] > 0 or _step_done(step))


#: Where the customer form keeps the separate parts of the billing address (in custom_fields: no column of its own).
ADDRESS_PARTS = "billing_address_parts"


def customers_without_tax_address(db: Session, organization_id: int, who: Dict[int, str], limit: int = BULK_LIMIT,
                                  country: Optional[str] = None) -> dict:
    """Customers with no structured tax address (CustomerTaxAddress). The billing country typed on a customer is
    shown as a suggestion only: it is never treated as confirmed."""
    from app.modules.billing.models import BillingCustomer as C
    from app.modules.tax.enums import AddressRole
    from app.modules.tax.models import CustomerTaxAddress as A

    addresses = db.query(A).filter(A.organization_id == organization_id, A.superseded_at.is_(None), A.country_code.isnot(None)).all()
    located = {a.customer_id: a.country_code for a in addresses}
    custs = (db.query(C).filter(C.organization_id == organization_id, C.deleted_at.is_(None), C.is_active.is_(True))
             .order_by(C.display_name, C.id).all())
    todo = [c for c in custs if c.id not in located]

    from app.modules.auth.country_currency import resolve_country_code

    def suggestion(c):
        raw = (c.billing_country or "").strip()
        try:
            code = resolve_country_code(raw) if raw else None
        except Exception:
            code = None
        # Shown to the person, who confirms it: nothing is copied without them. The separate fields are the ones typed on the
        # customer form (item 204); a customer saved before that has only the free text.
        parts = (c.custom_fields or {}).get(ADDRESS_PARTS) if isinstance(c.custom_fields, dict) else None
        # Parts whose text is no longer the printed address are out of date: the address was changed somewhere else.
        current = isinstance(parts, dict) and str(parts.get("text") or "").strip() == str(c.billing_address or "").strip()
        parts = parts if current else {}
        return {"country_code": code, "address_text": c.billing_address,
                **{k: parts.get(k) or None for k in ("line1", "city", "subdivision_code", "postal_code")}}

    def view(c):
        return {"customer_id": c.id, "name": c.display_name, "suggested": suggestion(c)}

    out = _split([c.id for c in custs], todo, who, view, limit)
    if country is None:
        return out
    # Item 214: the ones this country's setup needs, first. In this country and not billed by another company, or billed by this
    # company and with no country on the customer yet. Everybody else is under "elsewhere": not needed here.
    code_of = {c.id: located.get(c.id) or suggestion(c)["country_code"] for c in custs}

    def needed(c):
        return (code_of[c.id] == country and who.get(c.id) != OTHER) or (code_of[c.id] is None and who.get(c.id) == THIS)

    # Item 271: billed by this company, but in another country. They can be confirmed here too; their invoices are held.
    def outside(c):
        return who.get(c.id) == THIS and code_of[c.id] not in (None, country)

    here, elsewhere = [c for c in todo if needed(c)], [c for c in todo if not needed(c) and not outside(c)]
    abroad = [c for c in custs if outside(c)]
    waiting = [c for c in abroad if c.id not in located]
    out["outside"] = {"total": len(abroad), "missing": len(waiting), "items": [view(c) for c in waiting[:limit]],
                      "confirmed": [{"customer_id": c.id, "name": c.display_name, "country_code": code_of[c.id]}
                                    for c in abroad if c.id in located][:limit]}
    # Item 274: a country without town, postcode and street (an older import): used for tax, and still to be completed.
    bare = {a.customer_id for a in addresses if a.role == AddressRole.BILLING and not (a.city or a.postal_code or a.line1)}
    partial = [c for c in custs if c.id in bare and code_of[c.id] == country and who.get(c.id) != OTHER]
    out["incomplete"] = {"total": len(partial), "items": [
        {**(v := view(c)), "suggested": {**v["suggested"], "country_code": country}} for c in partial[:limit]]}
    out["here"] = {"total": sum(1 for c in custs if needed(c)), "missing": len(here), "items": [view(c) for c in here[:limit]]}
    out["elsewhere"] = {"missing": len(elsewhere),
                        "items": [{**view(c), "billed_by": who.get(c.id, NOBODY)} for c in elsewhere[:limit]]}
    return out


def detail(db: Session, organization_id: int, country: str, seller_entity_id: Optional[int] = None, viewer=None) -> dict:
    """Everything the setup page shows, for one country and (optionally) one company."""
    from app.core import rollout
    from app.modules.tax import tenant_migration, verification_services as vs
    from app.modules.tax.legal_entity_service import LegalEntityService

    status = country_status(db, country)
    country = status["country"]
    out = {**status, "config": None, "companies": [], "company": None, "steps": None}
    if country not in COUNTRIES:
        return out
    cfg = COUNTRIES[country]
    out["config"] = {k: cfg[k] for k in ("name", "in_name", "tax_label", "currency", "number_label", "number_hint", "checker", "sale_types")}
    out["config"].update({k: cfg.get(k) for k in ("needs_state", "needs_sac", "company_note", "customers_note")})
    if country == "IN" and not _rate_in_force(db, "IN-SGST", date.today()):
        out["config"]["sales_note"] = ("Sales within the company's own State are held for now: Zoiko has no approved State GST (SGST) rate "
                                       "yet. Sales to other States are worked out, and so are sales within a Union territory that "
                                       "has no legislature, such as Chandigarh.")
    entities = LegalEntityService(db).list_entities(organization_id)
    out["companies"] = [{"id": e.id, "name": e.display_name or e.legal_name, "legal_name": e.legal_name, "entity_code": e.entity_code,
                         "country_code": e.country_code, "tax_regime": e.tax_regime.name,
                         "has_issued_invoices": LegalEntityService(db).has_issued_invoices(e.id, organization_id)}
                        for e in entities]
    if seller_entity_id is None:
        return out
    e = _entity(db, organization_id, seller_entity_id)
    j, t = _refs(db, country)
    missing_fields = [label for label, v in (("legal name", e.legal_name), ("address", e.address_line1),
                                              ("town or city", e.city), ("postcode", e.postal_code),
                                              *((("State", e.subdivision_code),) if cfg.get("needs_state") else ()))
                      if not (v or "").strip()]
    in_country = (e.country_code or "").upper() == country
    company = {"id": e.id, "name": e.display_name or e.legal_name, "country_code": e.country_code,
               "tax_regime": e.tax_regime.name, "missing_fields": missing_fields, "in_country": in_country}
    out["company"] = company
    reg = _registration(db, organization_id, e.id, j, t) if (j and t) else None
    refused = _refused_registration(db, organization_id, e.id, j, t) if (j and t) else None
    acts = _activations(db, organization_id, e.id, j, t) if (j and t) else {}
    billed = billed_by(db, organization_id, e)
    products = unclassified_products(db, organization_id, billed["products"], needs_sac=bool(cfg.get("needs_sac")))
    customers = customers_without_tax_address(db, organization_id, billed["customers"], country=country)
    migrations = tenant_migration.list_for(db, organization_id, e.id, viewer)
    latest = migrations[0] if migrations else None
    governed = e.tax_regime.name == "GOVERNED"
    migration_on = tenant_migration.enabled(organization_id)
    printed = bool((e.primary_tax_id or "").strip())       # D-UKD-13: the number invoices print
    out["steps"] = {
        "company": {"done": in_country and not missing_fields},
        "registration": {
            "done": reg is not None and reg.status == RegistrationStatus.ACTIVE and printed,
            "printed_on_invoices": printed,
            "record": None if reg is None else {
                "registration_id": reg.id, "number": _masked(reg.registration_number),
                "state": "waiting" if reg.status == RegistrationStatus.PENDING else "recorded",
                "waiting_for": (waits_for(db, organization_id, "registration", reg.check_proposed_by or reg.created_by)["text"]
                                if reg.status == RegistrationStatus.PENDING else None),
                "valid_from": reg.valid_from.isoformat()},
            "refused": None if reg is not None or refused is None else {
                "number": _masked(refused.registration_number), "reason": refused.check_reason},
            "checked_with": None,   # never verified automatically
            "checker_on": country in (own := {"GB": vs.HMRC, "AU": vs.ABN}) and vs.is_enabled(own[country]),
        },
        "sale_types": {
            "done": any(a.status == TenantApprovalStatus.APPROVED for a in acts.values()),
            "items": [{**s, **(_activation_view(acts[s["key"]], db) if s["key"] in acts else
                               {"activation_id": None, "state": "not_requested", "waiting_for": None, "advice": None, "reason": None})}
                      for s in cfg["sale_types"]],
        },
        "products": {"done": _step_done(products), **products},
        "customers": {"done": _customers_done(customers), "warning_only": True, **customers},
        "review": {
            "done": governed,
            "migration_enabled": migration_on,
            # Item 225: the organization can ask Zoiko to open this step, and sees where that request is
            "opening": rollout.ask_state(db, tenant_migration.FLAG, organization_id) if not migration_on else {"state": "open"},
            "migration": latest,
            "governed": governed,
            "numbering": _numbering(db, organization_id, e),
            # D-UKD-13: the registration is recorded but the company record, which invoices print, has no number
            "vat_number_missing": bool(reg is not None and reg.status == RegistrationStatus.ACTIVE and not printed),
        },
    }
    out["left"] = whats_left(out)
    out["known_towns"] = known_towns(db, organization_id, country)
    return out


def known_towns(db: Session, organization_id: int, country: str) -> List[dict]:
    """Town and state this organization itself already saved for a postcode of this country (items 206 and 207). A suggestion
    from its own records: no address list of a post office is copied here."""
    from app.modules.tax.models import CustomerTaxAddress as A, SellerLegalEntity as E

    seen: Dict[tuple, dict] = {}
    rows = db.query(E.postal_code, E.city, E.subdivision_code).filter(E.organization_id == organization_id, E.country_code == country).all()
    rows += db.query(A.postal_code, A.city, A.subdivision_code).filter(
        A.organization_id == organization_id, A.country_code == country, A.superseded_at.is_(None)).limit(500).all()
    for pc, city, state in rows:
        if (pc or "").strip() and (city or "").strip():
            key = (re.sub(r"\s", "", pc).upper(), city.strip().lower())
            seen.setdefault(key, {"postal_code": key[0], "city": city.strip(), "subdivision_code": state or None})
    return list(seen.values())[:200]


def all_known_towns(db: Session, organization_id: int) -> List[dict]:
    """`known_towns` of every country in use, with its country: the forms warn about a town that belongs to another place (item 265)."""
    from app.modules.tax.models import CustomerTaxAddress as A, SellerLegalEntity as E

    used = {cc for (cc,) in db.query(E.country_code).filter(E.organization_id == organization_id).distinct()}
    used |= {cc for (cc,) in db.query(A.country_code).filter(A.organization_id == organization_id, A.superseded_at.is_(None)).distinct()}
    return [{**t, "country_code": cc} for cc in sorted(filter(None, used)) for t in known_towns(db, organization_id, cc)]


def whats_left(d: dict) -> List[dict]:
    """Item 218: only what is still needed for this company, in order. {key, step, label, button, waits_for, advice}: `waits_for`
    None = the person setting it up does it now; otherwise who it waits for. Built from the same facts the steps show."""
    cfg, steps, company = d["config"], d["steps"], d["company"]
    out: List[dict] = []

    def add(key, step, label, button, waits=None, advice=None):
        out.append({"key": key, "step": step, "label": label, "button": button, "waits_for": waits, "advice": advice})

    def some(n, one, many):
        return f"{n} {one if n == 1 else many}"

    if not steps["company"]["done"]:
        add("company", 2, "Complete the company: " + (", ".join(company["missing_fields"]) or "its country"), "Complete the company")
    reg, rec = steps["registration"], steps["registration"]["record"]
    if rec is None:
        add("registration", 3, f"Add the {cfg['number_label']}"
            + (" again: your Finance Approver turned the last one down" if reg["refused"] else ""), "Add the number")
    elif rec["state"] == "waiting":
        add("registration", 3, f"The {cfg['number_label']} is approved", "See the number", rec["waiting_for"])
    elif not reg["printed_on_invoices"]:
        add("registration", 3, f"Confirm the {cfg['number_label']}, so invoices print it", "Confirm the number")
    sales = steps["sale_types"]["items"]
    waiting = [s for s in sales if s["state"] == "waiting"]
    if waiting:
        add("sale_types", 4, f"{some(len(waiting), 'sale type is', 'sale types are')} approved", "See the sale types",
            waiting[0]["waiting_for"], waiting[0]["advice"])
    elif not steps["sale_types"]["done"]:
        add("sale_types", 4, "Choose what you sell and send it for approval", "Choose what you sell")
    prods = steps["products"]
    if not prods["done"]:
        todo = [p for p in prods["items"] if p["state"] == "missing"]
        held = [p for p in prods["items"] if p["state"] == "waiting"]
        if todo or not held:
            add("products", 5, f"Give {some(len(todo), 'product', 'products')} a tax code{' and a SAC' if cfg.get('needs_sac') else ''}" if todo
                else "Give the products this company will sell a tax code", "Choose tax codes")
        if held:
            add("products_waiting", 5, f"{some(len(held), 'product tax code is', 'product tax codes are')} approved", "See the products",
                held[0]["waiting_for"])
    cust = steps["customers"]
    if not cust["done"]:
        n = cust["here"]["missing"]
        add("customers", 6, f"Confirm the tax address of {some(n, 'customer', 'customers')}" if n
            else f"Add a customer in {cfg['in_name']}", "Confirm customers" if n else "Add a customer")
    review = steps["review"]
    if not review["done"]:
        m, opening = review["migration"], review["opening"]["state"]
        if opening in ("asked", "confirming"):
            add("open", 7, "Automatic tax is opened for your organization", "See step 7",
                "a platform administrator at Zoiko" if opening == "asked" else "a second platform administrator at Zoiko")
        elif opening != "open":
            add("open", 7, "Ask Zoiko to open automatic tax for your organization", "Ask Zoiko to open it")
        elif m is not None and m["status"] in ("REQUESTED", "APPROVED"):
            add("move", 7, f"The move to automatic {cfg['tax_label']} is approved", "See the move", m["waits_for"]["text"], m["waits_for"]["advice"])
        elif m is not None and m["status"] == "CONFIRMED":
            add("move", 7, f"Automatic {cfg['tax_label']} starts on its start date", "See the move", f"the start date, {m['effective_date']}")
        elif review["numbering"]["message"]:
            add("numbering", 7, "Give this company its own invoice number series", "Choose a series")
        else:
            add("move", 7, f"Ask for the move to automatic {cfg['tax_label']}", "Review and send")
    return out


def _numbering(db, organization_id: int, entity) -> dict:
    """D-UKD-11: the series this company's governed invoices will use, and whether another governed company already uses
    it (then every new invoice would be refused, so switching on is blocked until it has its own series)."""
    from app.modules.billing.debit_note_models import DocumentNumberSeries
    from app.modules.billing.services import document_numbering as dn
    from app.modules.tax import tenant_migration

    today = date.today()
    started = db.query(DocumentNumberSeries.id).filter(
        DocumentNumberSeries.organization_id == organization_id, DocumentNumberSeries.seller_entity_id == entity.id,
        DocumentNumberSeries.document_type.in_(("invoice", "credit_note"))).first() is not None
    clash = tenant_migration.numbering_clash(db, organization_id, entity)
    india = (entity.country_code or "").upper() == "IN"
    if india and not clash:             # every Indian company gets its own series, also before either is on automatic tax
        clash = tenant_migration.numbering_clash(db, organization_id, entity, earlier_companies=True)
    extra = {}
    if india:
        room = dn.MAX_STATUTORY_LENGTH - len(dn.render_number("", dn.period_for(entity, today), 99999))
        extra = {"max_length": room, "suggested": None if started else _free_series(db, organization_id, entity)}
    return {**extra, "invoice_series": dn.series_for(entity, "invoice"), "credit_note_series": dn.series_for(entity, "credit_note"),
            "example": dn.render_number(dn.series_for(entity, "invoice"), dn.period_for(entity, today), 1),
            "applies": getattr(entity.tax_regime, "name", entity.tax_regime) == "GOVERNED",   # item 288: until then the organization's series is used
            "can_change": not started, "clash_with": [c["name"] for c in clash],
            "message": tenant_migration.clash_message(clash, entity.country_code) if clash else None}


def _free_series(db: Session, organization_id: int, entity) -> Optional[dict]:
    """The first pair (I2 for invoices and C2 for credit notes, and so on) that no company of the organization uses. A suggestion."""
    from app.modules.billing.services import document_numbering as dn
    from app.modules.tax.models import SellerLegalEntity as E

    others = db.query(E).filter(E.organization_id == organization_id, E.id != entity.id).all()
    used = {dn.series_for(e, kind) for e in others for kind in ("invoice", "credit_note")}
    return next(({"invoice": f"I{n}", "credit_note": f"C{n}"} for n in "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
                 if not {f"I{n}", f"C{n}"} & used), None)


# ── actions (each calls the existing service, so its approvals still apply) ─────────────────────────────────────────

def check_number(country: str, number: str) -> str:
    """Format check only. A number that passes is NOT verified: verification is a separate check with the tax office."""
    from app.modules.tax import verification_services as vs

    country = _supported(country)
    if country == "GB":
        v = vs.clean_vrn(number)
        if not re.fullmatch(r"\d{9}(\d{3})?", v):
            raise BadRequestException("A UK VAT registration number is 9 digits (or 12 for a group branch), "
                                      "optionally starting with GB. Check the number and try again.")
        return "GB" + v
    if country == "AU":
        digits = re.sub(r"[\s\-]", "", number or "")
        if not vs.check_abn(digits):
            raise BadRequestException("An ABN is 11 digits and this one does not pass the ABN's own check digits. "
                                      "Check the number and try again.")
        return digits
    if country == "IN":
        from app.modules.tax.india_gst import check_gstin

        found = check_gstin(number)
        if not found.ok:
            raise BadRequestException({
                "GSTIN_SYNTAX": "A GSTIN has 15 characters: a 2-digit State code, a 10-character PAN, an entity number, Z and a check character.",
                "GSTIN_STATE_CODE": "The first two digits are not a GST State code.",
                "GSTIN_CHECKSUM": "The check character (the last one) does not match: a digit or letter is probably mistyped.",
            }[found.reason] + " Check the number and try again.")
        return re.sub(r"\s", "", number).upper()
    return number.strip()


def record_registration(db: Session, organization_id: int, actor_id: int, country: str, *, seller_entity_id: int,
                        registration_number: str, valid_from: date) -> dict:
    """Step 3. One registration per company, country and tax type: a second call returns the existing record."""
    from app.modules.tax import number_fill
    from app.modules.tax.tenant_tax_service import TenantTaxService

    country = _supported(country)
    e = _entity(db, organization_id, seller_entity_id)
    if (e.country_code or "").upper() != country:
        raise BadRequestException(f"This company is not based in {COUNTRIES[country]['in_name']}. Choose or add a "
                                  "company in that country first.")
    number = check_number(country, registration_number)
    from app.core import company_numbers

    number = company_numbers.checked(db, organization_id, number, country)          # item 381: check digits and test numbers
    if country == "IN":
        from app.modules.tax.india_gst import STATES, state_code

        own = state_code(e.subdivision_code)
        if own is None:
            raise BadRequestException("Add the company's State first (step 2): it must be the State of the GSTIN.")
        if own != number[:2]:
            raise BadRequestException(f"This GSTIN is registered in {STATES.get(number[:2], ('', 'another place'))[1]} ({number[:2]}), but the "
                                      f"company's State is {STATES[own][1]} ({own}). Check the number, or correct the State in Tax "
                                      "governance > Legal entities.")
    j, t = _refs(db, country)
    if j is None or t is None:
        raise BadRequestException(f"The {COUNTRIES[country]['name']} tax registry is not loaded. Ask Zoiko.")
    existing = _registration(db, organization_id, e.id, j, t)
    if existing is not None:
        try:
            same = check_number(country, existing.registration_number or "") == number
        except BadRequestException:
            same = False
        if not same:
            # D-UKD-13: an existing registration is never changed here. Say so, instead of keeping the old number silently.
            raise BadRequestException(
                f"This company already has a {COUNTRIES[country]['number_label']} recorded ({_masked(existing.registration_number)}), "
                "and it is different from the one you entered. To change it, end the old registration in Tax governance > "
                "Registrations and record the new one; your Finance Approver approves it.")
        number_fill.fill(db, existing, actor_id)                    # a company set up before its number was filled in (D-UKD-13)
        db.commit()
        return {"result": "exists", "registration_id": existing.id, "waiting": existing.status == RegistrationStatus.PENDING}
    row = TenantTaxService(db).create_registration(organization_id, actor_id, seller_entity_id=e.id,
                                                   jurisdiction_id=j.id, tax_type_id=t.id,
                                                   registration_number=number, valid_from=valid_from)
    return {"result": "created", "registration_id": row.id, "waiting": row.status == RegistrationStatus.PENDING}


def ask_zoiko_to_open(db: Session, organization_id: int, actor, reason: str) -> dict:
    """Item 225: asks Zoiko to open the move to automatic tax for this organization. It opens nothing: a platform administrator
    makes the change and a second one confirms it, as before."""
    from app.core import rollout
    from app.modules.tax import tenant_migration

    return rollout.ask(db, actor, tenant_migration.FLAG, organization_id, reason)


def request_sale_types(db: Session, organization_id: int, actor_id: int, country: str, *, seller_entity_id: int,
                       sale_types: List[str], effective_from: date) -> dict:
    """Step 4. One request per sale type; a sale type that already has a live request (waiting or approved) is left
    alone. Each row gets its own result, so one failure does not stop the rest."""
    from app.modules.tax.tenant_tax_service import TenantTaxService

    country = _supported(country)
    cfg = COUNTRIES[country]
    e = _entity(db, organization_id, seller_entity_id)
    j, t = _refs(db, country)
    offered = {s["key"] for s in cfg["sale_types"]}
    if not sale_types:
        raise BadRequestException("Choose at least one kind of sale.")
    reg = _registration(db, organization_id, e.id, j, t) if (j and t) else None
    if reg is None:
        raise BadRequestException(f"Record the company's {cfg['number_label']} first (step 3).")
    acts = _activations(db, organization_id, e.id, j, t)
    service = TenantTaxService(db)
    results = []
    for key in dict.fromkeys(s.upper() for s in sale_types):
        label = next((s["label"] for s in cfg["sale_types"] if s["key"] == key), key)
        if key not in offered:
            goods = key in {c.name for c in _GOODS}
            results.append({"sale_type": key, "label": label, "result": "refused",
                            "message": "Goods are not covered yet: invoices for goods stay held." if goods
                            else "This kind of sale is not offered for this country."})
            continue
        current = acts.get(key)
        if current is not None and current.status in _LIVE_ACT:
            results.append({"sale_type": key, "label": label, "result": "exists", "activation_id": current.id})
            continue
        try:
            row = service.propose_activation(organization_id, actor_id, seller_entity_id=e.id, jurisdiction_id=j.id,
                                             tax_type_id=t.id, transaction_class=TransactionClass[key],
                                             mode=TaxOperatingMode.NATIVE_RULEPACK_APPROVED,
                                             effective_from=effective_from, registration_id=reg.id)
            results.append({"sale_type": key, "label": label, "result": "created", "activation_id": row.id,
                            "state": _ACT_WORD.get(row.status)})
        except Exception as exc:          # per-row result; the others still go ahead
            db.rollback()
            results.append({"sale_type": key, "label": label, "result": "error",
                            "message": getattr(exc, "message", None) or getattr(exc, "detail", None) or str(exc)})
    return {"items": results}


# ── D4: products and customers in bulk (at most BULK_LIMIT rows, one result per row) ─────────────────────────────────

def _limit(items: list) -> None:
    if not items:
        raise BadRequestException("Nothing was sent.")
    if len(items) > BULK_LIMIT:
        raise BadRequestException(f"Send at most {BULK_LIMIT} rows at a time.")


def published_tax_codes(db: Session) -> List[dict]:
    """The codes a person may choose from: the currently published set only. Nothing is suggested or guessed."""
    from app.modules.tax.policy_service import active_code_set

    cs = active_code_set(db)
    if cs is None:
        return []
    return [{"tax_code_id": c.id, "code": c.code, "name": c.name,
             "supply_category": getattr(c.supply_category, "name", str(c.supply_category))}
            for c in sorted(cs.codes, key=lambda c: c.code)]


def bulk_propose_products(db: Session, organization_id: int, actor_id: int, items: List[dict], *,
                          reason: str = "Chosen in Set up a country", notify: bool = True) -> dict:
    """Each row is a person's choice of tax code for a product. A product that already has an approved code or a
    waiting proposal is left alone. The Finance Approver still approves each one."""
    from app.modules.tax.classification_service import ClassificationService
    from app.modules.tax.models import ProductTaxClassification as PTC

    _limit(items)
    svc = ClassificationService(db)
    out = []
    for item in items:
        pid, code_id = item.get("product_id"), item.get("tax_code_id")
        if not pid or not code_id:
            out.append({"product_id": pid, "result": "error", "message": "Choose a tax code for this product."})
            continue
        live = db.query(PTC).filter(PTC.organization_id == organization_id, PTC.product_id == pid,
                                    PTC.status.in_(_LIVE_ACT)).first()
        sac = str(item.get("hsn_sac_code") or "").strip() or None
        # India: an approved code without a SAC is asked for again, with the SAC. Anything else that is live is left alone.
        adds_sac = live is not None and sac and not db.query(PTC.id).filter(
            PTC.organization_id == organization_id, PTC.product_id == pid,
            (PTC.status == TenantApprovalStatus.PROPOSED) | ((PTC.status == TenantApprovalStatus.APPROVED) & PTC.hsn_sac_code.isnot(None))).first()
        if live is not None and not adds_sac:
            out.append({"product_id": pid, "result": "exists", "proposal_id": live.id,
                        "state": "approved" if live.status == TenantApprovalStatus.APPROVED else "waiting"})
            continue
        try:
            row = svc.propose(organization_id, actor_id, product_id=pid, tax_code_id=code_id,
                              reason=reason, notify=notify, **({"hsn_sac_code": sac} if sac else {}))
            out.append({"product_id": pid, "result": "created", "proposal_id": row.id})
        except Exception as exc:
            db.rollback()
            out.append({"product_id": pid, "result": "error", "message": _message(exc)})
    return {"items": out}


def bulk_confirm_addresses(db: Session, organization_id: int, actor_id: int, items: List[dict]) -> dict:
    """Each row is a person confirming a customer's tax address (country required). Recorded as the BILLING address
    the person entered; never filled in from the free-text address without them. A missing UK region is a warning."""
    from app.modules.tax.buyer_evidence_service import BuyerEvidenceService
    from app.modules.tax.enums import AddressRole

    _limit(items)
    svc = BuyerEvidenceService(db)
    out = []
    for item in items:
        cid = item.get("customer_id")
        country = (item.get("country_code") or "").strip().upper()
        if not cid or not country:
            out.append({"customer_id": cid, "result": "error", "message": "Choose the customer's country."})
            continue
        try:
            row = svc.record_address(organization_id, actor_id, cid, role=AddressRole.BILLING, country_code=country,
                                     subdivision_code=item.get("subdivision_code") or None,
                                     postal_code=item.get("postal_code") or None, city=item.get("city") or None,
                                     line1=item.get("line1") or None)
            warnings = []
            if country == "GB" and not row.subdivision_code:
                warnings.append("No UK region (England, Scotland, Wales or Northern Ireland). VAT is still worked "
                                "out; add it when you can.")
            if country == "IN" and not row.subdivision_code:
                warnings.append("No State. The State decides which GST applies, so invoices for this customer are held until you add it.")
            if country == "AU":
                from app.modules.tax.rule_packs.au_gst_v3 import AuGstDomesticServicesV3 as Pack

                if Pack.is_external_territory({"city": row.city, "postal_code": row.postal_code}):
                    warnings.append("This address looks like an Australian external territory, which is outside the area "
                                    "GST applies to. Invoices for this customer are held for review.")
            out.append({"customer_id": cid, "result": "created", "address_id": row.id, "warnings": warnings})
        except Exception as exc:
            db.rollback()
            out.append({"customer_id": cid, "result": "error", "message": _message(exc)})
    return {"items": out}


def _message(exc: Exception) -> str:
    return getattr(exc, "message", None) or getattr(exc, "detail", None) or str(exc) or type(exc).__name__


# ── D5: Zoiko's side. A read-only checklist for the Super Admin before a country is switched on ───────────────────────

LAUNCH = {
    "GB": {"sources": ("UK-01", "S11", "UK-04", "UK-06"), "pack_version": "3", "pilot_country": "UK"},
    "AU": {"sources": ("S16", "AU-05", "AU-06", "AU-10"), "pack_version": "3", "pilot_country": "AU"},
}


def _row(key, label, done, owner, link, detail=None):
    return {"key": key, "label": label, "done": bool(done), "owner": owner, "link": link, "detail": detail}


def country_launch(db: Session, country: str) -> Optional[dict]:
    """What is done and not done before the country can be switched on. It approves nothing and shows no tenant tax
    numbers or customer data: only counts, states and organization names of named pilot tenants."""
    from app.config import settings
    from app.modules.auth import mfa_switch
    from app.modules.tax import certification_enforcement as cert
    from app.modules.tax.certification_models import CapabilityFlag
    from app.modules.tax.policy_models import TaxRulePackVersion
    from app.modules.tax.policy_service import active_code_set, source_dependency_status

    country = (country or "").upper()
    if country in ("UK",):
        country = "GB"
    if country not in LAUNCH or country not in COUNTRIES:
        return None
    plan, cfg = LAUNCH[country], COUNTRIES[country]
    missing = platform_missing(db, country)
    rows = []
    sources = [source_dependency_status(db, ref) for ref in plan["sources"]]
    rows.append(_row("sources", "Sources " + ", ".join(plan["sources"]) + " approved", all(s["approved"] for s in sources),
                     "Tax Reviewer", "/super-admin/tax/sources",
                     "; ".join(f"{s['handoff_ref']}: {s['reason']}" for s in sources if not s["approved"]) or None))
    rows.append(_row("rates", f"{cfg['name']} rates active", not any("rates" in m for m in missing), "Tax Publisher",
                     "/super-admin/tax/rates"))
    pack = db.query(TaxRulePackVersion).filter(TaxRulePackVersion.code == cfg["rule_pack"],
                                               TaxRulePackVersion.version == plan["pack_version"],
                                               TaxRulePackVersion.status == PlatformVersionStatus.ACTIVE).first()
    rows.append(_row("rule_pack", f"Rule pack {cfg['rule_pack']} version {plan['pack_version']} active", pack is not None,
                     "Tax Publisher", "/super-admin/tax/rule-packs"))
    rows.append(_row("tax_codes", "Tax codes published", active_code_set(db) is not None, "Tax Publisher",
                     "/super-admin/tax/tax-codes"))
    closed = [m for m in missing if "sale types" in m]
    rows.append(_row("market", "Market open for the four sale types", not closed, "Tax Publisher",
                     "/super-admin/tax/availability", closed[0] if closed else None))
    modes = {f.name: cert.get_mode(db, f) for f in (CapabilityFlag.TAX_NATIVE, CapabilityFlag.PAYMENTS)}
    enforcing = [n for n, md in modes.items() if md == "enforce"]
    rows.append(_row("certification", "Certification checks that could block issuing", not enforcing, "Release Manager",
                     "/super-admin/certification-modes",
                     ("Set to block: " + ", ".join(enforcing) + ". Issuing needs a certified scope for these.") if enforcing
                     else "Audit only: nothing is blocked by certification today."))
    mfa_on = mfa_switch.tenant_mfa_enabled() and mfa_switch.staff_mfa_required()
    rows.append(_row("mfa", "MFA switched on for approvers", mfa_on, "Operations", "/super-admin/governance/configuration"))
    stripe = bool((settings.STRIPE_CONNECT_CLIENT_ID or "").strip()) and bool((settings.STRIPE_WEBHOOK_CONNECT_SECRET or "").strip())
    rows.append(_row("stripe_connect", "Stripe Connect configured", stripe, "Operations", "/super-admin/launch-readiness",
                     "yes" if stripe else "no"))
    from app.modules.tax import pilot_service

    pilots = []
    for scope in pilot_service._pilot_scopes(db, plan["pilot_country"]):
        for p in pilot_service.list_pilot_tenants(db, scope.id):
            pilots.append({"organization_id": p.get("organization_id"), "organization": _org_name(db, p.get("organization_id")),
                           "status": p.get("status"), "progress": _org_progress(db, p.get("organization_id"), country)})
    rows.append(_row("pilots", "Pilot organizations", any(p["status"] == "ACTIVE" for p in pilots), "Tax Lead + Release Manager",
                     "/super-admin/pilot-readiness", f"{len(pilots)} named"))
    return {"country": country, "name": cfg["name"], "rows": rows, "pilots": pilots,
            "notice": "Information only. This list approves nothing and switches nothing on."}


def _org_progress(db: Session, organization_id: Optional[int], country: str) -> Optional[dict]:
    """Counts only: companies in the country, how many are on governed tax, approved sale types."""
    if not organization_id:
        return None
    from app.modules.tax.models import EntityTaxActivation as Act, SellerLegalEntity as E

    ents = db.query(E).filter(E.organization_id == organization_id, E.country_code == country).all()
    j, t = _refs(db, country)
    approved = 0
    if j is not None and t is not None and ents:
        approved = db.query(Act).filter(Act.organization_id == organization_id, Act.jurisdiction_id == j.id,
                                        Act.tax_type_id == t.id, Act.status == TenantApprovalStatus.APPROVED,
                                        Act.seller_entity_id.in_([e.id for e in ents])).count()
    return {"companies": len(ents), "governed": sum(1 for e in ents if e.tax_regime.name == "GOVERNED"),
            "approved_sale_types": approved}


def _org_name(db: Session, organization_id: Optional[int]) -> Optional[str]:
    from app.modules.organizations.models import Organization

    org = db.get(Organization, organization_id) if organization_id else None
    return (org.display_name or org.organization_name) if org is not None else None
