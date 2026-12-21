"""Tax Pricing: product / category -> tax rate mappings, and "which rate does
each product get". The same lookup order as services/line_tax.py uses when
Auto-calculate tax fills in a line's rate."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException


def _active_rate(db: Session, organization_id: int, rate_id: Optional[int], on: Optional[date] = None):
    """The TaxRate when it is this org's, active and effective today."""
    from app.modules.billing.models import TaxRate

    if not rate_id:
        return None
    on = on or date.today()
    return db.query(TaxRate).filter(
        TaxRate.id == rate_id, TaxRate.organization_id == organization_id,
        TaxRate.is_active == True,  # noqa: E712
        TaxRate.effective_from <= on, or_(TaxRate.effective_to.is_(None), TaxRate.effective_to >= on),
    ).first()


def mapped_rate_for_product(db: Session, organization_id: int, product) -> Optional[Dict[str, Any]]:
    """The mapped rate for a product: its own mapping, else its category's."""
    from app.modules.billing.models import TaxRateMapping

    if product is None:
        return None
    candidates = [("product mapping", TaxRateMapping.product_id == product.id)]
    if getattr(product, "category_id", None):
        candidates.append(("category mapping", TaxRateMapping.category_id == product.category_id))
    for source, cond in candidates:
        row = db.query(TaxRateMapping).filter(TaxRateMapping.organization_id == organization_id, cond).first()
        rate = _active_rate(db, organization_id, row.tax_rate_id) if row else None
        if rate is not None:
            return {"rate": rate, "source": source}
    return None


def set_mapping(db: Session, organization_id: int, created_by: Optional[int], *,
                product_id: Optional[int] = None, category_id: Optional[int] = None,
                tax_rate_id: Optional[int] = None) -> Optional[Any]:
    """Map a product (or category) to a tax rate; tax_rate_id=None removes the mapping."""
    from app.modules.billing.models import Product, ProductCategory, TaxRate, TaxRateMapping

    if bool(product_id) == bool(category_id):
        raise BadRequestException("Choose either a product or a category.")
    if product_id:
        if not db.query(Product.id).filter(Product.id == product_id, Product.organization_id == organization_id).first():
            raise NotFoundException("Product", product_id)
        cond = TaxRateMapping.product_id == product_id
    else:
        if not db.query(ProductCategory.id).filter(ProductCategory.id == category_id,
                                                   ProductCategory.organization_id == organization_id).first():
            raise NotFoundException("ProductCategory", category_id)
        cond = TaxRateMapping.category_id == category_id
    existing = db.query(TaxRateMapping).filter(TaxRateMapping.organization_id == organization_id, cond).first()
    if tax_rate_id is None:
        if existing:
            db.delete(existing)
            db.commit()
        return None
    if not db.query(TaxRate.id).filter(TaxRate.id == tax_rate_id, TaxRate.organization_id == organization_id).first():
        raise NotFoundException("TaxRate", tax_rate_id)
    if existing:
        existing.tax_rate_id = tax_rate_id
        row = existing
    else:
        row = TaxRateMapping(organization_id=organization_id, product_id=product_id, category_id=category_id,
                             tax_rate_id=tax_rate_id, created_by=created_by)
        db.add(row)
    db.commit()
    db.refresh(row)
    return row


def effective_rates(db: Session, organization_id: int, search: Optional[str] = None,
                    page: int = 1, per_page: int = 50) -> Dict[str, Any]:
    """Every product with the tax rate a new line for it would get, and why."""
    from app.modules.billing.models import Product
    from app.modules.billing.services.line_tax import default_line_tax

    q = db.query(Product).filter(Product.organization_id == organization_id, Product.is_active == True)  # noqa: E712
    if search:
        like = f"%{search.strip()}%"
        q = q.filter(or_(Product.name.ilike(like), Product.code.ilike(like)))
    total = q.count()
    products = q.order_by(Product.name).offset((page - 1) * per_page).limit(per_page).all()
    resolved_by_product = _resolve_page(db, organization_id, products)
    items: List[Dict[str, Any]] = []
    for p in products:
        resolved = resolved_by_product[p.id]
        items.append({
            "product_id": p.id, "name": p.name, "code": p.code, "category_id": p.category_id,
            "currency": p.currency,
            "tax_percentage": float(Decimal(str(resolved["tax_percentage"]))),
            "tax_rate_id": resolved["tax_rate_id"],
            "source": resolved["source"],   # product | product_mapping | category_mapping | org_default | none
        })
    return {"items": items, "total": total, "page": page, "per_page": per_page}



