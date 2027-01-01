"""What an issued document keeps (item 358, 31 Dec 2026).

When an invoice, credit note or debit note is issued, the seller's details, the customer's details and the logo it prints are saved
with it, in the same transaction: if they cannot be saved, the document is not issued. From then on its PDF, its emails and the
public page read those, whatever is changed in Billing Settings, on the company or on the customer.

Facts are saved, not a finished PDF. The document builders read them through the same functions as before:

  of(db, document)              the saved details, or None: a draft, or a document issued before this, which reads today's details
  config(db, document, cfg)     Billing Settings as they were
  customer(db, document, row)   the customer as they were
  Issued.entity                 the issuing company as it was

India: the details are saved, but the documents still read today's until the Indian layout part is agreed with its owner.
ISSUED_DOCUMENTS_READ_LIVE=true makes every document read today's details again; they are still saved.
"""
import hashlib
import hmac
import logging
from datetime import datetime, timezone
from io import BytesIO
from types import SimpleNamespace
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.core.exceptions import ServiceUnavailableException

logger = logging.getLogger("zoiko_billing")

FORMAT_VERSION = 1
#: The design a VAT or GST invoice is issued with (item 397), kept in the saved seller details as "design". Details saved before it
#: have no number: those invoices keep the design they were sent with.
VAT_INVOICE_DESIGN = 2
MAX_LINKED_LOGO = 5 * 1024 * 1024

#: Billing Settings a document prints or is laid out by. How to pay (methods, payment notes) stays today's.
CONFIG_FIELDS = (
    "company_name", "billing_email", "billing_phone", "support_email", "website",
    "address_line1", "address_line2", "city", "state", "postal_code", "country",
    "business_registration_number", "gst_number", "vat_number", "pan_number", "tin_number",
    "document_prefs_applied", "tax_label", "tax_id_label", "tax_number", "show_tax_on_invoice",
    "invoice_footer", "invoice_terms", "invoice_terms_and_conditions", "invoice_watermark", "invoice_template", "invoice_pdf_template",
    "date_format", "base_currency", "currency_precision", "currency_symbol_position",
    "show_discount", "show_shipping", "show_tax_breakdown",
)
ENTITY_FIELDS = (
    "id", "organization_id", "legal_name", "display_name", "country_code", "subdivision_code", "address_line1", "address_line2", "city",
    "postal_code", "primary_tax_id", "primary_tax_id_type", "registration_number", "contact_email", "contact_phone", "tax_regime", "is_default",
)
CUSTOMER_FIELDS = (
    "id", "organization_id", "display_name", "company_name", "customer_type", "billing_address", "billing_country", "shipping_address",
    "email", "phone", "mobile", "gst_number", "vat_number", "tax_id", "tax_id_type", "pan", "customer_code",
)
_HELD = "_issued_details"


# ── reading ──────────────────────────────────────────────────────────────────────────────────────────────────────

def _thaw(model, saved: dict) -> dict:
    """The saved values as the model gives them: an enum column gives its enum again."""
    out = {}
    for name, value in saved.items():
        column = model.__table__.columns.get(name)
        enum_class = getattr(column.type, "enum_class", None) if column is not None else None
        out[name] = enum_class(value) if enum_class is not None and value is not None else value
    return out


class _Config:
    """Billing Settings as they were at issue; a setting no document prints reads through to today's."""

    def __init__(self, base, issued: "Issued"):
        self._base, self._issued, self._values = base, issued, issued.config_values

    @property
    def issued_details(self):
        return self._issued

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self._values:
            return self._values[name]
        if name in ("logo_url", "invoice_logo_url"):
            return self._issued.logo_address(company=name == "logo_url")
        if name == "organization_id":
            return self._issued.organization_id
        return getattr(self._base, name)


