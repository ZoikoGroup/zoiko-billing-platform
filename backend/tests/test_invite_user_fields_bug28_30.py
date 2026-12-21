"""BUG-28 / 29 / 30: Invite User accepted any text as a name, phone or email."""
import pytest
from pydantic import ValidationError

from app.modules.auth.models import UserRole
from app.modules.auth.schemas import UserCreateRequest, UserUpdateRequest
from app.modules.super_admin.schemas import SuperAdminUserInviteRequest

GOOD = dict(email="ada@example.com", first_name="Ada", last_name="Lovelace", role=UserRole.ORG_ADMIN, phone="")


@pytest.mark.parametrize("model,extra", [(UserCreateRequest, {}), (SuperAdminUserInviteRequest, {"organization_id": 1})])
@pytest.mark.parametrize("field,value", [
    ("first_name", "1111111"), ("first_name", "@@####sss"), ("first_name", "Ada\U0001F600"), ("first_name", "   "),
    ("last_name", "L0velace"), ("last_name", "..."),
    ("phone", "dsdadadad"), ("email", "1111111111111"), ("email", "ada@gmial.com"),
])
def test_invites_refuse_bad_values(model, extra, field, value):
    with pytest.raises(ValidationError):
        model(**{**GOOD, **extra, field: value})


@pytest.mark.parametrize("name", ["Ada", "O'Brien-M\u00fcller", "O\u2019Neil", "\u0930\u093f\u092f\u093e", "J. R.", "\u674e", "Mary Ann"])
def test_real_names_are_accepted(name):
    assert UserCreateRequest(**{**GOOD, "first_name": f" {name} "}).first_name == name


def test_editing_checks_names_too_but_only_when_sent():
    with pytest.raises(ValidationError):
        UserUpdateRequest(first_name="123")
    assert UserUpdateRequest(is_active=False).first_name is None


def test_platform_invite_names_stay_optional():
    assert SuperAdminUserInviteRequest(**{**GOOD, "organization_id": 1, "first_name": "", "last_name": ""}).first_name == ""
