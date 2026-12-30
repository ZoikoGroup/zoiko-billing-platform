"""Copy the setup of one organization to another, for group companies (item 335, 31 Dec 2026). Zoiko staff only.

Only what is named in the lists below is read or written: products with their prices and plans, categories, price settings, invoice
wording and template choices. Every column is listed by hand, so a new column is never copied by accident. Nothing in the target is
overwritten except the listed settings, and the preview names those first. Copied products get a *request* for the same tax code; the
target's own Finance Approver decides. A typed tax rate, the seller company, the picture and the logo are never copied."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException, NotFoundException

CATEGORY = ("name", "code", "description", "sort_order", "icon", "color", "is_active")
PRODUCT = ("name", "code", "description", "product_type", "unit_label", "currency", "default_price", "cost_price", "tax_inclusive",
           "is_subscribable", "is_usage_billable", "is_active", "brand", "billing_frequency", "default_discount", "invoice_description",
           "original_price")
PRODUCT_PLAN = ("name", "billing_period", "billing_cycle_count", "pricing_model", "unit_price", "currency", "flat_fee", "setup_fee",
                "min_quantity", "max_quantity", "trial_days", "is_active", "effective_from", "effective_to")
TIER = ("from_quantity", "to_quantity", "unit_price", "flat_fee")
SUBSCRIPTION_PLAN = ("plan_code", "plan_name", "description", "category", "billing_period", "billing_cycles", "pricing_model",
                     "unit_price", "setup_fee", "trial_days", "is_public", "sort_order", "is_active")
CURRENCY = {"base_currency": "Base currency", "default_currency": "Default currency"}
PRICE = {**CURRENCY, "supported_currencies": "Currencies you can use", "currency_precision": "Decimals in amounts",
         "currency_symbol_position": "Currency symbol position", "is_tax_inclusive_default": "Prices are entered including tax",
         "tax_calculation_method": "Prices with or without tax"}
WORDING = {"invoice_footer": "Invoice footer", "invoice_terms": "Invoice payment terms text", "invoice_notes": "Invoice notes",
           "invoice_terms_and_conditions": "Invoice terms and conditions", "quote_terms_and_conditions": "Quote terms and conditions"}
TEMPLATE = {"invoice_template": "Invoice template", "invoice_pdf_template": "Invoice PDF template", "show_tax_breakdown": "Show the tax breakdown",
            "show_discount": "Show discounts", "show_shipping": "Show shipping", "show_tax_on_invoice": "Show tax on invoices"}
SETTINGS = {**PRICE, **WORDING, **TEMPLATE}
NAMES_SOURCE = "names the source organization, its contact details or a long number such as a tax or bank number"


def _flat(v):
    return getattr(v, "value", v)


def _plain(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _own_words(db: Session, org, config) -> tuple[set, set]:
    """({tax and registration numbers}, {names and contact details}) of the source, to recognise them inside free text."""
    from app.modules.tax.models import EntityTaxRegistration as R, SellerLegalEntity as E

    entities = db.query(E).filter(E.organization_id == org.id).all()
    numbers = [org.tax_no, org.registration_number, *(getattr(config, f, None) for f in (
        "gst_number", "vat_number", "pan_number", "tin_number", "tax_number", "business_registration_number"))]
    numbers += [n for e in entities for n in (e.primary_tax_id, e.registration_number)]
    numbers += [n for (n,) in db.query(R.registration_number).filter(R.organization_id == org.id)]
    names = [org.organization_name, org.display_name, org.legal_name, org.email, org.phone, org.website,
             *(getattr(config, f, None) for f in ("company_name", "billing_email", "billing_phone", "support_email", "website"))]
    names += [n for e in entities for n in (e.legal_name, e.display_name, e.contact_email, e.contact_phone)]
    names = [re.sub(r"^\s*https?://(www\.)?", "", str(n or "")) for n in names]
    return {p for p in map(_plain, numbers) if len(p) >= 5}, {p for p in map(_plain, names) if len(p) >= 4}


def _says(text, words: set) -> bool:
    plain = _plain(text)
    return any(w in plain for w in words)


def _org(db: Session, organization_id: int, *, lock: bool = False):
    from app.modules.organizations.models import Organization

    q = db.query(Organization).filter(Organization.id == organization_id)
    org = (q.with_for_update().populate_existing() if lock else q).first()
    if org is None:
        raise NotFoundException("Organization", "id")
    return org


def _codes(db: Session, organization_id: int) -> dict:
    """{product id: (code, HSN/SAC)}: the approved tax code of each product, or else the one that waits."""
    from app.modules.tax.enums import TenantApprovalStatus as S
    from app.modules.tax.models import ProductTaxClassification as C

    rows = db.query(C).filter(C.organization_id == organization_id, C.status.in_((S.APPROVED, S.PROPOSED))).order_by(C.id).all()
    return {c.product_id: (c.tax_code.code, c.hsn_sac_code) for c in sorted(rows, key=lambda c: c.status == S.APPROVED)}


def _settings(db: Session, source, target) -> tuple[dict, list]:
    """({field: new value}, [what stays behind and why]). Nothing is written, not even a missing settings row."""
    from app.modules.billing.models import BillingConfiguration as B, Invoice
    from app.modules.billing.services.document_prefs import DOCUMENT_PREF_FIELDS

    a, b = (db.query(B).filter(B.organization_id == o.id).first() for o in (source, target))
    if a is None:
        return {}, []
    numbers, names = _own_words(db, source, a)
    out, held = {}, []
    invoiced = db.query(Invoice.id).filter(Invoice.organization_id == target.id).first() is not None
    for field, label in SETTINGS.items():
        if field in DOCUMENT_PREF_FIELDS and not a.document_prefs_applied:
            continue                                                    # stored, but the source's own invoices don't use it
        new, old = _flat(getattr(a, field)), _flat(getattr(b, field)) if b is not None else None
        if field == "supported_currencies":
            new = [*(old or []), *(c for c in new or [] if c not in (old or []))]       # added to, so none the target uses is lost
        if new is None or new == "" or new == old:
            continue
        if field in WORDING and (_says(new, numbers | names) or re.search(r"(?:\d[\s.\-/]*){8,}", new)):
            held.append({"label": label, "why": f"The text {NAMES_SOURCE}. Write this one for the target organization."})
        elif field in CURRENCY and invoiced:
            held.append({"label": label, "why": "The target organization already has invoices, so its currency stays."})
        else:
            out[field] = new
    return out, held


def _work(db: Session, source, target) -> dict:
    """What a copy would do now. Read by the preview and, again, by the copy itself."""
    from app.modules.billing.models import PricingPlan, Product, ProductCategory, SubscriptionPlan
    from app.modules.tax.country_setup import published_tax_codes

    def of(model, org, *order):
        return db.query(model).filter(model.organization_id == org.id).order_by(*(order or (model.id,))).all()

    have = {c.code for c in of(ProductCategory, target)}
    categories = of(ProductCategory, source)
    mine = of(Product, target)
    codes, names = {p.code.lower() for p in mine}, {p.name.strip().lower() for p in mine if p.deleted_at is None}
    products = [p for p in of(Product, source) if p.deleted_at is None]
    new = [p for p in products if p.code.lower() not in codes and p.name.strip().lower() not in names]
    ids = {p.id for p in new}
    plan_codes = {p.plan_code.lower() for p in of(SubscriptionPlan, target)}
    plans = of(SubscriptionPlan, source)
    published = {c["code"]: c["tax_code_id"] for c in published_tax_codes(db)}
    tax = {pid: said for pid, said in _codes(db, source.id).items() if pid in ids}
    settings, held = _settings(db, source, target)
    return {"categories": [c for c in categories if c.code not in have], "categories_there": sum(1 for c in categories if c.code in have),
            "products": new, "products_there": len(products) - len(new),
            "product_plans": [p for p in of(PricingPlan, source) if p.product_id in ids],
            "plans": [p for p in plans if p.plan_code.lower() not in plan_codes],
            "plans_there": sum(1 for p in plans if p.plan_code.lower() in plan_codes),
            "tax": {pid: (published[code], hsn) for pid, (code, hsn) in tax.items() if code in published},
            "tax_missing": len(ids) - sum(1 for code, _ in tax.values() if code in published), "typed_rates": sum(1 for p in new if p.tax_percentage),
            "settings": settings, "held": held}


def _mark(work: dict) -> str:
    """Changes when what would be copied changes, so a person never confirms something other than what they saw."""
    said = {k: [(r.id, str(r.updated_at)) for r in work[k]] for k in ("categories", "products", "product_plans", "plans")}
    said.update(tax=sorted(work["tax"].items()), settings=sorted(work["settings"].items()), held=[h["label"] for h in work["held"]])
    return hashlib.sha256(json.dumps(said, default=str, sort_keys=True).encode()).hexdigest()[:32]


def _counts(work: dict) -> dict:
    return {"categories": len(work["categories"]), "products": len(work["products"]), "product_plans": len(work["product_plans"]),
            "subscription_plans": len(work["plans"]), "tax_code_requests": len(work["tax"]), "settings": len(work["settings"])}


def _pair(db: Session, source_id: int, target_id: int, *, lock: bool = False):
    if source_id == target_id:
        raise BadRequestException("Choose two different organizations.")
    return _org(db, source_id), _org(db, target_id, lock=lock)


def preview(db: Session, source_id: int, target_id: int) -> dict:
    """Counts and the names of settings only: no product, price or wording of either organization is shown to staff."""
    source, target = _pair(db, source_id, target_id)
    work = _work(db, source, target)
    return {"source": {"id": source.id, "name": source.organization_name}, "target": {"id": target.id, "name": target.organization_name},
            "counts": _counts(work), "already_there": {"categories": work["categories_there"], "products": work["products_there"], "subscription_plans": work["plans_there"]},
            "without_tax_code": work["tax_missing"], "typed_rates": work["typed_rates"],
            "settings": [SETTINGS[f] for f in work["settings"]], "held": work["held"], "mark": _mark(work)}


def _take(row, columns, words: Optional[set] = None) -> dict:
    """The listed columns only. A free text that holds one of the source's tax numbers stays behind."""
    out = {c: getattr(row, c) for c in columns}
    for c in ("description", "invoice_description"):
        if words and out.get(c) and _says(out[c], words):
            out[c] = None
    return out


