import logging
import re
from decimal import Decimal
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.phone_rules import phone_problem
from app.modules.billing.models import (
    BillingAuditAction, BillingConfiguration, CurrencyCode,
    CurrencySymbolPosition, CustomerType, DateFormat, DraftBehaviour,
    ExchangeRateProvider, InvoiceTemplate, NumberFormat, PaymentTerm,
    RecognizedRevenueMethod, RevenueRecognitionMethod, RoundingMethod,
    SequenceReset, TaxCalculationMethod, TaxRoundingMethod,
)
from app.modules.billing.repositories.settings import BillingConfigurationRepository
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.billing.utils.currency_utils import get_currency_symbol, validate_currency_code, validate_language_code

logger = logging.getLogger("zoiko_billing")


class CurrencyNotConfiguredError(BadRequestException):
    """The organization has no usable currency; it is never silently USD."""


def validate_email(email: Optional[str]) -> Optional[str]:
    if not email:
        return None
    pattern = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    if not re.match(pattern, email):
        return "Invalid email format"
    return None


def validate_phone(phone: Optional[str]) -> Optional[str]:
    return phone_problem(phone)


def validate_website(website: Optional[str]) -> Optional[str]:
    if not website:
        return None
    pattern = r"^https?:\/\/([\w\-]+\.)+[\w\-]+(\/[\w\-\.~:/?#\[\]@!$&'\(\)\*\+,;=]*)?$"
    if not re.match(pattern, website):
        return "Invalid website URL format"
    return None


# R3-2: identifiers stored as enc:v1 envelopes (tax_number since R2-14, the typed registration numbers since R3-2).
ENCRYPTED_NUMBER_FIELDS = ("tax_number", "business_registration_number", "gst_number", "vat_number", "pan_number",
                           "tin_number")


def validate_gst(gst: Optional[str]) -> Optional[str]:
    if not gst:
        return None
    pattern = r"^\d{2}[A-Z]{5}\d{4}[A-Z]{1}[A-Z\d]{1}[Z]{1}[A-Z\d]{1}$"
    if not re.match(pattern, gst):
        return "Invalid GST number format"
    return None


def validate_vat(vat: Optional[str]) -> Optional[str]:
    if not vat:
        return None
    if len(vat) < 4 or len(vat) > 20:
        return "Invalid VAT number format"
    return None


def validate_fiscal_year(fy: Optional[str]) -> Optional[str]:
    if not fy:
        return None
    pattern = r"^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$"
    if not re.match(pattern, fy):
        return "Fiscal year must be in MM-DD format"
    return None


def validate_invoice_prefix(prefix: Optional[str]) -> Optional[str]:
    if not prefix:
        return None
    if len(prefix) > 10:
        return "Invoice prefix must be 10 characters or less"
    if not re.match(r"^[A-Za-z0-9\-_]+$", prefix):
        return "Invoice prefix must contain only letters, numbers, hyphens, and underscores"
    return None


def validate_customer_prefix(prefix: Optional[str]) -> Optional[str]:
    """Same rules as the document prefixes (validate_invoice_prefix), worded
    for the Customer Settings field."""
    if validate_invoice_prefix(prefix) is None:
        return None
    if len(prefix) > 10:
        return "Customer number prefix must be 10 characters or less"
    return "Customer number prefix must contain only letters, numbers, hyphens, and underscores"