class Issued:
    """The saved details of one document."""

    def __init__(self, row, db: Optional[Session], logos: Optional[dict] = None):
        from app.modules.billing.models import BillingConfiguration, BillingCustomer
        from app.modules.tax.models import SellerLegalEntity

        if row.seller is None or row.buyer is None:
            # Never replaced by today's details: the document would silently say something else.
            raise ServiceUnavailableException("The details saved with this document can't be read right now. Please contact support.")
        self.row, self._db, self._logos = row, db, logos
        self.organization_id = row.organization_id
        seller = row.seller
        self.config_values = _thaw(BillingConfiguration, seller["settings"])
        self.organization = SimpleNamespace(**seller["organization"])
        self.entity = None
        if seller["company"] is not None:
            self.entity = SimpleNamespace(**_thaw(SellerLegalEntity, seller["company"]), gst_registered=seller["gst_registered"],
                                          organization_names=(self.organization.organization_name, self.organization.display_name))
        buyer = dict(row.buyer)
        tax_id = buyer.pop("registered_tax_id")
        self.customer = SimpleNamespace(**_thaw(BillingCustomer, buyer), registered_tax_id=SimpleNamespace(**tax_id) if tax_id else None)

    def _logo(self, company: bool):
        file_id = self.row.company_logo_file_id if company else self.row.logo_file_id
        if self._logos is not None:                                    # not saved yet
            return self._logos["company" if company else "document"]
        if file_id is None:
            return None
        from app.modules.billing.document_snapshot_models import DocumentLogoFile

        return self._db.query(DocumentLogoFile).filter(DocumentLogoFile.id == file_id,
                                                       DocumentLogoFile.organization_id == self.organization_id).first()

    def logo_bytes(self) -> Optional[bytes]:
        file = self._logo(company=False)
        return file.content if file is not None else None

    def logo_address(self, company: bool) -> Optional[str]:
        from app.modules.billing.services.logo_service import address

        file = self._logo(company)
        return address(file) if file is not None else None

    @property
    def reads_live(self) -> bool:
        """India, until its layout part is agreed."""
        from app.modules.auth.country_currency import resolve_country_code

        country = (self.entity.country_code if self.entity is not None else None) or self.config_values.get("country") or ""
        return (resolve_country_code(country) if country else None) == "IN"


def _column(document) -> Optional[str]:
    from app.modules.billing.debit_note_models import DebitNote
    from app.modules.billing.models import CreditNote, Invoice

    return next((c for m, c in ((Invoice, "invoice_id"), (CreditNote, "credit_note_id"), (DebitNote, "debit_note_id")) if isinstance(document, m)), None)


def of(db: Optional[Session], document) -> Optional[Issued]:
    from app.config import settings
    from app.modules.billing.document_snapshot_models import DocumentIssuerSnapshot as Row

    column = _column(document)
    if column is None or settings.ISSUED_DOCUMENTS_READ_LIVE:
        return None
    held = document.__dict__.get(_HELD)
    if held is None:
        db = db or object_session(document)
        status = str(getattr(document.status, "value", document.status) or "").lower()
        if db is None or document.id is None or status == "draft":
            return None
        with db.no_autoflush:
            row = db.query(Row).filter(getattr(Row, column) == document.id, Row.organization_id == document.organization_id).first()
        if row is None:
            return None
        held = Issued(row, db)
        document.__dict__[_HELD] = held
    return None if held.reads_live else held


def saved_marks(db: Optional[Session], document) -> Optional[dict]:
    """{"design", "test_document"} saved when it was issued, or None for a draft and for a document issued before details were
    saved. Read also while ISSUED_DOCUMENTS_READ_LIVE is on: that switch is about the details, not the design."""
    from app.modules.billing.document_snapshot_models import DocumentIssuerSnapshot as Row

    column = _column(document)
    if column is None:
        return None
    held = document.__dict__.get(_HELD)
    if held is not None:
        seller = held.row.seller
    else:
        db = db or object_session(document)
        status = str(getattr(document.status, "value", document.status) or "").lower()
        if db is None or document.id is None or status == "draft":
            return None
        with db.no_autoflush:
            row = db.query(Row).filter(getattr(Row, column) == document.id, Row.organization_id == document.organization_id).first()
        if row is None:
            return None
        seller = row.seller or {}
    return {"design": seller.get("design") or 1, "test_document": bool(seller.get("test_document"))}


def config(db: Optional[Session], document, org_config):
    if getattr(org_config, "_base", None) is not None or isinstance(org_config, _Config):
        return org_config                                              # already the document's own
    saved = of(db, document)
    return org_config if saved is None else _Config(org_config, saved)


