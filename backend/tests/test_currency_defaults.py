"""Default currencies come from the organization (registered currency, else its
country), never a silent USD; products default to the org's currency; and the
backfill for orgs stuck on the untouched USD default is dry-run first."""

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.models import BillingConfiguration, InvoiceStatus
from app.modules.billing.services.product_service import ProductService
from app.modules.billing.services.settings_service import BillingConfigurationService, CurrencyNotConfiguredError
from app.modules.organizations.models import Organization
from tests.conftest import make_customer, make_invoice, make_organization


def _org(db, code, currency="USD", country=None):
    org = make_organization(db, code=code)
    org.currency = currency
    org.country = country
    db.commit()
    return org


def test_new_org_gets_its_registered_currency_everywhere_including_products(db_session):
    org = _org(db_session, "CURINR", currency="INR", country="India")
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    assert config.base_currency.value == config.default_currency.value == config.home_currency.value == "INR"
    assert config.default_product_currency == "INR"
    assert "INR" in config.supported_currencies
    product = ProductService(db_session).create_product(org.id, 1, name="Widget")
    assert product.currency == "INR"                       # was the fixed default "USD"


def test_currency_is_derived_from_the_country_when_the_registered_one_is_unsupported(db_session):
    org = _org(db_session, "CURGB", currency="XXX", country="United Kingdom")
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    assert config.base_currency.value == "GBP" and config.default_product_currency == "GBP"


def test_unknown_currency_and_country_is_never_a_silent_usd(db_session):
    org = _org(db_session, "CURNONE", currency="XXX", country="Atlantis")
    with pytest.raises(CurrencyNotConfiguredError) as exc:
        BillingConfigurationService(db_session).get_configuration(org.id)
    assert isinstance(exc.value, BadRequestException) and "Choose" in str(exc.value.detail if hasattr(exc.value, "detail") else exc.value)
    assert db_session.query(BillingConfiguration).filter_by(organization_id=org.id).count() == 0   # nothing seeded as USD


def test_explicit_usd_is_respected(db_session):
    org = _org(db_session, "CURUSD", currency="USD", country="India")   # chose USD at registration
    config = BillingConfigurationService(db_session).get_configuration(org.id)
    assert config.base_currency.value == "USD" and config.default_product_currency == "USD"


def _stuck_on_usd(db, code, country="India"):
    """An org + configuration exactly as the old seeding left an Indian org."""
    org = _org(db, code, currency="USD", country=country)
    config = BillingConfigurationService(db).get_configuration(org.id)
    config.default_product_currency = "USD"
    config.updated_by = None
    db.commit()
    return org


def test_backfill_dry_run_lists_and_apply_changes_only_the_safe_orgs(db_session):
    from scripts.currency_defaults_backfill import apply_change, find_candidates

    safe = _stuck_on_usd(db_session, "BFSAFE")
    billed = _stuck_on_usd(db_session, "BFBILL")
    cust = make_customer(db_session, billed.id)
    make_invoice(db_session, billed.id, cust.id, status=InvoiceStatus.SENT, invoice_number="BF-1")
    chosen = _stuck_on_usd(db_session, "BFCHOSE")
    db_session.query(BillingConfiguration).filter_by(organization_id=chosen.id).update({"updated_by": 5})
    us = _stuck_on_usd(db_session, "BFUS", country="United States")
    db_session.commit()

    rows = {r["organization_id"]: r for r in find_candidates(db_session)}
    assert us.id not in rows                                           # USD country: nothing to fix
    assert rows[safe.id]["action"] == "would change" and rows[safe.id]["to"] == "INR"
    assert rows[billed.id]["action"] == "needs review" and "issued invoice" in rows[billed.id]["reason"]
    assert rows[chosen.id]["action"] == "needs review" and "saved by a user" in rows[chosen.id]["reason"]
    assert db_session.get(Organization, safe.id).currency == "USD"      # a listing changes nothing

    apply_change(db_session, safe.id, "INR")
    config = db_session.query(BillingConfiguration).filter_by(organization_id=safe.id).one()
    assert (config.base_currency.value, config.default_currency.value, config.default_product_currency) == ("INR", "INR", "INR")
    assert db_session.get(Organization, safe.id).currency == "INR"
    assert find_candidates(db_session, safe.id) == []                   # fixed: no longer listed
