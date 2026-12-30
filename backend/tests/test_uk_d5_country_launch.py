"""UK Part D, D5: the read-only "Country launch" checklist on Pilot readiness. It approves nothing, shows no tenant tax
numbers or customer data, and each row has an owner and a link."""
import json

from app.modules.tax import pilot_service
from app.modules.tax.country_setup import country_launch
from tests.test_tax_phase3b_packs import build_world
from tests.test_uk_b5_digital_pack import _publish, w  # noqa: F401

KEYS = ["sources", "rates", "rule_pack", "tax_codes", "market", "certification", "mfa", "stripe_connect", "pilots"]


def test_the_uk_launch_list_has_the_nine_rows_each_with_an_owner_and_a_link(db_session):
    build_world(db_session, org_code="D5A")
    out = pilot_service.readiness(db_session, "UK")["launch"]
    assert [r["key"] for r in out["rows"]] == KEYS
    assert all(r["owner"] and r["link"] for r in out["rows"])
    assert "approves nothing" in out["notice"]
    by = {r["key"]: r for r in out["rows"]}
    assert by["rule_pack"]["done"] is False                         # version 3 not published
    assert by["stripe_connect"]["done"] is False and by["stripe_connect"]["detail"].startswith("Not set up yet.")
    assert by["sources"]["done"] is False                            # UK-04 / UK-06 not in this register
    assert pilot_service.readiness(db_session, "AU")["launch"]["name"] == "Australia"      # since 28 Dec 2026
    assert country_launch(db_session, "IN") is None


def test_rows_follow_the_records_and_no_tax_number_or_customer_data_is_shown(w):
    before = {r["key"]: r["done"] for r in country_launch(w["db"], "GB")["rows"]}
    _publish(w, "3")                                                  # fixture DB only
    after = {r["key"]: r["done"] for r in country_launch(w["db"], "GB")["rows"]}
    assert before["rule_pack"] is False and after["rule_pack"] is True
    assert after["tax_codes"] is True and after["rates"] is True and after["market"] is True
    text = json.dumps(country_launch(w["db"], "GB"))
    assert w["uk_reg"].registration_number not in text
    assert "buyer.example" not in text


def test_reading_the_list_changes_nothing(db_session):
    from app.modules.tax.policy_models import TaxRulePackVersion

    build_world(db_session, org_code="D5C")
    snapshot = [(r.id, r.status) for r in db_session.query(TaxRulePackVersion).all()]
    country_launch(db_session, "GB")
    assert [(r.id, r.status) for r in db_session.query(TaxRulePackVersion).all()] == snapshot


def test_the_sources_row_includes_uk01_the_page_that_states_the_rates(db_session):
    """S11 lists what is zero-rated, reduced-rated or exempt but does not state the 20% / 5% / 0% figures; UK-01
    (gov.uk/vat-rates) does, so the rates depend on it and the checklist names it."""
    build_world(db_session, org_code="D5U")
    row = {r["key"]: r for r in country_launch(db_session, "GB")["rows"]}["sources"]
    assert row["label"].startswith("Sources UK-01, S11, UK-04, UK-06")
    assert "UK-01" in (row["detail"] or "")
