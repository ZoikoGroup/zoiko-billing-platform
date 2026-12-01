"""Default tax for a quote / invoice line, and whether the org has any.

Rule (quotes and invoices alike):
- Tax is decided on the quote, so the customer sees the tax-inclusive total
  before accepting; conversion carries each line's rate onto the invoice and
  finalization recalculates from those rates. Payments never compute tax.
- A line that arrives with no tax_percentage gets: the product's own tax
  rate if it has one, else the organization's default TaxRate for the
  document currency (active and effective today), else nothing.
- An explicit rate on the line (including 0 for an exempt line) always wins.
- When the org has no default rate at all, tax_readiness() says so, and the
  quote / invoice forms show "No tax rate applied -- configure tax settings"
  instead of a silent 0.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Dict, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session


def _default_tax_rate(db: Session, organization_id: int, currency: Optional[str], on: Optional[date] = None):
    from app.modules.billing.models import TaxRate

    on = on or date.today()
    # Invoicing Settings "Default Tax Rate" (default_tax_rate_id) wins when it
    # points at an active, effective rate of this org; otherwise the rate
    # flagged is_default on the Tax Rates page.
    from app.modules.billing.models import BillingConfiguration

    chosen_id = db.query(BillingConfiguration.default_tax_rate_id).filter(
        BillingConfiguration.organization_id == organization_id,
    ).scalar()
    if chosen_id:
        chosen = db.query(TaxRate).filter(
            TaxRate.id == chosen_id,
            TaxRate.organization_id == organization_id,
            TaxRate.is_active == True,  # noqa: E712
            TaxRate.effective_from <= on,
            or_(TaxRate.effective_to.is_(None), TaxRate.effective_to >= on),
        ).first()
        if chosen is not None:
            return chosen
    q = db.query(TaxRate).filter(
        TaxRate.organization_id == organization_id,
        TaxRate.is_active == True,  # noqa: E712
        TaxRate.is_default == True,  # noqa: E712
        TaxRate.effective_from <= on,
        or_(TaxRate.effective_to.is_(None), TaxRate.effective_to >= on),
    )
    rows = q.order_by(TaxRate.priority.desc(), TaxRate.id).all()
    if not rows:
        return None
    cur = (currency or "").upper()
    for row in rows:  # a default for this currency first, then a currency-less one
        if (row.currency_code or "").upper() == cur and cur:
            return row
    for row in rows:
        if not row.currency_code:
            return row
    return None


def default_line_tax(
    db: Session, organization_id: int, product_id: Optional[int], currency: Optional[str],
) -> Dict[str, Any]:
    """{"tax_percentage": Decimal, "tax_rate_id": int|None, "source": "product"|"org_default"|"none"}"""
    if product_id:
        from app.modules.billing.models import Product

        product = db.query(Product).filter(Product.id == product_id, Product.organization_id == organization_id).first()
        if product is not None and Decimal(str(product.tax_percentage or 0)) > 0:
            return {"tax_percentage": Decimal(str(product.tax_percentage)), "tax_rate_id": None, "source": "product"}
        # Tax Pricing: the rate mapped to the product, else to its category.
        from app.modules.billing.services.tax_mapping_service import mapped_rate_for_product

        mapped = mapped_rate_for_product(db, organization_id, product)
        if mapped is not None:
            rate = mapped["rate"]
            return {"tax_percentage": Decimal(str(rate.rate)), "tax_rate_id": rate.id,
                    "source": mapped["source"].replace(" ", "_")}
    rate = _default_tax_rate(db, organization_id, currency)
    if rate is not None:
        return {"tax_percentage": Decimal(str(rate.rate)), "tax_rate_id": rate.id, "source": "org_default"}
    return {"tax_percentage": Decimal("0"), "tax_rate_id": None, "source": "none"}


def apply_default_line_tax(db: Session, organization_id: int, data: Dict[str, Any], currency: Optional[str]) -> None:
    """Fill tax_percentage / tax_rate_id on a line payload that has none."""
    from app.modules.billing.services.document_prefs import get_document_prefs

    prefs = get_document_prefs(db, organization_id)
    # Tax tab "Tax inclusive by default" / "Exclusive or Inclusive": the method
    # for a new line that does not say (an explicit value on the line wins).
    if prefs.applied and "is_tax_inclusive" not in data:
        data["is_tax_inclusive"] = prefs.tax_inclusive_default
    if data.get("tax_percentage") not in (None, ""):
        return
    if prefs.applied and not prefs.auto_tax:
        # "Auto-calculate tax" is off: the rate is entered by hand (0 until then).
        data["tax_percentage"] = Decimal("0")
        return
    resolved = default_line_tax(db, organization_id, data.get("product_id"), currency)
    data["tax_percentage"] = resolved["tax_percentage"]
    if resolved["tax_rate_id"] and not data.get("tax_rate_id"):
        data["tax_rate_id"] = resolved["tax_rate_id"]


def tax_readiness(db: Session, organization_id: int, currency: Optional[str] = None) -> Dict[str, Any]:
    """Whether new quote / invoice lines can get a tax rate by default."""
    rate = _default_tax_rate(db, organization_id, currency)
    if rate is None:
        return {
            "configured": False,
            "default_rate": None,
            "default_tax_rate_id": None,
            "message": "No tax rate applied -- configure tax settings (add a default tax rate) "
                       "or set a tax rate on each product.",
        }
    return {
        "configured": True,
        "default_rate": float(rate.rate),
        "default_tax_rate_id": rate.id,
        "default_tax_name": rate.name,
        "message": None,
    }