CONFIGURATION_DEFAULTS = {
    "default_currency": CurrencyCode.USD,
    "home_currency": CurrencyCode.USD,
    "base_currency": CurrencyCode.USD,
    "supported_currencies": ["USD"],
    "date_format": DateFormat.DD_MM_YYYY,
    "timezone": "UTC",
    "language": "en",
    "fiscal_year_start": "01-01",
    "fiscal_year_end": "12-31",
    "currency_precision": 2,
    "currency_symbol_position": CurrencySymbolPosition.BEFORE,
    "invoice_prefix": "INV-",
    "invoice_number_format": NumberFormat.PREFIX_YYYY_SEQ,
    "invoice_sequence_reset": SequenceReset.ANNUALLY,
    "quote_prefix": "QTE-",
    "quote_number_format": NumberFormat.PREFIX_YYYY_SEQ,
    "quote_sequence_reset": SequenceReset.ANNUALLY,
    "credit_note_prefix": "CN-",
    "credit_note_number_format": NumberFormat.PREFIX_YYYY_SEQ,
    "credit_note_sequence_reset": SequenceReset.ANNUALLY,
    "refund_prefix": "RF-",
    "refund_number_format": NumberFormat.PREFIX_YYYY_SEQ,
    "refund_sequence_reset": SequenceReset.ANNUALLY,
    "write_off_prefix": "WO-",
    "write_off_number_format": NumberFormat.PREFIX_YYYY_SEQ,
    "write_off_sequence_reset": SequenceReset.ANNUALLY,
    "auto_generate_invoice_number": True,
    "invoice_template": InvoiceTemplate.STANDARD,
    "invoice_pdf_template": "standard",
    "draft_behaviour": DraftBehaviour.SAVE_AS_DRAFT,
    "show_tax_breakdown": True,
    "show_discount": True,
    "show_shipping": True,
    "default_due_days": 30,
    "payment_reminder_days_before": 3,
    "late_payment_fee_percentage": 0,
    "late_payment_fee_flat": 0,
    "default_payment_terms": PaymentTerm.NET_30,
    "payment_term_options": ["net_30", "net_15", "net_7", "due_on_receipt"],
    # Offline methods the public invoice offers (card comes from Stripe Connect).
    "supported_payment_methods": ["credit_card", "bank_transfer", "cash", "offline"],
    "auto_send_receipts": True,
    "exchange_rate_provider": ExchangeRateProvider.OPEN_ER_API,
    "exchange_rate_auto_update": False,
    "exchange_rate_usd": Decimal("1.000000"),
    "exchange_rate_inr": Decimal("83.000000"),
    "exchange_rate_gbp": Decimal("0.790000"),
    "exchange_rate_eur": Decimal("0.920000"),
    "exchange_rate_aed": Decimal("3.670000"),
    "exchange_rates": None,
    "exchange_rate_base_currency": "USD",
    "exchange_rate_last_refreshed": None,
    "exchange_rate_auto_refresh": False,
    "rounding_method": RoundingMethod.HALF_UP,
    "rounding_precision": 2,
    "gateway_stripe_enabled": False,
    "gateway_razorpay_enabled": False,
    "gateway_paypal_enabled": True,
    "gateway_cash_enabled": True,
    "gateway_bank_transfer_enabled": True,
    "gateway_upi_enabled": False,
    "gateway_offline_enabled": True,
    "auto_capture_enabled": True,
    "grace_period_days": 0,
    "credit_limit": 0,
    "tax_calculation_method": TaxCalculationMethod.EXCLUSIVE,
    "tax_label": "VAT",
    "is_tax_inclusive_default": False,
    "show_tax_on_invoice": True,
    "enable_auto_tax_calculation": False,
    "gst_enabled": False,
    "sales_tax_enabled": False,
    "service_tax_enabled": False,
    "withholding_tax_enabled": False,
    "reverse_charge_enabled": False,
    "compound_tax_enabled": False,
    "tax_rounding_method": TaxRoundingMethod.PER_LINE,
    "auto_dunning": False,
    "dunning_level_count": 4,
    "dunning_wait_days": 3,
    "dunning_action_types": ["email_reminder"],
    "enable_escalation_to_collections": False,
    "collections_wait_days": 30,
    "reminder_sms_enabled": False,
    "reminder_whatsapp_enabled": False,
    "auto_suspend_enabled": False,
    "grace_days": 0,
    "enable_revenue_recognition": False,
    "revenue_recognition_method": RevenueRecognitionMethod.IMMEDIATE,
    "revenue_recognition_deferral_days": 0,
    "recognized_revenue_method": RecognizedRevenueMethod.ACCRUAL,
    "recognition_frequency": "monthly",
    "enable_multi_currency": False,
    "enable_approval_workflow": False,
    "enable_credit_notes": True,
    "enable_discounts": True,
    "enable_retainers": True,
    "enable_schedule_invoicing": True,
    "enable_partial_payments": True,
    "enable_auto_apply_credits": False,
    "enable_quotes": True,
    "enable_contracts": True,
    "enable_usage_billing": True,
    "enable_refunds": True,
    "enable_audit_logs": True,
    "notify_invoice_created": True,
    "notify_invoice_sent": True,
    "notify_invoice_paid": True,
    "notify_invoice_overdue": True,
    "notify_subscription_renewed": True,
    "notify_subscription_cancelled": True,
    "notify_payment_failed": True,
    "notify_payment_success": True,
    "notify_customer_created": False,
    "tax_profiles": [],
    "tax_regions": [],
    "tax_categories": [],
    "hsn_sac_codes": [],
    "email_templates": {},
    "sms_templates": {},
    "notification_preferences": {},
    "security_settings": {},
    "retry_rules": {"max_retries": 3, "retry_interval_hours": 24},
    "refund_settings": {"auto_approve": False, "refund_window_days": 30, "require_reason": True},
    "reminder_schedule": {"before_due": [3, 1], "after_due": [0, 3, 7, 14, 30]},
    "penalty_settings": {"type": "percentage", "value": 0, "max_cap": None},
    "interest_settings": {"annual_rate": 0, "compounding": "simple", "waive_first_x_days": 0},
    "gst_settings": {},
    "vat_settings": {},
    "sales_tax_settings": {},
    "service_tax_settings": {},
    "withholding_tax_settings": {},
    "reverse_charge_settings": {},
    "compound_tax_settings": {},
    "revenue_accounts": {"deferred_revenue": None, "recognized_revenue": None, "contract_asset": None},
    "recognition_schedule": [],
    "product_numbering_prefix": "PROD-",
    "product_numbering_format": "{PREFIX}{NUMBER}",
    "default_category_id": None,
    "default_tax_rate": None,
    "max_discount_percentage": None,
    "usage_billing_unit": "unit",
    "usage_billing_rounding": "nearest",
    "auto_archive_days": None,
    "product_visibility": "visible",
    "require_sku": "no",
    "default_customer_type": CustomerType.BUSINESS,
    "customer_numbering_prefix": "CUST-",
    "customer_numbering_format": NumberFormat.PREFIX_SEQ,
    "require_billing_address": False,
    "require_tax_id": False,
}


# Subscription / Payments settings saved BEFORE their values were enforced
# (require payment method, refund window, part-payment rules) must not start
# applying on deploy. Every save of those pages stamps this version into the
# blob; the rules apply only to a blob saved after the change. Until then the
# page shows a one-time "Review your settings" banner.
SETTINGS_REVIEW_KEY = "_settings_version"
SETTINGS_REVIEW_VERSION = 2
REVIEWED_BLOBS = ("subscription_extra_settings", "payment_extra_settings")