def customer(db: Optional[Session], document, row):
    saved = of(db, document)
    return row if saved is None else saved.customer


def registered_tax_id(db: Optional[Session], organization_id: Optional[int], row):
    """The customer's current number in the tax-ID register: the one of the day of issue for a saved customer."""
    if "registered_tax_id" in getattr(row, "__dict__", {}):
        return row.registered_tax_id
    if db is None or not organization_id or getattr(row, "id", None) is None:
        return None
    from app.modules.tax.models import CustomerTaxId

    return (db.query(CustomerTaxId)
            .filter(CustomerTaxId.organization_id == organization_id, CustomerTaxId.customer_id == row.id,
                    CustomerTaxId.superseded_at.is_(None))
            .order_by(CustomerTaxId.id.desc()).first())


# ── saving ───────────────────────────────────────────────────────────────────────────────────────────────────────

def _settings_of(db: Session, organization_id: int):
    """Billing Settings without a commit: get_configuration() commits when it makes an organization's first ones, and that would store
    the new status before the details are saved."""
    from app.modules.billing.services.settings_service import BillingConfigurationService

    return BillingConfigurationService(db).seed_billing_configuration(organization_id)


def _freeze(row, fields) -> dict:
    return {f: getattr(v := getattr(row, f, None), "value", v) for f in fields}


def _fetch(url: str) -> Optional[tuple]:
    """A logo that is only a link: the picture as this server writes it again, or None. A dead link never stops an invoice."""
    from PIL import Image

    from app.modules.billing.services.logo_service import MAX_PIXELS, MAX_SIDE

    try:
        import httpx

        answer = httpx.get(url, timeout=5.0, follow_redirects=True)
        answer.raise_for_status()
        if len(answer.content) > MAX_LINKED_LOGO:
            return None
        image = Image.open(BytesIO(answer.content))
        if image.width * image.height > MAX_PIXELS:
            return None
        kind = "JPEG" if image.format == "JPEG" else "PNG"
        image = image.convert("RGB" if kind == "JPEG" else "RGBA")
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        out = BytesIO()
        image.save(out, format=kind, **({"quality": 90} if kind == "JPEG" else {}))
        return out.getvalue(), "image/jpeg" if kind == "JPEG" else "image/png"
    except Exception as exc:  # noqa: BLE001 - whatever is wrong with the link, the document prints without a logo
        logger.info("Logo link could not be read when a document was issued: %s", type(exc).__name__)
        return None


def _token(organization_id: int, sha256: str) -> str:
    """The same for the same picture, so two documents issued at once agree on it; nobody can work it out without the key."""
    from app.config import settings

    return hmac.new(settings.BILLING_SECRET_KEY.encode(), f"document-logo|{organization_id}|{sha256}".encode(), hashlib.sha256).hexdigest()


def _picture(db: Session, organization_id: int, url: Optional[str]):
    from app.modules.billing.document_snapshot_models import DocumentLogoFile
    from app.modules.billing.services import logo_service

    if not url:
        return None
    token = logo_service.token_of(url)
    if token is not None:
        row = logo_service.by_token(db, token)
        found = (row.content, row.media_type) if row is not None and row.organization_id == organization_id else None
    else:
        found = _fetch(url)
    if found is None:
        return None
    content, media_type = found
    sha = hashlib.sha256(content).hexdigest()
    mine = db.query(DocumentLogoFile).filter(DocumentLogoFile.organization_id == organization_id, DocumentLogoFile.sha256 == sha).first()
    return mine or DocumentLogoFile(organization_id=organization_id, token=_token(organization_id, sha), sha256=sha, media_type=media_type, content=content,
                            size_bytes=len(content), created_at=datetime.now(timezone.utc))


def logos(db: Session, organization_id: int) -> dict:
    """Both logos of today. A linked one is fetched here (at most 5 seconds), so a caller that is about to lock something others
    wait for can do this first."""

    settings_ = _settings_of(db, organization_id)
    printed, company = settings_.invoice_logo_url or settings_.logo_url, settings_.logo_url
    first = _picture(db, organization_id, printed)
    return {"document": first, "company": first if company == printed else _picture(db, organization_id, company),
            "state": {"document": "saved" if first is not None else "unavailable" if printed else "none"}}


