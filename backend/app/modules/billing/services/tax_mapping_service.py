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
    items: List[Dict[str, Any]] = []
    for p in products:
        resolved = default_line_tax(db, organization_id, p.id, p.currency)
        items.append({
            "product_id": p.id, "name": p.name, "code": p.code, "category_id": p.category_id,
            "currency": p.currency,
            "tax_percentage": float(Decimal(str(resolved["tax_percentage"]))),
            "tax_rate_id": resolved["tax_rate_id"],
            "source": resolved["source"],   # product | product_mapping | category_mapping | org_default | none
        })
    return {"items": items, "total": total, "page": page, "per_page": per_page}


def list_mappings(db: Session, organization_id: int) -> List[Dict[str, Any]]:
    from app.modules.billing.models import TaxRate, TaxRateMapping

    rows = db.query(TaxRateMapping, TaxRate).join(TaxRate, TaxRate.id == TaxRateMapping.tax_rate_id).filter(
        TaxRateMapping.organization_id == organization_id).all()
    return [{"id": m.id, "product_id": m.product_id, "category_id": m.category_id, "tax_rate_id": m.tax_rate_id,
             "tax_rate_name": r.name, "rate": float(r.rate)} for m, r in rows]
