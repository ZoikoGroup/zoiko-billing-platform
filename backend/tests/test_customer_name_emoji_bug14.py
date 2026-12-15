"""BUG-14: customer name fields (company, display, legal, contact first/last)
reject emoji, through the API schemas and both import paths, while real names
in any script and normal business punctuation still pass."""

import io

import pytest
from pydantic import ValidationError

from app.modules.billing.models import BillingCustomer
from app.modules.billing.schemas import (
    CustomerContactCreate, CustomerContactUpdate, CustomerCreate, CustomerUpdate,
)
from app.modules.billing.services.customer_import_service import CustomerImportService
from app.modules.billing.services.customer_service import CustomerService
from app.modules.billing.utils.validators import contains_emoji

SMILE = "\U0001F60A"
JOY = "\U0001F602"
FLAG_IN = "\U0001F1EE\U0001F1F3"
THUMB_TONE = "\U0001F44D\U0001F3FD"
KEYCAP_ONE = "1" + chr(0xFE0F) + chr(0x20E3)
HEART = chr(0x2764) + chr(0xFE0F)
FAMILY_ZWJ = "\U0001F468" + chr(0x200D) + "\U0001F469" + chr(0x200D) + "\U0001F467"

EMOJI_NAMES = [
    "Aster Technologies Private Limited" + SMILE + JOY,
    FLAG_IN + " India Exports",
    "Team " + THUMB_TONE,
    KEYCAP_ONE + " Solutions",
    "Love " + HEART,
    "Family " + FAMILY_ZWJ + " Ltd",
    chr(0x2600) + " Sunshine",
]

VALID_NAMES = [
    "Aster Technologies Private Limited",
    "AT&T (India) Pvt. Ltd., R&D / Ops - O'Brien",
    "ताता कंसल्टेंसी",  # Hindi
    "华为技术有限公司",  # Chinese
    "Café Société Générale",  # accented Latin
    "क्" + chr(0x200D) + "ष",  # Devanagari with a standalone ZWJ
    "Acme® Corp™ © 2026",  # (R) TM (c) text marks
]


@pytest.mark.parametrize("name", EMOJI_NAMES)
def test_contains_emoji_detects_emoji(name):
    assert contains_emoji(name)


@pytest.mark.parametrize("name", VALID_NAMES)
def test_contains_emoji_allows_real_names(name):
    assert not contains_emoji(name)


@pytest.mark.parametrize("field,label", [
    ("company_name", "Company name"),
    ("display_name", "Display name"),
    ("legal_name", "Legal name"),
    ("first_name", "First name"),
    ("last_name", "Last name"),
])
def test_customer_create_rejects_emoji_in_name_fields(field, label):
    data = {"company_name": "Aster", "display_name": "Aster", field: "Aster " + SMILE}
    with pytest.raises(ValidationError) as exc:
        CustomerCreate(**data)
    assert f"{label} can't contain emojis" in str(exc.value)


@pytest.mark.parametrize("field", ["company_name", "display_name", "legal_name", "first_name", "last_name"])
def test_customer_update_rejects_emoji_in_name_fields(field):
    with pytest.raises(ValidationError) as exc:
        CustomerUpdate(**{field: "Aster Technologies Private Limited" + SMILE + JOY})
    assert "can't contain emojis" in str(exc.value)


@pytest.mark.parametrize("name", VALID_NAMES)
def test_customer_schemas_accept_real_names(name):
    c = CustomerCreate(company_name=name, display_name=name, legal_name=name, first_name=name, last_name=name)
    assert c.company_name == name
    assert CustomerUpdate(company_name=name, display_name=name).company_name == name


def test_customer_update_allows_omitted_or_null_names():
    assert CustomerUpdate(email="a@b.co").company_name is None
    assert CustomerUpdate(legal_name=None).legal_name is None


@pytest.mark.parametrize("schema", [CustomerContactCreate, CustomerContactUpdate])
@pytest.mark.parametrize("field,label", [("first_name", "First name"), ("last_name", "Last name")])
def test_contact_schemas_reject_emoji(schema, field, label):
    data = {"first_name": "Riya", "last_name": "Shah", "email": "riya@example.com", field: "Riya" + SMILE}
    with pytest.raises(ValidationError) as exc:
        schema(**data)
    assert f"{label} can't contain emojis" in str(exc.value)


def test_contact_schema_accepts_non_latin_names():
    c = CustomerContactCreate(first_name="रिया", last_name="O'Brien-Müller", email="r@example.com")
    assert c.first_name == "रिया"


@pytest.fixture()
def import_org(db_session):
    from app.modules.commercial.enums import EntitlementValueType
    from tests.test_commercial_entitlements import _org_with_active_subscription, _plan_with_entitlement

    plan, _ = _plan_with_entitlement(
        db_session, "EMOJIPKG", "billing.customer.max", None, value_type=EntitlementValueType.INTEGER,
    )
    org, _, _ = _org_with_active_subscription(db_session, "EMOJIORG", plan)
    return org


def test_import_wizard_flags_emoji_name_rows(db_session, import_org):
    service = CustomerImportService(db_session)
    csv_bytes = (
        "Company Name *,Display Name,Email\n"
        "Good Corp,Good,good@example.com\n"
        f"Aster Technologies{SMILE},Aster,aster@example.com\n"
        f"Plain Co,Plain{JOY},plain@example.com\n"
    ).encode("utf-8")
    res = service.preview_import(
        file_bytes=csv_bytes, filename="c.csv", column_map={},
        organization_id=import_org.id, duplicate_strategy="skip",
    )
    assert res["total"] == 3
    assert res["valid"] == 1
    assert res["invalid"] == 2
    messages = repr(res)
    assert "Company Name can't contain emojis" in messages
    assert "Display Name can't contain emojis" in messages

    conf = service.confirm_import(
        session_id=res["session_id"], organization_id=import_org.id, user_id=1, duplicate_strategy="skip",
    )
    assert conf["imported"] == 1
    names = [c.company_name for c in db_session.query(BillingCustomer).filter_by(organization_id=import_org.id)]
    assert names == ["Good Corp"]


def test_legacy_import_skips_emoji_name_rows(db_session, import_org):
    csv_text = "\n".join([
        "customer_code,company_name,email",
        "C1,Acme Corp,billing@acme.test",
        f"C2,Aster{SMILE},aster@acme.test",
    ])
    result = CustomerService(db_session).import_customers(import_org.id, 1, [io.BytesIO(csv_text.encode("utf-8"))])
    assert result["imported"] == 1 and result["skipped"] == 1
    assert any("Company name can't contain emojis" in e for e in result["errors"])
    names = [c.company_name for c in db_session.query(BillingCustomer).filter_by(organization_id=import_org.id)]
    assert names == ["Acme Corp"]
