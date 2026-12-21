"""BUG-39: an organization email must be one that can receive mail. DNS answers
are supplied here; no test touches the network."""
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.core import email_domain
from app.core.exceptions import BadRequestException
from app.modules.organizations.router import update_my_organization
from app.modules.organizations.schemas import OrganizationBase, OrganizationUpdate
from tests.conftest import make_org_admin, make_organization

MX = [SimpleNamespace(exchange="mail.example.")]
NULL_MX = [SimpleNamespace(exchange=".")]


def _dns(monkeypatch, answers):
    def records(domain, kind):
        answer = answers.get(kind, [])
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(email_domain, "_records", records)


@pytest.mark.parametrize("answers, refused", [
    ({"MX": MX}, False),
    ({"MX": [], "A": ["1.2.3.4"]}, False),       # mail goes to the domain's own address
    ({"MX": [], "A": [], "AAAA": ["::1"]}, False),
    ({"MX": []}, True),                          # ggg.com: registered, nothing published
    ({"MX": None}, True),                        # no such domain
    ({"MX": NULL_MX}, True),                     # says it takes no mail
    ({"MX": TimeoutError()}, False),             # DNS down: never block the user
    ({"MX": [], "A": TimeoutError()}, False),
])
def test_only_a_clear_no_refuses_the_domain(monkeypatch, answers, refused):
    _dns(monkeypatch, answers)
    assert email_domain.domain_cannot_receive_email("ggg.com") is refused


@pytest.mark.parametrize("email", ["shreyasa@", "shreyasa@ggmail.com", "shreyasa@g.com"])
def test_schemas_refuse_malformed_and_misspelled_addresses(email):
    with pytest.raises(ValidationError):
        OrganizationUpdate(email=email)
    with pytest.raises(ValidationError):
        OrganizationBase(organization_name="Acme", email=email)


def test_update_refuses_a_dead_domain_but_leaves_a_saved_one_alone(db_session, monkeypatch):
    org = make_organization(db_session, code="BUG39")
    admin = make_org_admin(db_session, org.id, email="admin39@example.com")
    org.email = "old@ggg.com"
    db_session.commit()
    _dns(monkeypatch, {"MX": []})

    with pytest.raises(BadRequestException) as exc:
        update_my_organization(data=OrganizationUpdate(email="shreyasa@ggg.com"), current_user=admin, db=db_session)
    assert "ggg.com can't receive mail" in exc.value.message
    db_session.refresh(org)
    assert org.email == "old@ggg.com"

    # An address saved before this rule doesn't block other changes, and can be cleared.
    update_my_organization(data=OrganizationUpdate(email="old@ggg.com", city="Pune"), current_user=admin, db=db_session)
    update_my_organization(data=OrganizationUpdate(email=None), current_user=admin, db=db_session)
    db_session.refresh(org)
    assert (org.city, org.email) == ("Pune", None)
