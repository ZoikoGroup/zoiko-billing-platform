"""BUG-38: organization names take no emojis or symbols such as @ and #.
Same cases as frontend/src/utils/organization-name.bug38.test.js."""
import pytest
from pydantic import ValidationError

from app.modules.auth.schemas import RegisterRequest
from app.modules.organizations.schemas import OrganizationBase, OrganizationUpdate

GOOD = ["Zoiko Test Org QA", "AT&T", "Moody\u2019s", "Yahoo!", "Smith & Co. (UK) Ltd", "3M", "A/S Norsk",
        "Société Générale", "टाटा मोटर्स", "株式会社日立"]
BAD = ["QA@@@@###", "Acme \U0001F60A", "Acme $", "Acme_1", "<b>Acme</b>", "Acme 1\ufe0f\u20e3", "&&&", "   "]


@pytest.mark.parametrize("name", GOOD)
def test_real_names_are_accepted(name):
    assert OrganizationUpdate(organization_name=name, legal_name=name).organization_name == name
    assert OrganizationBase(organization_name=name).organization_name == name


@pytest.mark.parametrize("name", BAD)
def test_symbols_and_emojis_are_refused_everywhere(name):
    for build in (
        lambda: OrganizationUpdate(organization_name=name),
        lambda: OrganizationUpdate(legal_name=name),
        lambda: OrganizationBase(organization_name=name),
        lambda: RegisterRequest(organization=name, name="Jane", email="jane@acme.com", password="StrongPass123!"),
    ):
        with pytest.raises(ValidationError):
            build()


def test_updates_without_a_name_and_cleared_legal_names_still_pass():
    assert OrganizationUpdate(city="Pune").model_dump(exclude_unset=True) == {"city": "Pune"}
    assert OrganizationUpdate(legal_name=None).legal_name is None
