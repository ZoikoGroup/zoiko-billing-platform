"""Pydantic contracts for the tax domain API (ZB-TAX-ARCH-001 §09)."""
import re
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.tax.enums import EntityTaxRegime


class _EntityFields(BaseModel):
    legal_name: Optional[str] = Field(None, max_length=255)
    display_name: Optional[str] = Field(None, max_length=255)
    legal_form: Optional[Literal["company", "llp", "partnership", "sole_trader", "other"]] = Field(
        None, description="A UK company or LLP needs its registered name on a VAT invoice; a sole trader or partnership may use a plain name")
    country_code: Optional[str] = Field(None, max_length=100, description="ISO 3166-1 alpha-2 (country names are normalized)")
    subdivision_code: Optional[str] = Field(None, max_length=6, description="ISO 3166-2 subdivision suffix, e.g. ON, NY")
    address_line1: Optional[str] = Field(None, max_length=255)
    address_line2: Optional[str] = Field(None, max_length=255)
    city: Optional[str] = Field(None, max_length=100)
    postal_code: Optional[str] = Field(None, max_length=20)
    timezone: Optional[str] = Field(None, max_length=100)
    primary_tax_id: Optional[str] = Field(None, max_length=100)
    primary_tax_id_type: Optional[str] = Field(None, max_length=50)
    registration_number: Optional[str] = Field(None, max_length=100)
    contact_email: Optional[str] = Field(None, max_length=255, description="Printed on this company's PDFs and emails")
    contact_phone: Optional[str] = Field(None, max_length=50, description="Printed on this company's PDFs and emails")
    is_merchant_of_record: Optional[bool] = None
    tax_regime: Optional[EntityTaxRegime] = None
    aggregate_turnover_band: Optional[Literal["upto_5cr", "above_5cr", "unknown"]] = Field(
        None, description="India: aggregate turnover band for the SAC digits rule (78/2020-CT). unknown keeps the 6-digit rule.")
    notes: Optional[str] = None

    @field_validator("contact_email")
    @classmethod
    def _contact_email(cls, value):
        value = (value or "").strip()
        if value and not re.fullmatch(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", value):
            raise ValueError("Enter one email address, for example accounts@example.com.")
        return value or None

    @field_validator("contact_phone")
    @classmethod
    def _contact_phone(cls, value):
        value = (value or "").strip()
        if value and not re.fullmatch(r"\+?[0-9 ().\-]{5,}", value):
            raise ValueError("Enter a phone number, for example +44 20 7946 0000.")
        return value or None


class SellerLegalEntityCreate(_EntityFields):
    entity_code: str = Field(..., min_length=1, max_length=50)
    legal_name: str = Field(..., min_length=1, max_length=255)
    is_default: bool = False


class SellerLegalEntityUpdate(_EntityFields):
    entity_code: Optional[str] = Field(None, min_length=1, max_length=50)
    expected_version: Optional[int] = Field(None, description="Optimistic concurrency check")


class SellerLegalEntityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_code: str
    legal_name: str
    display_name: Optional[str] = None
    legal_form: Optional[str] = None
    country_code: Optional[str] = None
    subdivision_code: Optional[str] = None
    address_line1: Optional[str] = None
    address_line2: Optional[str] = None
    city: Optional[str] = None
    postal_code: Optional[str] = None
    timezone: Optional[str] = None
    primary_tax_id: Optional[str] = Field(None, description="Masked (last 4 only); the full value is never returned")
    primary_tax_id_type: Optional[str] = None
    tax_id_from_registration: bool = False         # item 319: read-only here
    name_as_checked: Optional[dict] = None         # item 327: {name, place, checked_on} to offer
    address_as_checked: Optional[dict] = None      # item 342: {address, ours, place, checked_on, reason} to offer
    automatic_tax: bool = False                    # item 323: on automatic tax, or asking to move
    registration_number: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    is_merchant_of_record: bool
    tax_regime: EntityTaxRegime
    aggregate_turnover_band: str = "unknown"
    is_default: bool
    is_active: bool
    version: int
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @field_validator("primary_tax_id", mode="before")
    @classmethod
    def _mask_primary_tax_id(cls, value):
        from app.modules.tax.identifier_crypto import mask_identifier
        return mask_identifier(value) if value else None


class CheckedNameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)


class CheckedAddressRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    shown: str = Field(..., min_length=1, max_length=500, description="The address as it was offered")
    address_line1: str = Field(..., min_length=1, max_length=255)
    address_line2: Optional[str] = Field(None, max_length=255)
    city: str = Field(..., min_length=1, max_length=100)
    postal_code: str = Field(..., min_length=1, max_length=20)
    reason: str = Field(..., max_length=500)
    expected_version: int


class AddressCopyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    place: Literal["organization", "billing_settings"]
    shown: str = Field(..., min_length=1, max_length=800, description="The company's address as the page showed it")
    current: Optional[str] = Field(None, max_length=1500, description="The address of that place as the page showed it")


class SellerLegalEntityListResponse(BaseModel):
    items: List[SellerLegalEntityResponse]
    next_cursor: Optional[str] = None