def settings_reviewed(blob) -> bool:
    """True when this settings blob was saved after its rules were enforced."""
    try:
        return int((blob or {}).get(SETTINGS_REVIEW_KEY) or 0) >= SETTINGS_REVIEW_VERSION
    except (TypeError, ValueError):
        return False


class BillingConfigurationService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = BillingConfigurationRepository(db)
        self.audit = BillingAuditService(db)

    def get_configuration(self, organization_id: int) -> BillingConfiguration:
        logger.info("Getting billing configuration for organization_id=%s", organization_id)
        config = self.repo.get_by_organization(organization_id)
        if not config:
            logger.info("No configuration found for organization_id=%s, seeding from organization", organization_id)
            config = self.seed_billing_configuration(organization_id)
            # Persist now: the API layer's get_db() never commits on its own, so
            # the lazily-created config must be committed here (same behavior as
            # the previous repo.create() path, which also committed internally).
            self.db.commit()
            logger.info("Seeded configuration for organization_id=%s, config_id=%s", organization_id, config.id)
        return config

    def seed_billing_configuration(self, organization_id: int) -> BillingConfiguration:
        """Idempotently initialize a BillingConfiguration from the Organization's
        identity fields (PHASE 4). Never overwrites an existing configuration —
        existing tenants are returned untouched. Operational fields that the
        Organization does not own come from CONFIGURATION_DEFAULTS.

        Does NOT commit: the caller owns the transaction. During registration the
        config is flushed inside the same transaction as org + user (all-or-
        nothing); get_configuration() commits explicitly for the lazy backstop.
        """
        existing = self.repo.get_by_organization(organization_id)
        if existing:
            logger.info("BillingConfiguration already exists for organization_id=%s, leaving unchanged", organization_id)
            return existing

        from app.modules.organizations.models import Organization

        org = self.db.query(Organization).filter(Organization.id == organization_id).first()
        if org is None:
            raise NotFoundException("Organization", "id")

        data = dict(CONFIGURATION_DEFAULTS)
        # New organizations: the document/calculation settings apply from day one
        # (auto tax on = a line without a rate gets the product / default rate).
        data["document_prefs_applied"] = True
        data["enable_auto_tax_calculation"] = True
        data["company_name"] = org.organization_name
        data["billing_email"] = org.email
        data["billing_phone"] = self._clamp(org.phone, 30, "billing_phone")
        data["website"] = org.website
        data["address_line1"] = self._clamp(org.address, 255, "address_line1")
        data["city"] = org.city
        data["state"] = org.state
        data["country"] = org.country
        data["postal_code"] = org.postal_code
        data["timezone"] = org.timezone or "UTC"
        data["fiscal_year_start"] = org.fiscal_year_start or "01-01"
        data["fiscal_year_end"] = org.fiscal_year_end or "12-31"

        # Country-appropriate date format (e.g. US -> MM-DD-YYYY) instead of
        # always leaving CONFIGURATION_DEFAULTS' DD-MM-YYYY, which is only
        # correct for most-but-not-all registration countries.
        from app.modules.auth.country_currency import get_default_date_format_for_country
        date_format_str = get_default_date_format_for_country(org.country)
        if date_format_str:
            try:
                data["date_format"] = DateFormat(date_format_str)
            except ValueError:
                pass
        # Generic tax number -> generic tax_number field. Organization.tax_no is
        # a single field covering GST/PAN/VAT/TIN with no type semantics, so it
        # must NOT be copied into gst_number/vat_number/pan_number/tin_number.
        data["tax_number"] = org.tax_no
        data["business_registration_number"] = org.registration_number

        # The org's currency: the one chosen at registration, else the one its
        # country uses (India -> INR). Never a silent USD: with neither, the
        # configuration is NOT seeded and the admin is told to choose one.
        from app.modules.auth.country_currency import get_default_currency_for_country

        currency = None
        currency_str = (org.currency or "").strip().upper()
        for candidate in (currency_str, get_default_currency_for_country(org.country)):
            if not candidate:
                continue
            try:
                currency = CurrencyCode(str(candidate).strip().upper())
                currency_str = currency.value
                break
            except ValueError:
                logger.warning("Organization %s: currency %r is not supported by CurrencyCode", organization_id, candidate)
        if currency is None:
            raise CurrencyNotConfiguredError(
                "This organization has no supported currency (registered currency "
                f"{org.currency!r}, country {org.country!r}). Choose the organization's currency in "
                "Organization settings before using billing."
            )
        # get_default_currency() prefers base_currency over default_currency,
        # so all three are kept in sync or the seeded currency would be ignored.
        data["default_currency"] = currency
        data["home_currency"] = currency
        data["base_currency"] = currency
        # Mirror organizations/router.py's currency-update path: the org's
        # own currency must always be a supported currency, or a fresh
        # non-USD org seeds with its base currency missing from
        # supported_currencies (CONFIGURATION_DEFAULTS is USD-only).
        supported = list(data.get("supported_currencies") or [])
        if currency_str not in supported:
            supported.append(currency_str)
            data["supported_currencies"] = supported

        # Derive tax_label/tax_id_label from the registration
        # country's tax profile (country_tax_profiles.py) when this
        # country is covered -- this is the precise, country-aware
        # source ("GST"/"VAT"/"Sales Tax"/"Consumption Tax" plus the
        # actual tax-identifier name like "GSTIN"), and correctly
        # distinguishes countries that share a currency (France vs.
        # Germany, both EUR). Falls back to deriving tax_label from
        # the starter tax catalogue by currency alone (the older,
        # coarser behavior) when the country isn't covered yet, and
        # to CONFIGURATION_DEFAULTS' generic "VAT" when neither is.
        from app.modules.billing.utils.country_tax_profiles import get_country_tax_profile
        tax_profile = get_country_tax_profile(org.country)
        if tax_profile is not None:
            data["tax_label"] = tax_profile.tax_system
            data["tax_id_label"] = tax_profile.tax_id_label
        else:
            from app.modules.billing.utils.tax_catalogue import get_catalogue_entries_for_currency
            catalogue_entries = get_catalogue_entries_for_currency(currency_str)
            if catalogue_entries:
                data["tax_label"] = catalogue_entries[0].tax_type.value.upper()

        # A GST country (tax label "GST", e.g. India) has GST on; the Tax
        # tab's "Tax Types" otherwise showed GST off for a GST org.
        if str(data.get("tax_label") or "").strip().upper() == "GST":
            data["gst_enabled"] = True
        config = BillingConfiguration(organization_id=organization_id, **data)
        self.db.add(config)
        try:
            self.db.flush()
        except IntegrityError:
            # Concurrency race: two requests both saw "no configuration yet"
            # before either committed (e.g. the Customers page's parallel
            # GET /billing/settings/config and GET/POST /billing/customers,
            # each on its own DB session) and both reached this insert.
            # organization_id is unique, so the loser's flush fails here —
            # not a real conflict, just two callers racing the same lazy-seed
            # path. Roll back this session's failed insert and return the
            # row the winner already created; never invent a second
            # configuration for the same organization.
            self.db.rollback()
            existing = self.repo.get_by_organization(organization_id)
            if existing is not None:
                logger.info(
                    "BillingConfiguration race detected for organization_id=%s; "
                    "using the row created by the concurrent request instead of inserting a duplicate",
                    organization_id,
                )
                return existing
            raise
        logger.info("Seeded billing configuration for organization_id=%s (config_id=%s)", organization_id, config.id)
        return config

    @staticmethod
    def _clamp(value, limit: int, field_name: str):
        """Defensive truncation to a column's max length so an over-long
        Organization value cannot fail the seed (and with it registration)."""
        if value is None or len(value) <= limit:
            return value
        logger.warning(
            "Truncating Organization value for %s to %s characters during billing configuration seed",
            field_name, limit,
        )
        return value[:limit]

    def _validate_config_data(self, data: Dict[str, Any]) -> List[str]:
        errors = []
        validators = {
            "billing_email": validate_email,
            "support_email": validate_email,
            "billing_phone": validate_phone,
            "website": validate_website,
            "gst_number": validate_gst,
            "vat_number": validate_vat,
            "fiscal_year_start": validate_fiscal_year,
            "fiscal_year_end": validate_fiscal_year,
            "invoice_prefix": validate_invoice_prefix,
            "quote_prefix": validate_invoice_prefix,
            "credit_note_prefix": validate_invoice_prefix,
            "refund_prefix": validate_invoice_prefix,
            "write_off_prefix": validate_invoice_prefix,
            "customer_numbering_prefix": validate_customer_prefix,
        }
        for field, validator in validators.items():
            if field in data:
                error = validator(data[field])
                if error:
                    errors.append(f"{field}: {error}")

        if data.get("default_due_days") is not None and (data["default_due_days"] < 0 or data["default_due_days"] > 365):
            errors.append("default_due_days must be between 0 and 365")

        if data.get("currency_precision") is not None and (data["currency_precision"] < 0 or data["currency_precision"] > 10):
            errors.append("currency_precision must be between 0 and 10")

        if data.get("rounding_precision") is not None and (data["rounding_precision"] < 0 or data["rounding_precision"] > 10):
            errors.append("rounding_precision must be between 0 and 10")

        if data.get("dunning_level_count") is not None and (data["dunning_level_count"] < 1 or data["dunning_level_count"] > 10):
            errors.append("dunning_level_count must be between 1 and 10")

        if data.get("late_payment_fee_percentage") is not None and (data["late_payment_fee_percentage"] < 0 or data["late_payment_fee_percentage"] > 100):
            errors.append("late_payment_fee_percentage must be between 0 and 100")

        if data.get("late_payment_fee_flat") is not None and data["late_payment_fee_flat"] < 0:
            errors.append("late_payment_fee_flat must be 0 or more")

        if data.get("payment_reminder_days_before") is not None and not 0 <= data["payment_reminder_days_before"] <= 90:
            errors.append("payment_reminder_days_before must be between 0 and 90")

        if data.get("default_currency") is not None and not validate_currency_code(data["default_currency"]):
            errors.append(f"default_currency: invalid currency code '{data['default_currency']}'")

        if data.get("home_currency") is not None and not validate_currency_code(data["home_currency"]):
            errors.append(f"home_currency: invalid currency code '{data['home_currency']}'")

        if data.get("base_currency") is not None and not validate_currency_code(data["base_currency"]):
            errors.append(f"base_currency: invalid currency code '{data['base_currency']}'")

        if data.get("language") is not None and not validate_language_code(data["language"]):
            errors.append(f"language: invalid language code '{data['language']}'")

        if data.get("timezone") is not None:
            from app.modules.billing.utils.org_time import is_valid_timezone

            if not is_valid_timezone(data["timezone"]):
                errors.append(f"timezone: '{data['timezone']}' is not a valid timezone")

        return errors

    @staticmethod
    def _clean_quotation_prefs(prefs: Dict[str, Any]) -> Dict[str, Any]:
        """Validate/normalise Quotation Settings. null clears a numeric setting."""
        out: Dict[str, Any] = {}
        if "require_customer_acceptance" in prefs:
            out["require_customer_acceptance"] = bool(prefs["require_customer_acceptance"])
        if "discount_approval_threshold" in prefs:
            v = prefs["discount_approval_threshold"]
            if v in (None, ""):
                out["discount_approval_threshold"] = None
            else:
                try:
                    num = float(v)
                except (TypeError, ValueError):
                    raise BadRequestException("Discount approval threshold must be a number between 0 and 100.")
                if not 0 <= num <= 100:
                    raise BadRequestException("Discount approval threshold must be between 0 and 100.")
                out["discount_approval_threshold"] = num
        if "expiry_reminder_days" in prefs:
            v = prefs["expiry_reminder_days"]
            if v in (None, ""):
                out["expiry_reminder_days"] = None
            else:
                try:
                    days = int(v)
                except (TypeError, ValueError):
                    raise BadRequestException("Expiry reminder days must be a whole number between 1 and 90.")
                if not 1 <= days <= 90:
                    raise BadRequestException("Expiry reminder days must be between 1 and 90.")
                out["expiry_reminder_days"] = days
        # Default validity: read by QuoteService.create_quote (30 when unset).
        # It was missing here, so every save silently dropped it.
        if "default_validity_days" in prefs:
            v = prefs["default_validity_days"]
            if v in (None, ""):
                out["default_validity_days"] = None
            else:
                try:
                    days = int(v)
                except (TypeError, ValueError):
                    raise BadRequestException("Default validity must be a whole number of days between 1 and 365.")
                if not 1 <= days <= 365:
                    raise BadRequestException("Default validity must be between 1 and 365 days.")
                out["default_validity_days"] = days
        # Default currency and Version History (validated in org_settings, shared with the logic that reads them).
        from app.modules.billing.services import org_settings
        extra = org_settings.clean_blob("quotation_extra_settings",
                                        {k: prefs[k] for k in ("default_currency", "version_history") if k in prefs})
        out.update(extra)
        return out

    def _check_numbers(self, organization_id: int, data: Dict[str, Any]) -> tuple:
        """Item 381: a new or changed tax or company number has to be right. The settings pages send every number back, so one
        that didn't change is left alone. Returns the problems, and the fields checked here (the older patterns skip them)."""
        from app.core import company_numbers as numbers
        from app.modules.organizations.models import Organization

        fields = ("tax_number", "vat_number", "gst_number", "business_registration_number")
        if not any(data.get(f) for f in fields):
            return [], set()
        config = self.repo.get_by_organization(organization_id)
        org = self.db.get(Organization, organization_id)
        country = numbers.country_code(data.get("country") or getattr(config, "country", None) or getattr(org, "country", None))
        # What each box holds, by country. In Australia the registration box is labelled ABN, and GST is registered with the ABN.
        checked = {"GB": {"tax_number", "vat_number", "business_registration_number"}, "IN": {"tax_number", "gst_number"},
                   "AU": {"tax_number", "gst_number", "business_registration_number"}}.get(country, set())
        errors = []
        for field in fields:
            if data.get(field) and field in checked:
                try:
                    data[field] = numbers.checked(self.db, organization_id, data[field], country, old=getattr(config, field, None),
                                                  state=data.get("state") or getattr(org, "state", None),
                                                  company=country == "GB" and field == "business_registration_number")
                except BadRequestException as exc:
                    errors.append(f"{field}: {exc.message}")
        return errors, checked

    def update_configuration(
        self, organization_id: int, updated_by: int, may_edit_company: bool = True, **data: Any,
    ) -> BillingConfiguration:
        """`may_edit_company`: only an Org Admin changes the details shared with My Organization and the company record (item 382)."""
        logger.info("Updating billing configuration for organization_id=%s by user_id=%s, fields=%s", organization_id, updated_by, list(data.keys()))
        # These are required (non-null) in BillingConfigurationResponse: an
        # explicit null (a cleared field) stored NULL, failed the response with
        # a 500 and broke every later read. Null means "back to the default".
        for field in ("default_due_days", "payment_reminder_days_before",
                      "late_payment_fee_percentage", "late_payment_fee_flat", "dunning_level_count"):
            if field in data and data[field] is None:
                data[field] = CONFIGURATION_DEFAULTS[field]

        from app.modules.tax.identifier_crypto import is_masked, mask_or_none

        for _field in ENCRYPTED_NUMBER_FIELDS:
            if is_masked(data.get(_field)):
                data.pop(_field)      # a masked value echoed back by a form is never a new identifier
            elif isinstance(data.get(_field), str):
                data[_field] = data[_field].strip() or None
        if isinstance(data.get("invoice_watermark"), str):
            data["invoice_watermark"] = data["invoice_watermark"].strip() or None     # empty = automatic, by status
        from app.modules.organizations import company_details

        company_details.for_settings(self.db, self.repo.get_by_organization(organization_id) or self.get_configuration(organization_id) if not may_edit_company else None,
                                     data, may_edit=may_edit_company)
        errors, checked = self._check_numbers(organization_id, data)
        errors += self._validate_config_data({k: v for k, v in data.items() if k not in checked})
        if errors:
            logger.warning("Validation failed for organization_id=%s: %s", organization_id, errors)
            raise BadRequestException("Validation failed: " + "; ".join(errors))

        # Default Tax Rate (Tax / Invoicing settings): must be one of this
        # organization's own rates. line_tax only applies an own rate, so a
        # foreign id would be stored yet silently never applied.
        if data.get("default_tax_rate_id") is not None:
            from app.modules.billing.models import TaxRate
            owned = self.db.query(TaxRate.id).filter(
                TaxRate.id == data["default_tax_rate_id"], TaxRate.organization_id == organization_id,
            ).first()
            if owned is None:
                raise BadRequestException("Default tax rate not found. Choose one of your tax rates.")

        # An existing organization opts in to the document preferences the first
        # time one of them actually CHANGES (a save that re-sends the same values
        # must not change its invoices).
        from app.modules.billing.services.document_prefs import DOCUMENT_PREF_FIELDS

        current = self.repo.get_by_organization(organization_id)
        if current is None:
            current = self.get_configuration(organization_id)   # seeds it (new orgs apply the preferences)
        if current is not None and not getattr(current, "document_prefs_applied", False):
            def _norm(v):
                v = getattr(v, "value", v)
                return None if v == "" else v            # an empty text field and no value are the same setting
            if any(f in data and _norm(data[f]) != _norm(getattr(current, f, None)) for f in DOCUMENT_PREF_FIELDS):
                data["document_prefs_applied"] = True

        quotation_prefs = data.get("quotation_extra_settings")
        if isinstance(quotation_prefs, dict):
            data["quotation_extra_settings"] = self._clean_quotation_prefs(quotation_prefs)

        # ── Merge tax_preferences into tax_profiles JSON (Q1 resolution) ──────
        # tax_preferences carries frontend-only toggles (auto_calculation, filing_frequency,
        # requires_tax_id, etc.) that have no dedicated column.  We store them as a typed
        # entry inside the existing tax_profiles JSON list so no migration is needed.
        tax_preferences = data.pop("tax_preferences", None)
        if tax_preferences is not None:
            # Load current tax_profiles from the DB so we can do a safe merge.
            try:
                existing_config = self.repo.get_by_organization(organization_id)
                current_profiles: list = list(existing_config.tax_profiles or []) if existing_config else []
            except Exception:
                current_profiles = []

            # Merge: replace the "preferences" typed entry if it exists, else append.
            merged = [p for p in current_profiles if not (isinstance(p, dict) and p.get("type") == "preferences")]
            merged.append({"type": "preferences", "data": tax_preferences})
            data["tax_profiles"] = merged
            logger.info("Merged tax_preferences into tax_profiles for organization_id=%s", organization_id)

        # ── Merge raw tax_profiles writes by "type" instead of full-replace ────
        # Callers other than the tax_preferences path above (e.g. Tax Configuration's
        # jurisdictions/exemptions save) send tax_profiles directly. Writing that
        # straight through would silently wipe out any other typed entry already
        # stored in the same JSON column (e.g. the "preferences" entry above).
        # Merge by each incoming entry's "type" instead, same as the block above.
        elif isinstance(data.get("tax_profiles"), list):
            incoming_profiles = data["tax_profiles"]
            incoming_types = {p.get("type") for p in incoming_profiles if isinstance(p, dict) and p.get("type")}
            try:
                existing_config = self.repo.get_by_organization(organization_id)
                current_profiles = list(existing_config.tax_profiles or []) if existing_config else []
            except Exception:
                current_profiles = []
            preserved = [p for p in current_profiles if not (isinstance(p, dict) and p.get("type") in incoming_types)]
            data["tax_profiles"] = preserved + incoming_profiles
            logger.info("Merged incoming tax_profiles entries by type for organization_id=%s", organization_id)

        # ── Shallow-merge the subscription/payment settings-page fields ────
        # that have no dedicated column (Subscription Settings and Payment
        # Settings are almost entirely composed of these). Merging instead
        # of a full-replace protects against wiping previously-saved keys
        # if a caller ever sends a partial update.
        for blob_field in ("subscription_extra_settings", "payment_extra_settings", "pricing_extra_settings", "customer_extra_settings", "quotation_extra_settings"):
            incoming_blob = data.get(blob_field)
            if isinstance(incoming_blob, dict):
                from app.modules.billing.services import org_settings
                incoming_blob = org_settings.clean_blob(blob_field, incoming_blob)
                try:
                    existing_config = self.repo.get_by_organization(organization_id)
                    current_blob = dict(getattr(existing_config, blob_field, None) or {}) if existing_config else {}
                except Exception:
                    current_blob = {}
                current_blob.update(incoming_blob)
                if blob_field in REVIEWED_BLOBS:
                    current_blob[SETTINGS_REVIEW_KEY] = SETTINGS_REVIEW_VERSION
                data[blob_field] = current_blob

        # Home currency is the base (reporting) currency: one value, kept in step rather than edited twice.
        if data.get("base_currency") is not None:
            data["home_currency"] = data["base_currency"]

        # A flat penalty is a money amount in the base currency: refuse extra decimals (422) instead of storing them.
        _pen = data.get("penalty_settings")
        if isinstance(_pen, dict) and str(_pen.get("type") or "").lower() == "flat":
            from app.modules.billing.utils.currency_utils import check_amount_decimals
            check_amount_decimals(
                _pen.get("value"),
                data.get("base_currency") or data.get("default_currency") or self.get_default_currency(organization_id),
                "Flat penalty",
            )
        self._keep_fee_currencies(organization_id, current, data)
        # R2-15: the flat late fee and default credit limit are in the base currency: store them at its minor units.
        if data.get("late_payment_fee_flat") is not None or data.get("credit_limit") is not None:
            from app.modules.billing.utils.currency_utils import round_money
            base_cur = data.get("base_currency") or data.get("default_currency") or self.get_default_currency(organization_id)
            for _k in ("late_payment_fee_flat", "credit_limit"):
                if data.get(_k) is not None:
                    data[_k] = round_money(data[_k], base_cur)

        try:
            from app.modules.billing.services import logo_service
            if current is not None:
                logo_service.store_short(current)
            # Item 382: My Organization and the company record are saved with it, in the same commit.
            shared = {k: data[k] for k in company_details.SETTINGS_FIELDS if k in data}
            untouched = {k: getattr(current, k, None) or None for k in shared}
            also = company_details.follow(self.db, organization_id, updated_by, company_details.SETTINGS, untouched, shared) if current is not None else {}
            for k, v in shared.items():                      # the form sends every box back: an untouched one keeps what was just written
                if (v or None) == untouched[k] and getattr(current, k, None) != untouched[k]:
                    data[k] = getattr(current, k)
            config = self.repo.upsert(organization_id, updated_by=updated_by, **data)
            self.audit.log(
                organization_id, updated_by, BillingAuditAction.UPDATE,
                "BillingConfiguration", config.id,
                new_values={**{k: (mask_or_none(v) if k in ENCRYPTED_NUMBER_FIELDS else v) for k, v in data.items()}, **({"also_updated": also} if also else {})},
            )
            if data.get("timezone"):
                self._mirror_timezone(organization_id, updated_by, data["timezone"])
            if "logo_url" in data or "invoice_logo_url" in data:
                logo_service.drop_unused(self.db, organization_id, updated_by, config)
            from app.core import cache_service
            cache_service.invalidate_billing_config(organization_id)
            logger.info("Billing configuration updated successfully for organization_id=%s", organization_id)
            return config
        except Exception as e:
            logger.error("Failed to update billing configuration for organization_id=%s: %s", organization_id, str(e), exc_info=True)
            raise

    def _keep_fee_currencies(self, organization_id: int, current, data: dict) -> None:
        """A flat late fee belongs to the currency it was set in (item 101). A new amount is in the base currency; the same
        amount saved again keeps its currency; and when the base currency changes, amounts already set stay in the old one."""
        from decimal import Decimal

        from app.modules.billing.models import DunningLevel

        data.pop("late_payment_fee_currency", None)
        old_base = self.get_default_currency(organization_id)
        new_base = data.get("base_currency") or old_base
        new_base = getattr(new_base, "value", new_base)
        saved = Decimal(str(getattr(current, "late_payment_fee_flat", 0) or 0))
        saved_in = getattr(current, "late_payment_fee_currency", None) or old_base
        if data.get("late_payment_fee_flat") is not None and Decimal(str(data["late_payment_fee_flat"])) != saved:
            data["late_payment_fee_currency"] = new_base
        elif saved > 0:
            data["late_payment_fee_currency"] = saved_in
        if new_base != old_base:
            self.db.query(DunningLevel).filter(DunningLevel.organization_id == organization_id, DunningLevel.fee_amount > 0,
                                               DunningLevel.fee_currency.is_(None)).update(
                {DunningLevel.fee_currency: old_base}, synchronize_session=False)

    def _mirror_timezone(self, organization_id: int, actor_id: int, timezone: str) -> None:
        """The scheduler and the organization profile read Organization.timezone; the configuration's
        Timezone is the one the user edits, so the organization record follows it (audited)."""
        from app.modules.organizations.models import Organization

        org = self.db.query(Organization).filter(Organization.id == organization_id).first()
        if org is None or org.timezone == timezone:
            return
        old = org.timezone
        org.timezone = timezone
        self.db.commit()
        self.audit.log(organization_id, actor_id, BillingAuditAction.UPDATE, "Organization", org.id,
                       old_values={"timezone": old}, new_values={"timezone": timezone})

    def reset_configuration(self, organization_id: int, updated_by: int) -> BillingConfiguration:
        logger.info("Resetting billing configuration for organization_id=%s by user_id=%s", organization_id, updated_by)
        try:
            # The company's details are not a setting (item 382): a reset keeps them.
            from app.modules.organizations.company_details import SETTINGS_FIELDS

            current = self.repo.get_by_organization(organization_id)
            kept = {k: getattr(current, k) for k in SETTINGS_FIELDS if getattr(current, k, None)} if current is not None else {}
            config = self.repo.reset_to_defaults(
                organization_id, updated_by=updated_by, **{**CONFIGURATION_DEFAULTS, **kept},
            )
            self.audit.log(
                organization_id, updated_by, BillingAuditAction.UPDATE,
                "BillingConfiguration", config.id, new_values={"reset": True},
            )
            from app.modules.billing.services import logo_service
            logo_service.drop_unused(self.db, organization_id, updated_by, config)
            from app.core import cache_service
            cache_service.invalidate_billing_config(organization_id)
            logger.info("Billing configuration reset successfully for organization_id=%s, config_id=%s", organization_id, config.id)
            return config
        except Exception as e:
            logger.error("Failed to reset billing configuration for organization_id=%s: %s", organization_id, str(e), exc_info=True)
            raise

    def validate_configuration(self, organization_id: int) -> Dict[str, Any]:
        logger.info("Validating billing configuration for organization_id=%s", organization_id)
        config = self.get_configuration(organization_id)
        errors = []

        field_validators = {
            "billing_email": (config.billing_email, validate_email),
            "support_email": (config.support_email, validate_email),
            "billing_phone": (config.billing_phone, validate_phone),
            "website": (config.website, validate_website),
            "gst_number": (config.gst_number, validate_gst),
            "vat_number": (config.vat_number, validate_vat),
            "fiscal_year_start": (config.fiscal_year_start, validate_fiscal_year),
            "fiscal_year_end": (config.fiscal_year_end, validate_fiscal_year),
            "invoice_prefix": (config.invoice_prefix, validate_invoice_prefix),
            "quote_prefix": (config.quote_prefix, validate_invoice_prefix),
            "credit_note_prefix": (config.credit_note_prefix, validate_invoice_prefix),
            "refund_prefix": (config.refund_prefix, validate_invoice_prefix),
            "write_off_prefix": (config.write_off_prefix, validate_invoice_prefix),
        }

        for field, (value, validator) in field_validators.items():
            error = validator(value)
            if error:
                errors.append(f"{field}: {error}")

        if not config.default_currency:
            errors.append("default_currency is required")
        elif not validate_currency_code(config.default_currency.value if hasattr(config.default_currency, 'value') else config.default_currency):
            errors.append("default_currency: invalid currency code")

        if not config.language:
            errors.append("language is required")
        elif not validate_language_code(config.language):
            errors.append("language: invalid language code, falling back to English")

        if config.default_due_days is None or config.default_due_days < 0 or config.default_due_days > 365:
            errors.append("default_due_days must be between 0 and 365")

        result = {
            "valid": len(errors) == 0,
            "errors": errors,
            "field_count": len([c for c in BillingConfiguration.__table__.columns if hasattr(config, c.name)]),
        }
        logger.info("Validation result for organization_id=%s: valid=%s, errors=%d", organization_id, result["valid"], len(errors))
        return result

    def get_invoice_prefix(self, organization_id: int) -> str:
        config = self.get_configuration(organization_id)
        return config.invoice_prefix or "INV-"

    def get_quote_prefix(self, organization_id: int) -> str:
        config = self.get_configuration(organization_id)
        return config.quote_prefix or "QTE-"

    def get_default_currency(self, organization_id: int) -> str:
        from app.config import settings as _settings
        from app.core import cache_service
        key = f"billing:config:{organization_id}:currency"
        cached = cache_service.cache_get(key)
        if cached is not None:
            return str(cached)
        config = self.repo.get_currency_view(organization_id)
        if config is None:
            # No configuration row yet — lazily seed the full configuration so
            # the base currency is materialized from the organization identity.
            config = self.get_configuration(organization_id)
        # Prefer base_currency over default_currency as the authoritative org currency
        if hasattr(config, "base_currency") and config.base_currency:
            val = config.base_currency.value if hasattr(config.base_currency, 'value') else config.base_currency
            if val:
                result = str(val)
                cache_service.cache_set(key, result, ttl=_settings.REDIS_CONFIG_TTL)
                return result
        if hasattr(config, "default_currency") and config.default_currency:
            val = config.default_currency.value if hasattr(config.default_currency, 'value') else config.default_currency
            if val:
                result = str(val)
                cache_service.cache_set(key, result, ttl=_settings.REDIS_CONFIG_TTL)
                return result
        # Never a silent USD: an organization with no currency must choose one.
        raise CurrencyNotConfiguredError(
            "This organization has no currency configured. Choose one in Billing Configuration -> General."
        )

    def get_currency_symbol(self, organization_id: int) -> str:
        currency_code = self.get_default_currency(organization_id)
        return get_currency_symbol(currency_code)

    def get_payment_terms(self, organization_id: int) -> str:
        config = self.get_configuration(organization_id)
        return config.default_payment_terms.value if hasattr(config.default_payment_terms, 'value') else (config.default_payment_terms or "net_30")

    def get_exchange_rate_for_pair(
        self, organization_id: int, from_currency: str, to_currency: str,
    ) -> Dict[str, Any]:
        """Get exchange rate for a specific currency pair using ExchangeRateService."""
        from app.modules.billing.services.exchange_rate_service import ExchangeRateService
        svc = ExchangeRateService(self.db)
        rate, source, timestamp = svc.get_rate(organization_id, from_currency, to_currency)
        return {
            "from_currency": from_currency,
            "to_currency": to_currency,
            "rate": float(rate),
            "source": source,
            "timestamp": timestamp.isoformat() if timestamp else None,
        }

    def refresh_exchange_rates(
        self, organization_id: int, base_currency: Optional[str] = None,
        actor_id: Optional[int] = None, trigger: str = "manual",
    ) -> Dict[str, Any]:
        """Refresh exchange rates from the live API (audited)."""
        from app.modules.billing.services.exchange_rate_service import ExchangeRateService
        svc = ExchangeRateService(self.db)
        return svc.refresh_rates(organization_id, base_currency, actor_id=actor_id, trigger=trigger)

    def get_cached_exchange_rates(self, organization_id: int) -> Dict[str, Any]:
        """Get all cached exchange rates for an organization."""
        from app.modules.billing.services.exchange_rate_service import ExchangeRateService
        svc = ExchangeRateService(self.db)
        return svc.get_cached_rates(organization_id)

    def get_supported_currencies(self) -> List[str]:
        """Get list of currencies supported by the exchange rate API."""
        from app.modules.billing.services.exchange_rate_service import ExchangeRateService
        return ExchangeRateService.get_supported_currencies(None)


# NOTE (Phase 2): BillingSettingsService (and its backing BillingSettingRepository)
# was removed here — dead code confirmed via repo-wide search: nothing in the
# codebase ever instantiated it (no router, service, or task). This class
# wrapped the legacy `billing_settings` table, which is a separate, narrower
# configuration model than BillingConfiguration below. BillingConfigurationService
# is the sole live configuration layer for the whole billing module — every
# router and service already goes through it exclusively. The `billing_settings`
# table and its BillingSetting model are left untouched (schema preserved).
