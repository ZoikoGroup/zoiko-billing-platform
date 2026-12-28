"""One user, one role; nobody approves what they made or last edited (16 Dec 2026, Part 1)."""
import pytest

import app.core.role_alignment as ra  # noqa: F401
from app.config import settings
from app.core.exceptions import ForbiddenException
from app.modules.auth.models import UserRole
from app.modules.tax.tenant_tax_service import TenantTaxService
from tests.test_tax_phase2_policy import registration, w  # noqa: F401


@pytest.fixture()
def held(w, monkeypatch):
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_registration.checker": "enforce"})
    return registration(w)


def test_a_user_moved_to_finance_approver_cannot_approve_the_registration_they_created(w, held):
    w["proposer"].role = UserRole.FINANCE_APPROVER           # the maker is later given the checker role
    w["db"].commit()
    with pytest.raises(ForbiddenException):
        TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["proposer"].id, held.id, approve=True, reason="checked by a second person")


def test_a_user_who_proposed_the_pending_edit_cannot_approve_it(w, held):
    held.check_proposed_by = w["approver"].id                 # the last editor of the pending change
    w["db"].commit()
    with pytest.raises(ForbiddenException):
        TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["approver"].id, held.id, approve=True, reason="checked by a second person")


def test_a_different_finance_approver_still_can(w, held):
    done = TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["approver"].id, held.id, approve=True, reason="checked by a second person")
    assert done.check_state == "approved"


def test_approving_one_change_does_not_stop_the_same_approver_approving_the_next(w, monkeypatch):
    existing = registration(w)
    monkeypatch.setattr(settings, "ROLE_ALIGNMENT_MODES", {"tax_registration.checker": "enforce"})
    svc = TenantTaxService(w["db"])
    from app.modules.tax.enums import RegistrationStatus
    from datetime import date

    svc.update_registration(w["org"].id, w["proposer"].id, existing.id, valid_to=date(2027, 1, 1))
    svc.decide_registration_check(w["org"].id, w["approver"].id, existing.id, approve=True, reason="checked by a second person")   # sets updated_by = approver
    svc.update_registration(w["org"].id, w["proposer"].id, existing.id, status=RegistrationStatus.SUSPENDED)
    assert svc.decide_registration_check(w["org"].id, w["approver"].id, existing.id, approve=True, reason="checked by a second person").status == RegistrationStatus.SUSPENDED


def test_the_proposer_of_a_change_cannot_approve_it(w, held):
    with pytest.raises(ForbiddenException):
        TenantTaxService(w["db"]).decide_registration_check(w["org"].id, w["proposer"].id, held.id, approve=True, reason="checked by a second person")


def test_another_organizations_approver_cannot_reach_it(w, held):
    from app.core.exceptions import NotFoundException

    with pytest.raises(NotFoundException):
        TenantTaxService(w["db"]).decide_registration_check(w["other"].id, w["approver"].id, held.id, approve=True, reason="checked by a second person")
