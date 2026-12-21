"""BUG-46, 47, 49, 50 through the real endpoints."""
import pytest

from tests.test_commercial_trial_conversion import _trial_setup

PRODUCT = {"name": "chip", "code": "PROD-001", "default_price": 10, "product_type": "service", "brand": "Zoiko",
           "billing_frequency": "one_time", "currency": "INR"}


@pytest.fixture()
def client(db_session, client_for):
    return client_for(_trial_setup(db_session, code="BUG46")[1])


def _add(client, **over):
    return client.post("/billing/products", json={**PRODUCT, **over})


def test_bug46_product_is_created(client):
    assert _add(client).status_code == 201


def test_bug46_cleared_boxes_mean_not_given(client):
    r = _add(client, code="", cost_price="", original_price="", tax_percentage="", image_url="", country="")
    assert r.status_code == 201, r.text
    assert r.json()["code"] == "PROD-00001"
    assert r.json()["image_url"] is None


@pytest.mark.parametrize("field,value", [
    ("unit_label", "u" * 51), ("gst_vat_group", "g" * 51), ("country", "c" * 101), ("brand", "b" * 256),
    ("image_url", "https://x.example/" + "i" * 2048), ("currency", "RUPEE"), ("default_price", 10 ** 13),
    ("category_id", 10 ** 12),
])
def test_bug46_values_the_database_cannot_hold_are_named_not_a_server_error(client, field, value):
    r = _add(client, **{field: value})
    assert r.status_code == 422
    assert field in str(r.json()["detail"])


def test_bug46_a_long_image_link_is_kept(client):
    url = "https://cdn.example/" + "a" * 900
    assert _add(client, image_url=url).json()["image_url"] == url


def test_bug46_any_other_value_the_database_refuses_is_a_422(client, monkeypatch):
    from sqlalchemy.exc import DataError

    from app.modules.billing.services.product_service import ProductService

    def refuse(*a, **k):
        raise DataError("INSERT INTO products ...", {}, Exception("value too long"))

    monkeypatch.setattr(ProductService, "create_product", refuse)
    r = _add(client)
    assert r.status_code == 422
    assert "too long" in r.json()["message"] and "INSERT" not in r.text


@pytest.mark.parametrize("kind,price,status", [
    ("service", 0, 422), ("good", None, 422), ("good", 0.01, 201), ("subscription", 0, 201), ("usage", 0, 201)])
def test_bug47_price_must_be_above_zero(client, kind, price, status):
    body = {"product_type": kind, "default_price": price}
    if price is None:
        payload = {k: v for k, v in {**PRODUCT, **body}.items() if k != "default_price"}
        r = client.post("/billing/products", json=payload)
    else:
        r = _add(client, **body)
    assert r.status_code == status, r.text
    if status == 422:
        assert "greater than 0" in r.text


def test_bug47_edit_to_zero_is_refused_but_other_edits_work(client):
    pid = _add(client).json()["id"]
    assert client.put(f"/billing/products/{pid}", json={"default_price": 0}).status_code == 400
    assert client.put(f"/billing/products/{pid}", json={"brand": "New"}).status_code == 200


def _codes(client, kind, query):
    return [i["code"] for i in client.get(f"/billing/{kind}?{query}").json()["items"]]


def test_bug49_price_list_filters_follow_activate_and_deactivate(client):
    pid = client.post("/billing/price-lists", json={
        "name": "Maintenance", "code": "PR-1", "currency": "INR", "effective_from": "2026-12-09",
        "effective_to": "2026-12-30"}).json()["id"]
    assert _codes(client, "price-lists", "status=draft") == ["PR-1"]
    assert client.post(f"/billing/price-lists/{pid}/activate").json()["status"] == "active"
    assert _codes(client, "price-lists", "status=active") == ["PR-1"]
    assert _codes(client, "price-lists", "status=draft") == []
    client.delete(f"/billing/price-lists/{pid}")
    assert _codes(client, "price-lists", "status=inactive") == ["PR-1"]
    assert _codes(client, "price-lists", "status=active&active_only=false") == []
    r = client.put(f"/billing/price-lists/{pid}", json={"effective_to": None})
    assert r.json()["effective_to"] is None


def test_bug50_inactive_finds_deactivated_rules_and_activate_makes_them_active(client):
    rid = client.post("/billing/pricing-rules", json={
        "name": "No Extra", "code": "DISC-001", "rule_type": "percentage_discount", "scope": "global", "value": 5,
        "value_type": "percentage", "effective_from": "2026-12-09"}).json()["id"]
    client.delete(f"/billing/pricing-rules/{rid}")
    for query in ("status=inactive", "status=inactive&active_only=false"):
        assert _codes(client, "pricing-rules", query) == ["DISC-001"]
    assert _codes(client, "pricing-rules", "status=draft&active_only=false") == []
    assert client.post(f"/billing/pricing-rules/{rid}/activate").json()["status"] == "active"
    assert _codes(client, "pricing-rules", "status=active") == ["DISC-001"]
