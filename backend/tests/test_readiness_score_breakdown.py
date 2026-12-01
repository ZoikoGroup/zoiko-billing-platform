"""The readiness score is explained, not just shown: the itemised breakdown adds
up to the score exactly, findings say where and how to fix them, India-only
requirements apply only to Indian organizations, and every Timezone choice the
UI offers is accepted."""

import pytest

from app.modules.billing.services.admin_service import BillingAdminService
from app.modules.billing.services.settings_service import BillingConfigurationService
from app.modules.billing.services.validation_service import BillingValidationService
from tests.conftest import make_organization

UI_TIMEZONES = ["UTC", "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles", "Europe/London",
                "Europe/Berlin", "Europe/Paris", "Asia/Tokyo", "Asia/Shanghai", "Asia/Dubai", "Asia/Kolkata",
                "Australia/Sydney", "Africa/Johannesburg"]


def _org(db, code, **cfg):
    org = make_organization(db, code=code)
    svc = BillingConfigurationService(db)
    config = svc.get_configuration(org.id)
    for key, value in cfg.items():
        setattr(config, key, value)
    db.commit()
    return org


def test_breakdown_adds_up_to_the_score_for_an_indian_org_missing_its_ids(db_session):
    org = _org(db_session, "RSIN", country="India", company_name="Acme", billing_email="ap@acme.test", billing_phone="+91 98765 43210")
    result = BillingValidationService(db_session).validate(org.id)
    b = result["score_breakdown"]
    assert b["final_score"] == result["readiness_score"]
    assert round(b["base_score"] - b["error_penalty"]["points"] - b["warning_penalty"]["points"]) == result["readiness_score"] or \
        int(b["base_score"] - b["error_penalty"]["points"] - b["warning_penalty"]["points"]) == result["readiness_score"]
    reg = next(s for s in b["sections"] if s["section"] == "registration")
    assert reg["score"] == 0 and reg["points_lost"] == 10.0                       # the registration section's whole weight
    assert {i["code"] for i in reg["issues"]} == {"MISSING_GSTIN", "MISSING_PAN"}
    for issue in reg["issues"]:
        assert issue["tab"] == "general" and "India" in issue["fix"]              # says where, how, and why it is asked
    assert sum(s["points"] for s in b["sections"]) == pytest.approx(b["base_score"], abs=0.2)


def test_india_only_requirements_do_not_apply_to_a_uk_organization(db_session):
    org = _org(db_session, "RSUK", country="United Kingdom", company_name="Acme UK", billing_email="ap@acme.test",
               business_registration_number="12345678")
    result = BillingValidationService(db_session).validate(org.id)
    codes = {i["code"] for i in result["warnings"] + result["errors"] if i.get("code")}
    assert "MISSING_GSTIN" not in codes and "MISSING_PAN" not in codes
    assert result["section_scores"]["registration"] == 100.0


@pytest.mark.parametrize("tz", UI_TIMEZONES)
def test_every_timezone_the_dropdown_offers_is_valid(db_session, tz):
    org = _org(db_session, f"RSTZ{abs(hash(tz)) % 100000}", timezone=tz)
    result = BillingValidationService(db_session).validate(org.id)
    assert not any(i.get("code") == "UNKNOWN_TIMEZONE" for i in result["warnings"])


def test_health_check_carries_the_breakdown_and_the_issues(db_session):
    org = _org(db_session, "RSHC", country="India", company_name="Acme", billing_email="ap@acme.test")
    health = BillingAdminService(db_session).run_billing_health_check(org.id, fresh=True)
    comp = next(c for c in health.components if c.name == "configuration_readiness")
    assert comp.details["score"] == health.readiness_score
    assert comp.details["breakdown"]["final_score"] == health.readiness_score
    assert comp.details["thresholds"].startswith("Healthy 80")
    assert any(i["code"] == "MISSING_GSTIN" for i in comp.details["issues"])
    assert "To improve:" in comp.message                                          # an actionable message, not just a number
