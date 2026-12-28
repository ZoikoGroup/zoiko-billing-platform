"""Document and calculation preferences, read from the organization's Billing
Configuration (Invoicing, Payments and Tax tabs).

Gate: ``BillingConfiguration.document_prefs_applied``. When false (an existing
organization that never changed these settings) every value below is the
legacy behaviour, so nothing about its invoices changes. New organizations are
seeded true; an existing organization turns true the first time an admin
changes one of these settings (settings_service.update_configuration).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

# Settings whose first real change opts an existing organization in.
DOCUMENT_PREF_FIELDS = (
    "tax_label", "tax_number", "tax_id_label", "show_tax_on_invoice", "is_tax_inclusive_default",
    "tax_calculation_method", "tax_rounding_method", "rounding_method", "rounding_precision",
    "draft_behaviour", "invoice_watermark", "invoice_template", "invoice_pdf_template",
    "enable_auto_tax_calculation", "date_format",
)


def _val(v: Any, default: Any = None) -> Any:
    return getattr(v, "value", v) if v is not None else default


@dataclass(frozen=True)
class DocumentPrefs:
    applied: bool = False
    tax_label: str = "Tax"
    tax_id_label: Optional[str] = None
    tax_number: Optional[str] = None
    show_tax: bool = True
    tax_inclusive_default: bool = False
    tax_rounding: str = "per_line"            # per_line | per_invoice
    rounding_method: str = "half_up"
    rounding_precision: Optional[int] = None  # None = the currency's own decimals
    auto_tax: bool = True
    draft_behaviour: str = "save_as_draft"
    watermark: Optional[str] = None
    template: str = "standard"
    pdf_template: str = "standard"
    date_format: Optional[str] = None         # None = each document's own legacy date style

    @property
    def registration_line(self) -> Optional[str]:
        """"GSTIN: 29ABC..." for the seller block, or None."""
        if not (self.applied and self.tax_number):
            return None
        return f"{self.tax_id_label or self.tax_label or 'Tax ID'}: {self.tax_number}"


LEGACY = DocumentPrefs()


def prefs_from_config(config: Any) -> DocumentPrefs:
    if config is None or not getattr(config, "document_prefs_applied", False):
        return LEGACY
    rounding = _val(getattr(config, "tax_rounding_method", None), "per_line")
    return DocumentPrefs(
        applied=True,
        tax_label=(getattr(config, "tax_label", None) or "Tax").strip() or "Tax",
        tax_id_label=(getattr(config, "tax_id_label", None) or None),
        tax_number=(getattr(config, "tax_number", None) or None),
        show_tax=bool(getattr(config, "show_tax_on_invoice", True)),
        tax_inclusive_default=bool(getattr(config, "is_tax_inclusive_default", False))
        or _val(getattr(config, "tax_calculation_method", None)) == "inclusive",
        tax_rounding="per_invoice" if rounding == "per_invoice" else "per_line",
        rounding_method=_val(getattr(config, "rounding_method", None), "half_up"),
        rounding_precision=getattr(config, "rounding_precision", None),
        auto_tax=bool(getattr(config, "enable_auto_tax_calculation", False)),
        draft_behaviour=_val(getattr(config, "draft_behaviour", None), "save_as_draft"),
        watermark=((getattr(config, "invoice_watermark", None) or "").strip() or None),
        template=_val(getattr(config, "invoice_template", None), "standard"),
        pdf_template=(getattr(config, "invoice_pdf_template", None) or "standard"),
        date_format=_val(getattr(config, "date_format", None)),
    )


def selectable_tax_types(db, organization_id: Optional[int]):
    """Tax types whose rates a picker offers, from the Tax Types toggles
    (GST, Sales Tax / VAT, Service Tax). None = no restriction: the org's
    preferences do not apply, or no toggle is on yet (nothing configured).
    Withholding and customs rates have no toggle and stay available."""
    if db is None or not organization_id:
        return None
    from app.modules.billing.models import BillingConfiguration

    config = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == organization_id).first()
    if config is None or not getattr(config, "document_prefs_applied", False):
        return None
    toggles = {
        "gst": bool(getattr(config, "gst_enabled", False)),
        "sales_tax": bool(getattr(config, "sales_tax_enabled", False)),
        "vat": bool(getattr(config, "sales_tax_enabled", False)),   # the toggle reads "VAT" in VAT countries
        "service_tax": bool(getattr(config, "service_tax_enabled", False)),
    }
    if not any(toggles.values()):
        return None
    return [t for t, on in toggles.items() if on] + ["withholding", "customs"]


def get_document_prefs(db, organization_id: Optional[int]) -> DocumentPrefs:
    if db is None or not organization_id:
        return LEGACY
    from app.modules.billing.models import BillingConfiguration

    config = db.query(BillingConfiguration).filter(BillingConfiguration.organization_id == organization_id).first()
    return prefs_from_config(config)
