"""Product Settings: Require SKU saves, reloads and blocks creation without a
code; the meter default unit applies only to new usage products without a
unit; the next-code preview shows what auto-numbering will hand out without
consuming a number."""

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import Product
from app.modules.billing.services.product_service import ProductService
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization


def _org(db, code):
    org = make_organization(db, code=code)
    BillingConfigurationService(db).get_configuration(org.id)
    return org


def _save(db, org_id, **values):
    BillingConfigurationService(db).update_configuration(org_id, 1, **values)
    db.expire_all()


def test_require_sku_saves_reloads_and_blocks_creation_without_a_code(db_session):
    org = _org(db_session, "SKU1")
    svc = ProductService(db_session)
    assert svc.create_product(org.id, 1, name="Auto").code == "PROD-00001"          # off: blank code is generated

    _save(db_session, org.id, require_sku="yes")
    reloaded = BillingConfigurationService(db_session).get_configuration(org.id)
    assert reloaded.require_sku == "yes"                                            # survived a reload
    with pytest.raises(BadRequestException, match="SKU / product code is required"):
        svc.create_product(org.id, 1, name="No code")
    assert svc.create_product(org.id, 1, name="With code", code="CUSTOM-1").code == "CUSTOM-1"
    assert db_session.query(Product).filter_by(organization_id=org.id).count() == 2  # the blocked one was not created

    _save(db_session, org.id, require_sku="no")
    assert svc.create_product(org.id, 1, name="Auto again").code == "PROD-00002"


def test_meter_default_unit_only_applies_to_new_usage_products_without_a_unit(db_session):
    org = _org(db_session, "UNIT1")
    svc = ProductService(db_session)
    existing = svc.create_product(org.id, 1, name="Old meter", is_usage_billable=True)   # created with the default "unit"
    _save(db_session, org.id, usage_billing_unit="gb")
    new_default = svc.create_product(org.id, 1, name="New meter", is_usage_billable=True)
    new_explicit = svc.create_product(org.id, 1, name="Explicit meter", is_usage_billable=True, unit_label="hour")
    plain = svc.create_product(org.id, 1, name="Not a meter")
    db_session.refresh(existing)
    assert existing.unit_label == "unit"                 # untouched by the later setting
    assert new_default.unit_label == "gb"                # new + no unit -> the default
    assert new_explicit.unit_label == "hour"             # an explicit unit wins
    assert not plain.unit_label                          # only usage products get a unit


def test_next_code_preview_matches_what_creation_hands_out_and_reserves_nothing(db_session):
    org = _org(db_session, "NEXT1")
    svc = ProductService(db_session)
    assert svc.peek_next_code(org.id) == {"next_code": "PROD-00001", "require_sku": False}
    assert svc.peek_next_code(org.id)["next_code"] == "PROD-00001"                  # peeking twice reserves nothing
    svc.create_product(org.id, 1, name="One", code="PROD-00001")                    # a typed code takes the number
    assert svc.peek_next_code(org.id)["next_code"] == "PROD-00002"                  # preview skips used codes
    created = svc.create_product(org.id, 1, name="Two")
    assert created.code == "PROD-00002"                                             # the preview was right

    _save(db_session, org.id, product_numbering_prefix="ITEM-", product_numbering_format="{PREFIX}{NUMBER}",
          require_sku="yes")
    assert svc.peek_next_code(org.id) == {"next_code": "ITEM-00003", "require_sku": True}   # the counter continues across a prefix change
