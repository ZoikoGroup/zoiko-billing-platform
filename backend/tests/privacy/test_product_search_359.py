"""Items 359-361: GET /billing/products, what the product picker asks: words anywhere in the name, SKU or category, any case,
from the first letter, in one currency, page by page."""
import pytest

from app.modules.billing.models import Product, ProductCategory
from tests.test_commercial_trial_conversion import _trial_setup


@pytest.fixture()
def client(db_session, client_for):
    user = _trial_setup(db_session, code="PICK359")[1]
    org_id = user.organization_id
    support = ProductCategory(organization_id=org_id, name="Help desk", code="HELP", is_active=True)
    db_session.add(support)
    db_session.flush()
    for name, code, currency, category in [("Site survey", "A-1", "INR", None), ("Consulting", "XS-2", "INR", None), ("Monthly plan", "B-3", "INR", support.id),
                                           ("Laptop", "C-4", "GBP", None), ("100% cotton", "D_5", "INR", None)]:
        db_session.add(Product(organization_id=org_id, name=name, code=code, currency=currency, category_id=category, default_price=10, is_active=True))
    db_session.commit()
    return client_for(user)


def _names(client, **params):
    r = client.get("/billing/products", params={"is_active": True, "per_page": 20, **params})
    assert r.status_code == 200, r.text
    return {p["name"] for p in r.json()["items"]}


@pytest.mark.parametrize("term,names", [
    ("s", {"Site survey", "Consulting", "Monthly plan"}), ("S", {"Site survey", "Consulting", "Monthly plan"}),       # name, SKU or category
    ("SURV", {"Site survey"}), ("xs-", {"Consulting"}), ("help d", {"Monthly plan"}), ("  survey ", {"Site survey"}),
    ("%", {"100% cotton"}), ("_", {"100% cotton"}), ("zzz", set()),
])
def test_words_anywhere_in_name_sku_or_category(client, term, names):
    assert _names(client, search_term=term) == names


def test_the_other_ways_to_list_search_the_same(client):
    assert _names(client, search_term="help", status="all") == _names(client, search_term="help", status="active") == {"Monthly plan"}


def test_one_currency(client):
    assert _names(client, currency="GBP") == {"Laptop"}
    assert "Laptop" not in _names(client, currency="INR") and _names(client, search_term="lap", currency="INR") == set()


def test_pages_hold_every_product_once_even_with_the_same_name(client, db_session):
    org_id = db_session.query(Product).filter_by(code="A-1").one().organization_id
    db_session.add_all([Product(organization_id=org_id, name="Same", code=f"S-{i}", currency="INR", default_price=1, is_active=True) for i in range(9)])
    db_session.commit()
    seen = [p["id"] for page in range(1, 8) for p in client.get("/billing/products", params={"search_term": "Same", "per_page": 2, "page": page}).json()["items"]]
    assert len(seen) == len(set(seen)) == 9
