"""Subscription Settings page save path: every field the page sends survives the blob cleaner, is
normalised to the type subscription_service reads, and values that would break numbering are refused."""

import pytest

from app.core.exceptions import BadRequestException
from app.modules.billing.services import org_settings
from app.modules.billing.services.settings_service import BillingConfigurationService
from tests.conftest import make_organization

PAGE_PAYLOAD = {
    "default_subscription_prefix": " MEM- ",
    "subscription_number_format": "{PREFIX}{NUMBER}",
    "auto_generate_subscription_number": "false",
    "default_billing_period": "Quarterly",
    "enable_trials": "true",
    "default_trial_days": "14",
    "enable_auto_renewal": False,
    "default_cancellation_policy": "end_of_period",
    "prorate_on_change": True,
    "prorate_on_cancel": "true",
    "billing_cycle_alignment": "calendar_month",
    "require_payment_method": True,
    "default_terms_and_conditions": "  Cancel any time.  ",
}


def test_every_page_field_is_kept_and_normalised_on_save(db_session):
    org = make_organization(db_session, code="SUBPG1")
    svc = BillingConfigurationService(db_session)
    svc.update_configuration(org.id, 1, subscription_extra_settings=dict(PAGE_PAYLOAD))
    db_session.commit()
    blob = svc.get_configuration(org.id).subscription_extra_settings
    assert set(PAGE_PAYLOAD) <= set(blob)
    assert blob["default_subscription_prefix"] == "MEM-"
    assert blob["auto_generate_subscription_number"] is False
    assert blob["enable_trials"] is True and blob["enable_auto_renewal"] is False
    assert blob["require_payment_method"] is True
    assert blob["default_trial_days"] == 14
    assert blob["default_billing_period"] == "quarterly"
    assert blob["default_cancellation_policy"] == "end_of_period"
    assert blob["default_terms_and_conditions"] == "Cancel any time."


@pytest.mark.parametrize("bad, match", [
    ({"subscription_number_format": "SUB-2026"}, "must contain"),
    ({"default_subscription_prefix": "X" * 21}, "at most 20"),
    ({"default_trial_days": 400}, "between 0 and 365"),
    ({"default_trial_days": "abc"}, "whole number"),
    ({"default_cancellation_policy": "notice_period"}, "cancellation policy"),
])
def test_values_that_would_break_subscriptions_are_refused(bad, match):
    with pytest.raises(BadRequestException, match=match):
        org_settings.clean_blob("subscription_extra_settings", bad)


def test_blank_numbering_values_fall_back_to_the_defaults():
    out = org_settings.clean_blob("subscription_extra_settings",
                                  {"default_subscription_prefix": "", "subscription_number_format": "", "default_trial_days": ""})
    assert out == {"default_subscription_prefix": "", "subscription_number_format": "", "default_trial_days": None}
