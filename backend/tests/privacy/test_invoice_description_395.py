"""Item 395: customers read a product's Invoice description; its Description is internal."""
from datetime import date

import pytest

from app.modules.billing.models import Invoice, Product
from app.modules.billing.services.product_import_service import ProductImportService
from app.modules.billing.services.subscription_service import SubscriptionService
from tests.conftest import make_customer, make_organization, make_subscription, make_subscription_plan

INTERNAL = "Booster Lite 30GB. Source: website snapshot, pending commercial sign-off."
PRINTED = "Booster Lite 30GB SIM-only plan (12-month), per line per month"


def test_the_import_keeps_both_texts(db_session):
    org = make_organization(db_session, code="I395")
    data = (f'Name *,SKU / Code *,Type *,Description,Invoice Description\nBooster,B-1,service,"{INTERNAL}","{PRINTED}"\n'
            f'Plain,B-2,service,"{INTERNAL}",\n').encode()
    svc = ProductImportService(db_session)
    preview = svc.preview_import(file_bytes=data, filename="p.csv", column_map={}, organization_id=org.id)
    assert preview["valid"] == 2
    svc.confirm_import(session_id=preview["session_id"], organization_id=org.id, user_id=1, duplicate_strategy="skip")
    rows = {p.code: p for p in db_session.query(Product).filter(Product.organization_id == org.id)}
    assert (rows["B-1"].description, rows["B-1"].invoice_description) == (INTERNAL, PRINTED)
    assert rows["B-2"].description == INTERNAL and not rows["B-2"].invoice_description


@pytest.mark.parametrize("printed", [PRINTED, None, "  "])
def test_a_subscription_invoice_prints_the_invoice_description_and_never_the_internal_one(db_session, printed):
    org = make_organization(db_session, code="S395")
    customer, plan = make_customer(db_session, org.id, code="S395C"), make_subscription_plan(db_session, org.id, code="S395P")
    product = Product(organization_id=org.id, name="Booster", code="B-1", product_type="service", default_price=10, currency="USD",
                      description=INTERNAL, invoice_description=printed)
    db_session.add(product)
    db_session.flush()
    sub = make_subscription(db_session, org.id, customer.id, plan.id, next_billing_at=date.today())
    sub.product_id = product.id
    db_session.commit()
    SubscriptionService(db_session).generate_invoice(sub.id, org.id, created_by=1)
    line = db_session.query(Invoice).filter(Invoice.subscription_id == sub.id).one().items[0]
    assert "sign-off" not in line.description
    assert sub.subscription_number in line.description
    assert line.description.startswith(PRINTED if printed == PRINTED else "Subscription ")


def test_another_organizations_product_is_never_read(db_session):
    mine, other = make_organization(db_session, code="M395"), make_organization(db_session, code="O395")
    product = Product(organization_id=other.id, name="Theirs", code="T-1", product_type="service", default_price=1, currency="USD", invoice_description="Theirs")
    db_session.add(product)
    db_session.commit()
    assert SubscriptionService(db_session)._invoice_wording(mine.id, product.id) == ""
    assert SubscriptionService(db_session)._invoice_wording(other.id, product.id) == "Theirs"
