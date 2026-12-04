"""Tax Settings "Default Tax Rate" (BillingConfiguration.default_tax_rate_id):
saved through update_configuration, applied by line_tax to new lines, and
only one of the organization's own rates can be saved (a foreign id would be
stored yet never applied, since line_tax only applies an own rate)."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingConfiguration, TaxRate, TaxType
from app.modules.billing.services.line_tax import default_line_tax
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization

TODAY = date.today()


def _rate(db, org_id, code, rate="18", is_default=False):
    r = TaxRate(organization_id=org_id, name=code, code=code, jurisdiction="IN", rate=rate,
                tax_type=list(TaxType)[0], effective_from=TODAY - timedelta(days=30),
                is_default=is_default, is_active=True)
    db.add(r)
    db.flush()
    return r


def _saved_id(db, org_id):
    return db.query(BillingConfiguration.default_tax_rate_id).filter(
        BillingConfiguration.organization_id == org_id).scalar()


def test_default_rate_saves_applies_and_clears(db_session):
    org = make_organization(db_session, code="TXS1")
    flagged = _rate(db_session, org.id, "FLAG", rate="5", is_default=True)
    chosen = _rate(db_session, org.id, "CHOSEN", rate="18")
    db_session.commit()
    svc = BillingConfigurationService(db_session)

    svc.update_configuration(org.id, updated_by=1, default_tax_rate_id=chosen.id)
    assert _saved_id(db_session, org.id) == chosen.id
    resolved = default_line_tax(db_session, org.id, None, "INR")
    assert resolved["tax_rate_id"] == chosen.id and resolved["tax_percentage"] == Decimal("18")

    # None clears it: lines fall back to the rate flagged default.
    svc.update_configuration(org.id, updated_by=1, default_tax_rate_id=None)
    assert _saved_id(db_session, org.id) is None
    assert default_line_tax(db_session, org.id, None, "INR")["tax_rate_id"] == flagged.id


def test_another_organizations_rate_is_rejected(db_session):
    org = make_organization(db_session, code="TXS2")
    other = make_organization(db_session, code="TXS3")
    foreign = _rate(db_session, other.id, "FOREIGN")
    db_session.commit()
    svc = BillingConfigurationService(db_session)

    with pytest.raises(BadRequestException):
        svc.update_configuration(org.id, updated_by=1, default_tax_rate_id=foreign.id)
    with pytest.raises(BadRequestException):
        svc.update_configuration(org.id, updated_by=1, default_tax_rate_id=999999)
    assert _saved_id(db_session, org.id) is None
