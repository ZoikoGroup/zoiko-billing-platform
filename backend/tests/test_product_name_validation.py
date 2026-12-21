"""BUG-12: product names reject unsupported special characters (e.g. "@@@Laptop")
on create, update and import, while keeping real-world names valid."""
import pytest
from pydantic import ValidationError

from app.modules.billing.schemas import ProductCreate, ProductUpdate, validate_product_name


@pytest.mark.parametrize("name", [
    "Business Laptop", "Wi-Fi Router (5 GHz)", "R&D Services", "Plan: Pro + Support",
    "50% Off Bundle", "O'Brien Consulting #2", "लैपटॉप सेवा", "Café Crème", "A/B Testing_v2.1",
])
def test_valid_names_pass(name):
    assert ProductCreate(name=name, default_price=1).name == name


@pytest.mark.parametrize("name", ["@@@Business Laptop", "Laptop <b>", "Cost $5", "a|b", "{x}", "-Leading dash"])
def test_invalid_names_rejected(name):
    with pytest.raises(ValidationError):
        ProductCreate(name=name, default_price=1)
    with pytest.raises(ValidationError):
        ProductUpdate(name=name)


def test_message_names_the_bad_character():
    with pytest.raises(ValueError, match='"@"'):
        validate_product_name("@@@Business Laptop")


def test_update_without_name_is_untouched():
    assert ProductUpdate(description="x").name is None


def test_name_is_trimmed():
    assert ProductCreate(name="  Laptop  ", default_price=1).name == "Laptop"
