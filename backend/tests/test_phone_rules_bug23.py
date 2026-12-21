"""BUG-23: phone fields accepted numbers of any length."""
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.phone_rules import PHONE_LENGTHS, phone_problem
from app.modules.auth.models import UserRole
from app.modules.auth.schemas import UserCreateRequest, UserResponse, UserUpdateRequest
from app.modules.billing.schemas import CustomerContactCreate, CustomerContactUpdate, CustomerUpdate
from app.modules.organizations.schemas import OrganizationBase, OrganizationUpdate
from app.modules.super_admin.schemas import SuperAdminUserInviteRequest

TOO_LONG = "+91 98765432109876543210"


@pytest.mark.parametrize("value", [
    None, "", "  ", "+91 98765 43210", "0091 98765 43210", "+91 098765 43210", "9876543210",
    "+1 (555) 123-4567", "+1.555.123.4567", "+44 20 7946 0000", "+44 (0)20 7946 0000",
    "+65 6123 4567", "+49 30 123456", "+39 06 1234 5678", "+971 50 123 4567", "+679 321 4567",
])
def test_real_numbers_are_accepted(value):
    assert phone_problem(value) is None


@pytest.mark.parametrize("value,part", [
    (TOO_LONG, "India (+91) phone numbers must have 10 digits"),
    ("+91 987654321", "India (+91)"),
    ("+1 555 123 45678", "(+1) phone numbers must have 10 digits"),
    ("+65 61234567890", "Singapore (+65)"),
    ("9876543210987", "at most 12 digits"),
    ("+679 1234567890123", "at most 15 digits"),
    ("12345", "valid phone number"),
    ("98765abcde", "valid phone number"),
    ("98+76543210", "valid phone number"),
    ("+91 98765" + " " * 30 + "43210", "valid phone number"),
])
def test_bad_numbers_are_explained(value, part):
    assert part in phone_problem(value)


@pytest.mark.parametrize("build", [
    lambda p: UserUpdateRequest(phone=p),
    lambda p: UserCreateRequest(email="a@example.com", first_name="A", last_name="B",
                                role=UserRole.BILLING_ADMIN, phone=p),
    lambda p: OrganizationBase(organization_name="Acme", phone=p),
    lambda p: OrganizationUpdate(phone=p),
    lambda p: SuperAdminUserInviteRequest(organization_id=1, email="a@example.com",
                                          role=UserRole.ORG_ADMIN, phone=p),
    lambda p: CustomerContactCreate(first_name="A", last_name="B", email="a@example.com", phone=p),
    lambda p: CustomerContactUpdate(phone=p),
    lambda p: CustomerContactUpdate(mobile=p),
    lambda p: CustomerUpdate(phone=p),
])
def test_every_phone_api_applies_the_rule(build):
    with pytest.raises(ValidationError, match="India"):
        build(TOO_LONG)
    build("+91 98765 43210")
    build("")


def test_saved_bad_numbers_do_not_block_reading_or_other_edits():
    assert "validate_phone" not in str(UserResponse.__pydantic_decorators__.field_validators)
    assert UserUpdateRequest(is_active=True).model_dump(exclude_unset=True) == {"is_active": True}


def test_frontend_uses_the_same_table():
    js = (Path(__file__).resolve().parents[2] / "frontend/src/utils/phone-rules.js").read_text(encoding="utf8")
    rows = re.findall(r'^  \["(\d+)", "([^"]+)", (\d+), (\d+)\],$', js, re.M)
    assert {c: (n, int(a), int(b)) for c, n, a, b in rows} == PHONE_LENGTHS


def test_billing_settings_refuse_a_phone_with_letters():
    """BUG-41: the settings save checks Billing Phone on the server too."""
    from app.modules.billing.services.settings_service import BillingConfigurationService

    check = BillingConfigurationService._validate_config_data
    assert any(e.startswith("billing_phone: ") for e in check(None, {"billing_phone": "11111111111xsssssss"}))
    assert check(None, {"billing_phone": "+91 98765 43210"}) == []