def copy(db: Session, actor_id: int, source_id: int, target_id: int, *, reason: str, mark: str) -> dict:
    """All or nothing. The rows are added first and the settings service's own commit saves everything together."""
    from app.modules.billing.models import (BillingAuditAction, BillingConfiguration, PlanTier, PricingPlan, Product, ProductCategory,
                                            SubscriptionPlan)
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.billing.services.settings_service import BillingConfigurationService
    from app.modules.super_admin.audit_service import PlatformAuditService
    from app.modules.super_admin.models import PlatformAuditAction
    from app.modules.tax import product_tax_codes
    from app.modules.tax.classification_service import ClassificationService

    reason = (reason or "").strip()
    if len(reason) < 10:
        raise BadRequestException("Say why you copy this setup, in at least 10 characters.")
    if not target_is_open(_org(db, target_id)):
        raise BadRequestException("The target organization is deactivated. Reactivate it first.")
    settings_service = BillingConfigurationService(db)
    source, target = _pair(db, source_id, target_id, lock=True)
    work = _work(db, source, target)
    same = _mark(work) == mark
    if same and db.query(BillingConfiguration.id).filter(BillingConfiguration.organization_id == target_id).first() is None:
        settings_service.get_configuration(target_id)                   # a new organization has no settings row yet; this commits, so look again
        source, target = _pair(db, source_id, target_id, lock=True)
        before, work = work, _work(db, source, target)
        same = _mark({**work, "settings": before["settings"], "held": before["held"]}) == mark
    if not same:
        db.rollback()
        raise ConflictException("Something changed since the preview. Look at the new preview, then copy again.", error_code="SETUP_COPY_CHANGED")
    counts = _counts(work)
    if not any(counts.values()):
        db.rollback()
        raise BadRequestException("There is nothing to copy: the target organization already has all of it.")
    try:
        numbers, _ = _own_words(db, source, db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == source.id).first())
        base = {"organization_id": target.id, "created_by": actor_id, "updated_by": actor_id}
        place = {c.code: c.id for c in db.query(ProductCategory).filter(ProductCategory.organization_id == target.id)}
        old_code = {c.id: c.code for c in db.query(ProductCategory).filter(ProductCategory.organization_id == source.id)}
        made = {}
        for c in work["categories"]:
            made[c.code] = ProductCategory(**base, **_take(c, CATEGORY, numbers))
            db.add(made[c.code])
        db.flush()
        place.update({code: row.id for code, row in made.items()})
        for c in work["categories"]:
            made[c.code].parent_id = place.get(old_code.get(c.parent_id))
        products = {}
        for p in work["products"]:
            products[p.id] = Product(**base, **_take(p, PRODUCT, numbers), tax_percentage=0, category_id=place.get(old_code.get(p.category_id)))
            db.add(products[p.id])
        db.flush()
        for p in work["product_plans"]:
            row = PricingPlan(**base, product_id=products[p.product_id].id, **_take(p, PRODUCT_PLAN))
            db.add(row)
            db.flush()
            for t in p.tiers:
                if t.organization_id == source.id:
                    db.add(PlanTier(organization_id=target.id, pricing_plan_id=row.id, **_take(t, TIER)))
        for p in work["plans"]:
            db.add(SubscriptionPlan(**base, **_take(p, SUBSCRIPTION_PLAN, numbers)))
        db.flush()
        asked, refused, classify = [], 0, ClassificationService(db)
        for pid, (code_id, hsn) in work["tax"].items():
            try:
                asked.append(classify.propose(target.id, actor_id, product_id=products[pid].id, tax_code_id=code_id, hsn_sac_code=hsn,
                                              reason="Copied with the product. Check that it fits this organization.", notify=False, commit=False).id)
            except BadRequestException:
                refused += 1                                            # not valid for the target: the product arrives without a request
        counts["tax_code_requests"] = len(asked)
        product_tax_codes.send_batch(db, target.id, actor_id, asked, "Copied by Zoiko with the products")
        # The target's own history says what arrived, without naming the other organization.
        BillingAuditService(db).log_no_commit(target.id, actor_id, BillingAuditAction.CREATE, "SetupCopy", None, new_values={"added_by": "Zoiko", **counts})
        PlatformAuditService(db).log_no_commit(
            actor_id=actor_id, actor_role="super_admin", action=PlatformAuditAction.CREATE, entity_type="SetupCopy", entity_id=target.id,
            organization_id=target.id, reason=reason, new_values={**counts, "settings_changed": sorted(work["settings"])},
            metadata={"plane": "TENANT", "source": {"id": source.id, "name": source.organization_name},
                      "target": {"id": target.id, "name": target.organization_name}})
        if "base_currency" in work["settings"]:
            target.currency = work["settings"]["base_currency"]         # kept in step with the settings, as on the organization page
        if work["settings"]:
            settings_service.update_configuration(target.id, actor_id, **work["settings"])
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"counts": counts, "without_tax_code": work["tax_missing"] + refused, "held": work["held"], "target": {"id": target.id, "name": target.organization_name}}


def target_is_open(org) -> bool:
    return bool(org.is_active)