def _resolve_page(db: Session, organization_id: int, products) -> Dict[int, Dict[str, Any]]:
    """default_line_tax() for a whole page of products in a fixed number of
    queries. Calling it per product ran four queries each (up to 200 for one
    page); the lookup order is unchanged: the product's own rate, its product
    mapping, its category mapping, the org default for its currency, none."""
    from app.modules.billing.models import TaxRate, TaxRateMapping
    from app.modules.billing.services.line_tax import _default_tax_rate

    product_ids = [p.id for p in products]
    category_ids = sorted({p.category_id for p in products if getattr(p, "category_id", None)})
    by_product: Dict[int, Any] = {}
    by_category: Dict[int, Any] = {}
    if product_ids:
        conds = [TaxRateMapping.product_id.in_(product_ids)]
        if category_ids:
            conds.append(TaxRateMapping.category_id.in_(category_ids))
        for m in db.query(TaxRateMapping).filter(
                TaxRateMapping.organization_id == organization_id, or_(*conds)).order_by(TaxRateMapping.id).all():
            if m.product_id is not None and m.product_id in product_ids:
                by_product.setdefault(m.product_id, m)
            if m.category_id is not None and m.category_id in category_ids:
                by_category.setdefault(m.category_id, m)
    rate_ids = {m.tax_rate_id for m in list(by_product.values()) + list(by_category.values()) if m.tax_rate_id}
    active: Dict[int, Any] = {}
    if rate_ids:
        on = date.today()
        for r in db.query(TaxRate).filter(
                TaxRate.id.in_(rate_ids), TaxRate.organization_id == organization_id,
                TaxRate.is_active == True,  # noqa: E712
                TaxRate.effective_from <= on, or_(TaxRate.effective_to.is_(None), TaxRate.effective_to >= on)).all():
            active[r.id] = r
    defaults: Dict[str, Any] = {}

    out: Dict[int, Dict[str, Any]] = {}
    for p in products:
        if Decimal(str(p.tax_percentage or 0)) > 0:
            out[p.id] = {"tax_percentage": Decimal(str(p.tax_percentage)), "tax_rate_id": None, "source": "product"}
            continue
        hit = None
        m = by_product.get(p.id)
        if m is not None and active.get(m.tax_rate_id) is not None:
            hit = (active[m.tax_rate_id], "product_mapping")
        if hit is None and getattr(p, "category_id", None):
            m = by_category.get(p.category_id)
            if m is not None and active.get(m.tax_rate_id) is not None:
                hit = (active[m.tax_rate_id], "category_mapping")
        if hit is not None:
            out[p.id] = {"tax_percentage": Decimal(str(hit[0].rate)), "tax_rate_id": hit[0].id, "source": hit[1]}
            continue
        key = (p.currency or "").upper()
        if key not in defaults:
            defaults[key] = _default_tax_rate(db, organization_id, p.currency)
        rate = defaults[key]
        out[p.id] = ({"tax_percentage": Decimal(str(rate.rate)), "tax_rate_id": rate.id, "source": "org_default"}
                     if rate is not None else {"tax_percentage": Decimal("0"), "tax_rate_id": None, "source": "none"})
    return out

def list_mappings(db: Session, organization_id: int) -> List[Dict[str, Any]]:
    from app.modules.billing.models import TaxRate, TaxRateMapping

    rows = db.query(TaxRateMapping, TaxRate).join(TaxRate, TaxRate.id == TaxRateMapping.tax_rate_id).filter(
        TaxRateMapping.organization_id == organization_id).all()
    return [{"id": m.id, "product_id": m.product_id, "category_id": m.category_id, "tax_rate_id": m.tax_rate_id,
             "tax_rate_name": r.name, "rate": float(r.rate)} for m, r in rows]
