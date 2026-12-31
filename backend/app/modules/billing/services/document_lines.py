"""Line items and totals for customer-facing documents (invoice and quote
emails), formatted once here so templates only display values.

Every amount is formatted from the stored line / document columns. Nothing
is re-derived, so the email always shows what the billing engine computed.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from app.modules.billing.utils.currency_utils import format_amount, round_money


def _money(value, currency: str) -> str:
    # Billing Configuration currency precision when built inside
    # money_display(config) (utils/money_display.py); else 2 decimals.
    from app.modules.billing.utils.money_display import current_prefs, display_number

    if current_prefs()["precision"] is None:
        return format_amount(value or 0, currency)
    return display_number(value or 0, currency)


def _qty(q) -> str:
    if q is None:
        return ""
    q = Decimal(str(q))
    if q == q.to_integral_value():
        return str(int(q))
    return f"{q:.2f}".rstrip("0").rstrip(".")


def _pct(p) -> str:
    if p in (None, ""):
        return ""
    p = Decimal(str(p))
    if p == 0:
        return ""
    text = f"{p:.4f}".rstrip("0").rstrip(".")
    return f"{text}%"


def _with_pct(amount, pct, currency: str) -> str:
    """"10% (60.00)", "60.00", or "" when there is none."""
    amt = Decimal(str(amount or 0))
    pct_text = _pct(pct)
    if amt == 0 and not pct_text:
        return ""
    money = _money(amt, currency)
    return f"{pct_text} ({money})" if pct_text else money


def format_line_items(
    db: Session, organization_id: int, items: Iterable[Any], currency: str, total_attr: str = "total",
) -> List[Dict[str, str]]:
    """Display-ready rows for invoice / quote items.

    total_attr is the line-total column name: InvoiceItem.total or
    QuotationItem.total_amount.
    """
    from app.modules.billing.models import Product

    items = list(items or [])
    product_ids = {i.product_id for i in items if getattr(i, "product_id", None)}
    products = {}
    if product_ids:
        products = {
            p.id: p
            for p in db.query(Product).filter(
                Product.organization_id == organization_id, Product.id.in_(product_ids)
            ).all()
        }

    rows = []
    for item in items:
        product = products.get(getattr(item, "product_id", None))
        name = product.name if product else (item.description or "")
        rows.append({
            "name": name,
            "description": item.description or "",
            "sku": product.code if product else "",
            "quantity": _qty(item.quantity),
            "unit": (product.unit_label or "") if product else "",
            "unit_price": _money(item.unit_price, currency),
            "discount": _with_pct(item.discount_amount, item.discount_percentage, currency),
            "tax": _with_pct(item.tax_amount, item.tax_percentage, currency),
            "total_amount": _money(getattr(item, total_attr), currency),
        })
    return rows


def tax_layout_totals(db: Session, doc: Any, items: Iterable[Any], org_config: Any, currency: str) -> Dict[str, Any]:
    """Item 394: what a UK VAT or Australian GST invoice says in place of "Subtotal", from the same facts as its PDF.
    Empty for every other seller, whose email stays as it is."""
    from app.modules.billing.services import uk_vat_document as ukdoc

    items = list(items or [])
    uk = ukdoc.invoice_facts(db, doc, items, org_config)
    if uk is None:
        return {}
    return {"total_excluding_tax": _money(uk.total_excluding_vat, currency), "tax_label": uk.seller.terms.tax,
            "prices_include_tax": bool(items) and all(bool(i.is_tax_inclusive) for i in items)}


def format_document_totals(doc: Any, currency: str, paid_amount: Optional[Any] = None) -> Dict[str, str]:
    """Totals block for an invoice or quote. Empty discount fields when the
    document has no discount, so the template can omit the row."""
    from app.modules.billing.utils.money_display import current_prefs

    show = current_prefs()  # Invoicing -> Show discount / tax breakdown / shipping
    discount = Decimal(str(getattr(doc, "discount_amount", 0) or 0)) if show["show_discount"] else Decimal("0")
    shipping = Decimal(str(getattr(doc, "shipping_amount", 0) or 0)) if show["show_shipping"] else Decimal("0")
    totals = {
        "subtotal": _money(doc.subtotal, currency),
        "discount_amount": _money(discount, currency) if discount else "",
        "discount_percentage": _pct(getattr(doc, "discount_percentage", None)).rstrip("%") if discount else "",
        "tax_amount": _money(doc.tax_amount, currency) if show["show_tax_breakdown"] else "",
        "shipping_amount": _money(shipping, currency) if shipping else "",
        "total_amount": _money(doc.total_amount, currency),
    }
    if paid_amount is not None:
        totals["amount_paid"] = _money(paid_amount, currency)
        balance = getattr(doc, "balance_due", None)
        totals["balance_due"] = _money(balance if balance is not None else 0, currency)
    return totals
