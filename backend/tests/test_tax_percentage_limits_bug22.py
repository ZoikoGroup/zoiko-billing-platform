"""BUG-22: a tax percentage above 100 (or below 0) is refused wherever one can be entered."""
from datetime import date

import pytest
from pydantic import ValidationError

from app.modules.billing.schemas import (
    ContractItemCreate, ProductCreate, ProductUpdate, SubscriptionCreate, SubscriptionUpdate, TaxRateCreate, TaxRateUpdate,
)

TODAY = date(2026, 12, 16)
CASES = {
    "tax rate create": (TaxRateCreate, "rate", dict(name="GST", code="G", jurisdiction="India", tax_type="gst")),
    "tax rate update": (TaxRateUpdate, "rate", {}),
    "product create": (ProductCreate, "tax_percentage", dict(name="Keyboard", default_price=1)),
    "product update": (ProductUpdate, "tax_percentage", {}),
    "contract item": (ContractItemCreate, "tax_percentage", dict(description="x", unit_price=1)),
    "subscription create": (SubscriptionCreate, "tax_percentage", dict(
        customer_id=1, plan_id=1, unit_price=1, start_date=TODAY, current_term_start=TODAY, current_term_end=TODAY)),
    "subscription update": (SubscriptionUpdate, "tax_percentage", {}),
}


@pytest.mark.parametrize("model, field, base", CASES.values(), ids=CASES.keys())
def test_only_0_to_100_is_accepted(model, field, base):
    for good in ("0", "8.875", "100"):
        assert str(getattr(model(**base, **{field: good}), field)) == good
    for bad in ("111111111", "100.000001", "-0.01"):
        with pytest.raises(ValidationError) as exc:
            model(**base, **{field: bad})
        assert [e["loc"] for e in exc.value.errors()] == [(field,)]
