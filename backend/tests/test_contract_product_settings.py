"""Contract and Product Settings that were saved but never applied, now
wired: contract numbering / defaults / signatures and retainer gating."""

from datetime import date, timedelta

from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_customer, make_organization

TODAY = date.today()


def _config(db, org_id, **values):
    config = BillingConfigurationService(db).get_configuration(org_id)
    for k, v in values.items():
        setattr(config, k, v)
    db.commit()
    return config


def test_contract_settings_apply_on_create_and_activation(db_session):
    import pytest

    from app.core.exceptions import BadRequestException
    from app.modules.billing.services.contract_service import ContractService

    org = make_organization(db_session, code="CTRSET")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, default_contract_prefix="AGR-", contract_number_format="{PREFIX}{NUMBER}",
            default_notice_period_days=45, default_contract_term_days=180, auto_renew_default=True,
            default_renewal_term_days=90, default_terms_and_conditions="Net 30. Governing law: India.",
            require_customer_signature=True, require_org_signature=True)
    svc = ContractService(db_session)
    c = svc.create_contract(org.id, 1, cust.id, contract_name="Support", start_date=TODAY)
    assert c.contract_number == "AGR-00001"
    assert c.notice_period_days == 45 and c.end_date == TODAY + timedelta(days=180)
    assert c.auto_renew is True and c.renewal_term_days == 90
    assert c.notes == "Net 30. Governing law: India."

    with pytest.raises(BadRequestException):  # customer signature required
        svc.activate_contract(c.id, org.id, 1)
    c.signed_by_customer = True
    db_session.commit()
    svc.activate_contract(c.id, org.id, 1)
    db_session.refresh(c)
    assert c.signed_by_org is True  # activating is the org's signature


def test_retainer_products_need_the_setting(db_session):
    import pytest

    from app.core.exceptions import BadRequestException
    from app.modules.billing.services.product_service import ProductService

    org = make_organization(db_session, code="RETSET")
    _config(db_session, org.id, enable_retainers=False)
    with pytest.raises(BadRequestException):
        ProductService(db_session).create_product(org.id, 1, name="Monthly retainer", product_type="retainer")
    _config(db_session, org.id, enable_retainers=True)
    assert ProductService(db_session).create_product(org.id, 1, name="Monthly retainer", product_type="retainer").id


def test_contract_settings_round_trip_through_save(db_session):
    """Every field the Contract Settings page sends is kept by
    update_configuration (nothing silently dropped by a cleaner)."""
    org = make_organization(db_session, code="CTRSAVE")
    payload = dict(default_contract_prefix="AGR-", contract_number_format="C-{PREFIX}{NUMBER}",
                   auto_generate_contract_number=False, default_notice_period_days=15,
                   default_contract_term_days=730, auto_renew_default=True, default_renewal_term_days=180,
                   require_customer_signature=True, require_org_signature=False,
                   default_terms_and_conditions="Standard terms.")
    BillingConfigurationService(db_session).update_configuration(org.id, 1, **payload)
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    for key, value in payload.items():
        assert getattr(config, key) == value, key


def test_recording_customer_signature_unblocks_activation(db_session):
    """With "Require customer signature" on, ticking "Signed by customer" on
    the contract edit page (update_contract) records the signature and its
    time, after which the contract can be activated."""
    from app.modules.billing.services.contract_service import ContractService

    org = make_organization(db_session, code="CTRSIGN")
    cust = make_customer(db_session, org.id)
    _config(db_session, org.id, require_customer_signature=True, require_org_signature=True)
    svc = ContractService(db_session)
    c = svc.create_contract(org.id, 1, cust.id, contract_name="Support", start_date=TODAY)
    assert c.signed_at is None
    svc.update_contract(c.id, org.id, 1, signed_by_customer=True)
    db_session.refresh(c)
    assert c.signed_by_customer is True and c.signed_at is not None
    svc.activate_contract(c.id, org.id, 1)
    db_session.refresh(c)
    assert c.status.value == "active" and c.signed_by_org is True
