"""How amounts are DISPLAYED on customer-facing documents (invoice PDF,
invoice email, public invoice page): Billing Configuration -> General
"Currency Precision" and "Currency Symbol Position", and Invoicing ->
"Show discount / Show tax breakdown / Show shipping".

Stored amounts and calculations are never changed -- only their display.
The document builders run inside `with money_display(config):`, and the
shared formatters (pdf_service._fmt_money / _fmt_inr, document_lines._money,
the public invoice payload) read the active preferences from here. Outside
that block the defaults apply (the currency's own decimals, code before
the amount), exactly as before.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, Optional

_PREFS: ContextVar[Optional[Dict[str, Any]]] = ContextVar("money_display_prefs", default=None)


_DATE_PATTERNS = {
    "DD-MM-YYYY": "%d-%m-%Y", "MM-DD-YYYY": "%m-%d-%Y", "YYYY-MM-DD": "%Y-%m-%d",
    "DD-MM-YY": "%d-%m-%y", "MM-DD-YY": "%m-%d-%y",
}


def date_pattern(date_format: Optional[str]) -> Optional[str]:
    """strftime pattern for the organization's Date Format setting."""
    return _DATE_PATTERNS.get(str(date_format or "").upper())


def doc_date(value: Any, legacy_pattern: str, pattern: Optional[str] = None) -> str:
    """A date on a customer-facing document: the org's Date Format when its
    document preferences apply, else the document's own legacy style."""
    if not value or not hasattr(value, "strftime"):
        return "" if not value else str(value)
    return value.strftime(pattern or current_prefs().get("date_pattern") or legacy_pattern)


def display_prefs_from_config(config: Any) -> Dict[str, Any]:
    precision = getattr(config, "currency_precision", None)
    position = getattr(getattr(config, "currency_symbol_position", None), "value",
                       getattr(config, "currency_symbol_position", None))
    from app.modules.billing.services.document_prefs import prefs_from_config

    doc = prefs_from_config(config)  # legacy values unless the org's document preferences apply
    return {
        "precision": int(precision) if precision is not None and 0 <= int(precision) <= 4 else None,
        "position": "after" if str(position or "").lower() == "after" else "before",
        "show_discount": getattr(config, "show_discount", True) is not False,
        "show_tax_breakdown": getattr(config, "show_tax_breakdown", True) is not False and doc.show_tax,
        "hide_tax_column": doc.applied and not doc.show_tax,
        "show_shipping": getattr(config, "show_shipping", True) is not False,
        # Tax label / registration number (Tax tab) printed wherever tax appears.
        "tax_label": doc.tax_label,
        "registration_line": doc.registration_line,
        # Invoicing tab: watermark text, template.
        "watermark": doc.watermark,
        "template": doc.template,
        "pdf_template": doc.pdf_template,
        "doc_prefs_applied": doc.applied,
        # Regional Settings -> Date Format as a strftime pattern (None = legacy style).
        "date_pattern": date_pattern(doc.date_format),
    }


@contextmanager
def money_display(config: Any):
    token = _PREFS.set(display_prefs_from_config(config) if config is not None else None)
    try:
        yield _PREFS.get()
    finally:
        _PREFS.reset(token)


def current_prefs() -> Dict[str, Any]:
    return _PREFS.get() or {"precision": None, "position": "before", "show_discount": True,
                            "show_tax_breakdown": True, "hide_tax_column": False, "show_shipping": True,
                            "tax_label": "Tax", "registration_line": None, "watermark": None,
                            "template": "standard", "pdf_template": "standard", "doc_prefs_applied": False,
                            "date_pattern": None}


def display_digits(currency: Optional[str]) -> int:
    """Decimals shown: Currency Precision, but never fewer than the
    currency's own minor units (a 3-decimal currency is never rounded to 2
    on a document; amounts themselves are unchanged either way)."""
    from app.modules.billing.utils.currency_utils import get_currency_decimal_digits

    try:
        own = get_currency_decimal_digits(currency) if currency else 2
    except Exception:  # noqa: BLE001
        own = 2
    precision = current_prefs()["precision"]
    return own if precision is None else max(precision, own)


def display_number(value: Any, currency: Optional[str]) -> str:
    """'1,234.50' with the configured (or the currency's) decimals."""
    digits = display_digits(currency)
    try:
        amount = Decimal(str(value if value is not None else 0))
    except Exception:  # noqa: BLE001
        amount = Decimal("0")
    q = Decimal(1).scaleb(-digits)
    return f"{amount.quantize(q, rounding=ROUND_HALF_UP):,.{digits}f}"


def with_currency(number_text: str, currency: Optional[str]) -> str:
    """Attach the currency code before or after the amount."""
    code = (currency or "").strip()
    if not code:
        return number_text
    return f"{number_text} {code}" if current_prefs()["position"] == "after" else f"{code} {number_text}"
