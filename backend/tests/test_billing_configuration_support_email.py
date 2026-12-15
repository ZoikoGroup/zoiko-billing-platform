"""BUG-04: Settings -> Organization Information -> Support Email must survive
Save + refresh. It used to have no column, so the update schema silently
dropped it and the field came back empty."""
import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.schemas import BillingConfigurationResponse, BillingConfigurationUpdate
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization


def test_support_email_round_trips_through_update_and_response(db_session):
    org = make_organization(db_session, code="SUPE1", name="Tata")
    svc = BillingConfigurationService(db_session)
    svc.seed_billing_configuration(org.id)

    payload = BillingConfigurationUpdate(support_email="help@tata.example").model_dump(exclude_unset=True)
    assert payload == {"support_email": "help@tata.example"}
    svc.update_configuration(org.id, updated_by=1, **payload)

    db_session.expire_all()
    reloaded = svc.get_configuration(org.id)
    assert reloaded.support_email == "help@tata.example"
    assert BillingConfigurationResponse.model_validate(reloaded).support_email == "help@tata.example"


def test_support_email_is_validated(db_session):
    org = make_organization(db_session, code="SUPE2", name="Tata2")
    svc = BillingConfigurationService(db_session)
    svc.seed_billing_configuration(org.id)
    with pytest.raises(BadRequestException):
        svc.update_configuration(org.id, updated_by=1, support_email="not-an-email")
