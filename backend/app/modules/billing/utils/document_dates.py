"""One date format for everything a customer reads (29 Dec 2026, item 136): PDFs, emails and public pages.

The organization's own Date Format is used when its document preferences are in use, but only on its default company's documents
(like its address and tax number, services/issuing_company.py). Otherwise the date is written the way the seller's country writes it: "29 December 2026" in the UK and everywhere else, "December 29, 2026" in the United States. With no
country known the American style stays, as documents always printed it. The app's screens use the same rule in short form
("29 Dec 2026"): frontend/src/utils/billing-helpers.js, formatDisplayDate.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date
from functools import wraps
from typing import Any, Optional

_STYLE: ContextVar[Optional[tuple]] = ContextVar("document_date_style", default=None)      # (org pattern or None, country or None)


def format_date(value: Any, country: Optional[str] = None, *, pattern: Optional[str] = None) -> str:
    """"29 December 2026" / "December 29, 2026". A text date ("2026-12-29") is read; any other text is returned as it is."""
    if not value:
        return ""
    if isinstance(value, str):
        try:
            value = date.fromisoformat(value[:10])
        except ValueError:
            return value
    if pattern:
        return value.strftime(pattern)
    month_first = (country or "US").upper() == "US"
    return f"{value:%B} {value.day:02d}, {value.year}" if month_first else f"{value.day} {value:%B} {value.year}"


def _seller_country(db, organization_id, document, org_config) -> Optional[str]:
    from app.modules.billing.services import uk_vat_document as docs

    entity = docs._entity(db, organization_id, document)
    return getattr(entity, "country_code", None) or docs._config_country(org_config)


def style_for(db, organization_id: Optional[int], document, org_config) -> tuple:
    from app.modules.billing.services import issued_details
    from app.modules.billing.services.document_prefs import prefs_from_config
    from app.modules.billing.services.issuing_company import issuing_entity
    from app.modules.billing.utils.money_display import date_pattern

    organization_id = organization_id or getattr(document, "organization_id", None)
    if org_config is not None:
        org_config = issued_details.config(db, document, org_config)
    own = org_config is not None and issuing_entity(db, organization_id, document) is None
    chosen = date_pattern(prefs_from_config(org_config).date_format) if own else None
    return chosen, _seller_country(db, organization_id, document, org_config)


def document_date(db, organization_id: int, document, value: Any, org_config=None) -> str:
    """A date in a customer email about `document` (an invoice, credit note, refund...): the same style as on its PDF."""
    if not value:
        return ""
    if org_config is None:
        from app.modules.billing.services.settings_service import BillingConfigurationService

        org_config = BillingConfigurationService(db).get_configuration(organization_id)
    pattern, country = style_for(db, organization_id, document, org_config)
    return format_date(value, country, pattern=pattern)


@contextmanager
def date_style(db, document, org_config):
    token = _STYLE.set(style_for(db, getattr(document, "organization_id", None), document, org_config))
    try:
        yield
    finally:
        _STYLE.reset(token)


def styled(generate):
    """For the PDF builders `generate(document, customer, ..., org_config, db)`: every date inside uses the document's style."""
    from inspect import signature

    names = signature(generate)

    @wraps(generate)
    def inner(*args, **kwargs):
        given = names.bind(*args, **kwargs).arguments
        with date_style(given.get("db"), args[0] if args else next(iter(given.values())), given.get("org_config")):
            return generate(*args, **kwargs)
    return inner


def current_date(value: Any) -> str:
    pattern, country = _STYLE.get() or (None, None)
    return format_date(value, country, pattern=pattern)
