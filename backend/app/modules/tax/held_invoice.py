"""Why a draft on automatic tax is held, in plain words, and the one thing that fixes it (items 270 and 273, 30 Dec 2026).
Read from the saved result of the last check; decides nothing and changes nothing."""
from __future__ import annotations

from typing import Optional

from sqlalchemy.orm import Session

ADDRESS, TAX_DATE, PRODUCT, MARKET, RECHECK = "address", "tax_date", "product", "market", "recheck"

#: code: (why, ending "... can't be worked out yet because ___", what fixes it, the button)
WHY = {
    "BUYER_COUNTRY_MISSING": ("the customer's address has no country", ADDRESS, "Confirm the address"),
    "BUYER_SUBDIVISION_MISSING": ("the customer's address has no state or region", ADDRESS, "Confirm the address"),
    "BUYER_STREET_ADDRESS_MISSING": ("the customer's address has no street", ADDRESS, "Confirm the address"),
    "SHIPPING_ADDRESS_MISSING": ("the delivery address is missing", ADDRESS, "Confirm the address"),
    "TAX_DATE_MISSING": ("the invoice has no tax date", TAX_DATE, "Set the tax date"),
    "PRODUCT_CLASSIFICATION_MISSING": ("a product on it has no approved tax code", PRODUCT, "Give it a tax code"),
    "LINE_PRODUCT_MISSING": ("a line has no product from your catalogue", None, None),
    "CUSTOMER_MISSING": ("the invoice has no customer", None, None),
    "CURRENCY_MISSING": ("the invoice has no currency", None, None),
    "SELLER_ENTITY_MISSING": ("no issuing company is chosen", None, None),
    "NO_TAX_QUOTE": ("it hasn't been worked out since the invoice was saved", RECHECK, "Check the tax again"),
    "QUOTE_STALE": ("the invoice, the customer or your tax setup changed since the last check", RECHECK, "Check the tax again"),
    "QUOTE_EXPIRED": ("the last check is too old", RECHECK, "Check the tax again"),
    "PROVIDER_UNAVAILABLE": ("the tax provider isn't answering", RECHECK, "Check the tax again"),
}
#: The first of these explains the others: without a country nothing else can be known.
FIRST = ("CUSTOMER_MISSING", "SELLER_ENTITY_MISSING", "TAX_DATE_MISSING", "BUYER_COUNTRY_MISSING", "BUYER_SUBDIVISION_MISSING",
         "BUYER_STREET_ADDRESS_MISSING", "SHIPPING_ADDRESS_MISSING", "LINE_PRODUCT_MISSING", "PRODUCT_CLASSIFICATION_MISSING")
_LEAD = ("Tax could not be determined: ", "Tax is NOT_DETERMINED for this invoice: ")


def _own_words(text: Optional[str]) -> str:
    """The rules' own reason as the end of a sentence, without the technical lead-in."""
    text = (text or "").strip()
    for lead in _LEAD:
        text = text.removeprefix(lead)
    text = text.replace("NOT_DETERMINED", "not worked out").rstrip(". ")
    return text[:1].lower() + text[1:] if text[1:2].islower() or text[1:2] == " " else text


def market_words(db: Session, organization_id: int, invoice) -> Optional[str]:
    """"Test AU Pty Ltd can't charge GST to customers in New Zealand", when the customer is outside the company's country."""
    from app.modules.billing.models import BillingCustomer
    from app.modules.tax.auto_quote import tax_word
    from app.modules.tax.geo_reference import country_name
    from app.modules.tax.invoice_help import customer_country
    from app.modules.tax.models import SellerLegalEntity

    seller = db.get(SellerLegalEntity, invoice.seller_entity_id) if invoice.seller_entity_id else None
    customer = db.get(BillingCustomer, invoice.customer_id) if invoice.customer_id else None
    country = customer_country(db, organization_id, customer) if customer is not None else None
    if seller is None or not country or country == seller.country_code:
        return None
    return f"{seller.display_name or seller.legal_name} can't charge {tax_word(db, seller.id)} to customers in {country_name(country)} yet"


def island_words(db: Session, organization_id: int, invoice) -> Optional[str]:
    """"Norfolk Island is an Australian external territory, where GST doesn't apply", from any current address of the customer."""
    from app.modules.tax.geo_reference import external_territories
    from app.modules.tax.models import CustomerTaxAddress as A

    for a in db.query(A).filter(A.organization_id == organization_id, A.customer_id == invoice.customer_id, A.superseded_at.is_(None), A.country_code == "AU"):
        for code, (name, postcode) in external_territories().items():
            if a.subdivision_code == code or (a.postal_code or "").strip() == postcode:
                return f"{name} is an Australian external territory, where GST doesn't apply"
    return None


def _not_confirmed(db: Session, invoice) -> str:
    """The country is missing altogether, or it is on the customer and nobody confirmed it for tax yet."""
    from app.modules.billing.models import BillingCustomer

    customer = db.get(BillingCustomer, invoice.customer_id) if invoice.customer_id else None
    if customer is not None and (customer.billing_country or "").strip():
        return "nobody has confirmed the customer's tax address yet"
    return "the customer's address has no country"


def explain(db: Session, organization_id: int, invoice, quote, code: Optional[str], reasons: Optional[list] = None) -> dict:
    """{message, reason, checked_at, fix: {kind, label, link, customer_id} | None}. `code` is why the last result can't be used."""
    from app.modules.tax.auto_quote import tax_word
    from app.modules.tax.engines import ACTIVATION_FACTS
    from app.modules.tax.models import SellerLegalEntity

    issues = [i for i in (getattr(quote, "issues", None) or []) if isinstance(i, dict)] if quote is not None else []
    codes = [i.get("code") for i in issues]
    main = next((c for c in FIRST if c in codes), None) or (code if code in WHY else next((c for c in codes if c in WHY), None))
    abroad = market_words(db, organization_id, invoice) if main is None or code in ACTIVATION_FACTS or set(codes) & ACTIVATION_FACTS else None
    seller = db.get(SellerLegalEntity, invoice.seller_entity_id) if invoice.seller_entity_id else None
    setup = f"/billing/tax/governance/country-setup?country={seller.country_code}&entity={seller.id}" if seller is not None else None
    fix = None
    island = island_words(db, organization_id, invoice) if main is None else None
    if island:
        reason, fix = island, {"kind": ADDRESS, "label": "Check the customer's address", "link": None}
    elif main in FIRST or (main and not abroad):
        reason, kind, label = WHY[main]
        if main == "BUYER_COUNTRY_MISSING":
            reason = _not_confirmed(db, invoice)
        if kind:
            fix = {"kind": kind, "label": label, "link": f"{setup}&step=products" if kind == PRODUCT and setup else None}
    elif abroad:
        reason, fix = abroad, {"kind": ADDRESS, "label": "Check the customer's address", "link": None}
    elif code in ACTIVATION_FACTS or set(codes) & ACTIVATION_FACTS:
        reason = "this company isn't approved to charge it for this kind of sale"
        fix = {"kind": MARKET, "label": "Set up this kind of sale", "link": setup}
    else:
        reason = _own_words(next(iter(reasons or []), None) or getattr(quote, "refusal_reason", None)) or "a tax fact is missing"
        fix = {"kind": RECHECK, "label": "Check the tax again", "link": None}
    if fix is not None:
        fix["customer_id"] = invoice.customer_id
    checked = getattr(quote, "created_at", None)
    return {"message": f"Held: {tax_word(db, invoice.seller_entity_id)} can't be worked out yet because {reason}. Nothing was sent to the customer.",
            "reason": reason, "checked_at": checked, "fix": fix}