def take(db: Session, document, pictures: Optional[dict] = None) -> Issued:
    """Today's details, held on the document but not saved yet: an invoice that is issued by its own email is marked issued only
    after the email went out, and that email must already carry the details that are saved."""
    from app.modules.billing.document_snapshot_models import DocumentIssuerSnapshot
    from app.modules.billing.models import BillingCustomer
    from app.modules.billing.services import au_gst_document as au
    from app.modules.billing.services.uk_vat_document import _entity
    from app.modules.organizations.models import Organization

    drop(document)
    organization_id = document.organization_id
    settings_ = _settings_of(db, organization_id)
    pictures = pictures or logos(db, organization_id)
    entity = _entity(db, organization_id, document, live=True)
    org = db.query(Organization.organization_name, Organization.display_name, Organization.tax_no).filter(Organization.id == organization_id).first()
    who = db.query(BillingCustomer).filter(BillingCustomer.id == document.customer_id, BillingCustomer.organization_id == organization_id).first()
    if who is None:
        raise ServiceUnavailableException("The customer of this document could not be read, so it was not issued. Please try again.")
    tax_id = registered_tax_id(db, organization_id, who)
    seller = {
        "settings": _freeze(settings_, CONFIG_FIELDS),
        "company": _freeze(entity, ENTITY_FIELDS) if entity is not None else None,
        "gst_registered": au.registered_for_gst(db, organization_id, entity) if entity is not None and entity.country_code == "AU" else False,
        "organization": {"organization_name": org.organization_name, "display_name": org.display_name, "tax_no": org.tax_no},
        "logo": pictures["state"]["document"],
    }
    from app.modules.billing.services.vat_invoice import is_test_document_organization

    seller["design"], seller["test_document"] = VAT_INVOICE_DESIGN, is_test_document_organization(db, organization_id)      # item 397
    from app.modules.tax.company_name import real

    seller["settings"]["company_name"] = real(settings_.company_name) or None        # item 366: "NA" is saved as no name
    if entity is not None:
        seller["company"].update(legal_name=real(entity.legal_name), display_name=real(entity.display_name))
    buyer = {**_freeze(who, CUSTOMER_FIELDS),
             "registered_tax_id": {"id_type": tax_id.id_type, "country_code": tax_id.country_code, "value_raw": tax_id.value_raw} if tax_id is not None else None}
    row = DocumentIssuerSnapshot(organization_id=organization_id, format_version=FORMAT_VERSION, seller=seller, buyer=buyer,
                                 taken_at=datetime.now(timezone.utc), **{_column(document): document.id})
    held = Issued(row, db, pictures)
    document.__dict__[_HELD] = held
    return held


def drop(document) -> None:
    """The document was not issued after all: it reads today's details again."""
    document.__dict__.pop(_HELD, None)


def _stored(db: Session, file):
    """The picture's row: the one this organization already has, or this one."""
    from app.modules.billing.document_snapshot_models import DocumentLogoFile

    if file is None:
        return None
    mine = db.query(DocumentLogoFile).filter(DocumentLogoFile.organization_id == file.organization_id, DocumentLogoFile.sha256 == file.sha256)
    found = mine.first()
    if found is None:
        try:
            with db.begin_nested():
                db.add(file)
                db.flush()
            return file.id
        except IntegrityError:                                         # another document was issued with it at the same moment
            found = mine.first()
            if found is None:
                raise
    return found.id


def save(db: Session, document) -> None:
    """In the caller's transaction, together with the new status. An error here undoes the issue."""
    held = document.__dict__[_HELD]
    pictures = held._logos
    held.row.logo_file_id = _stored(db, pictures["document"])
    held.row.company_logo_file_id = held.row.logo_file_id if pictures["company"] is pictures["document"] else _stored(db, pictures["company"])
    db.add(held.row)
    db.flush()
    drop(document)                                                     # from here on it is read from the database, like for everybody


def keep(db: Session, document, pictures: Optional[dict] = None) -> None:
    """take() and save() in one: for every way of issuing where nothing is sent in between."""
    try:
        take(db, document, pictures)
        save(db, document)
    except Exception:
        db.rollback()                          # never issued without its details, also when the caller goes on with the next one
        drop(document)
        raise
