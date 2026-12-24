"""UK Part D, D4 "Found today": (1) creating a customer does not create a tax address; (2) migration readiness must
count only a confirmed (structured) tax address, never the free-text billing country alone."""
from app.modules.billing.services.customer_service import CustomerService
from app.modules.tax import tenant_migration as tm
from app.modules.tax.models import CustomerTaxAddress
from tests.test_tax_phase3a_governed import w  # noqa: F401
from tests.test_tenant_regime_migration import m  # noqa: F401


def _new_customer(m, country="United Kingdom"):
    return CustomerService(m["db"]).create_customer(
        m["org"].id, m["maker"].id, company_name="Found Today Ltd", display_name="Found Today Ltd",
        email="found.today@buyer.example", billing_country=country, billing_address="1 Test Street, London")


def test_creating_a_customer_does_not_create_a_tax_address(m):
    c = _new_customer(m)
    assert m["db"].query(CustomerTaxAddress).filter(CustomerTaxAddress.customer_id == c.id).count() == 0


def test_readiness_does_not_treat_a_billing_country_alone_as_a_tax_address(m):
    c = _new_customer(m)
    by = {i["key"]: i for i in tm.readiness(m["db"], m["org"].id, m["entity"].id)["items"]}
    item = by["customers_tax_location"]
    assert item["status"] == "warning"                       # still only a warning, never a blocker
    assert c.display_name in item["examples"]
