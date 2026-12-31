"""
app/modules/tax/tenant_tax_service.py
-------------------------------------
Tenant-private obligations and activation (ZB-TAX-ARCH-001 Phase 2, §05,
§07, §13.2).

  * Registrations: recorded per seller entity, jurisdiction and tax type.
  * Legal bases: a structured, maker-checker-approved record for collecting
    without a registration.
  * Activations: seller entity × jurisdiction × tax type × transaction class
    -> calculating mode. A proposal by org_admin/billing_admin, approved by a
    different user (finance_approver). Approval requires the platform to
    have made that mode available for the market (or, for
    TENANT_CONFIG_APPROVED, the active availability version to set
    tenant_config_permitted), plus a registration or approved legal basis
    valid on the activation date.
  * Effective state is recomputed at use time (effective_state), so a platform
    SUSPENDED/UNSUPPORTED or an expired registration takes effect immediately.
  * Regime eligibility: GOVERNED stays refused until Phase 3; this reports
    whether the entity would qualify.

Every query is scoped by organization_id; another tenant's record is
indistinguishable from a missing one. Methods commit (Phase 0 convention).
"""
import re
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ForbiddenException, NotFoundException
from app.core.role_alignment import must_hold, tenant_has_finance_approver
from app.modules.tax.registration_geo import REVIEW, geo_of
from app.modules.billing.models import BillingAuditAction
from app.modules.billing.services.audit_service import BillingAuditService
from app.modules.tax.enums import (
    CALCULATING_MODES,
    TENANT_ACTIVATION_MODES,
    EntityTaxRegime,
    RegistrationStatus,
    TaxOperatingMode,
    TenantApprovalStatus,
    TransactionClass,
    VerificationStatus,
)
from app.modules.tax.models import (
    EntityTaxActivation,
    EntityTaxLegalBasis,
    EntityTaxRegistration,
    SellerLegalEntity,
)
from app.modules.tax import number_check, number_fill
from app.modules.tax.decision_reason import require_decision_reason
from app.modules.tax.identifier_crypto import last4, mask_from_last4
from app.modules.tax.policy_service import current_availability
from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

TENANT_CONFIG_LABEL = "tenant-configured, not verified by Zoiko"
#: Shown to the organization: plain words only, never an API path or an internal id (28 Dec 2026, item 69).
GOVERNED_NOT_QUALIFIED = "{company} can't switch to governed tax yet. {reasons} Request an activation for this company in Set up a country."


def _not_qualified(entity, eligibility: dict) -> str:
    return (GOVERNED_NOT_QUALIFIED.replace("{company}", entity.legal_name or entity.display_name)
            .replace("{reasons}", " ".join(eligibility["unmet_conditions"])))


def _plain_reason(reason: str) -> str:
    """A reason as the organization reads it: no record ids, no status codes in capitals."""
    text = re.sub(r"\b(registration|legal basis|activation) \d+", r"the \1", str(reason).strip().rstrip("."))
    return re.sub(r"\b[A-Z][A-Z_]{4,}\b", lambda m: m.group(0).replace("_", " ").lower(), text)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _in_interval(day: date, start: Optional[date], end: Optional[date]) -> bool:
    return (start is None or start <= day) and (end is None or day < end)


def _name(value):
    return getattr(value, "name", value)


_DATE_KEYS = {"valid_to"}
_DATETIME_KEYS = {"verified_at", "verification_expires_at"}


def _plain(value):
    """A change value as JSON: enums by name, dates as ISO text."""
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return _name(value)


def _restore(changes: dict) -> dict:
    out = {}
    for key, value in changes.items():
        if value is None:
            out[key] = None
        elif key == "status":
            out[key] = RegistrationStatus[value]
        elif key == "verification_status":
            out[key] = VerificationStatus[value]
        elif key in _DATE_KEYS:
            out[key] = date.fromisoformat(value)
        elif key in _DATETIME_KEYS:
            out[key] = datetime.fromisoformat(value)
        else:
            out[key] = value
    return out


class TenantTaxService:
    def __init__(self, db: Session):
        self.db = db
        self.audit = BillingAuditService(db)

    # ── scoping helpers ──
    def _get(self, model, record_id: int, organization_id: int, label: str):
        row = self.db.query(model).filter(model.id == record_id, model.organization_id == organization_id).first()
        if row is None:
            raise NotFoundException(label, record_id)
        return row

    def _entity(self, entity_id: int, organization_id: int) -> SellerLegalEntity:
        entity = self.db.query(SellerLegalEntity).filter(
            SellerLegalEntity.id == entity_id, SellerLegalEntity.organization_id == organization_id,
        ).first()
        if entity is None:
            raise NotFoundException("Seller legal entity", entity_id)
        return entity

    def _scope_refs(self, jurisdiction_id: int, tax_type_id: int) -> None:
        if self.db.get(TaxJurisdiction, jurisdiction_id) is None:
            raise BadRequestException(f"Jurisdiction {jurisdiction_id} is not in the tax reference registry.")
        if self.db.get(TaxTypeDefinition, tax_type_id) is None:
            raise BadRequestException(f"Tax type {tax_type_id} is not in the tax reference registry.")

    def _log(self, organization_id, actor_id, action, entity_type, entity_id, **kw):
        self.audit.log_no_commit(organization_id, actor_id, action, entity_type, entity_id, **kw)

    @staticmethod
    def _assert_checker(proposer_id: Optional[int], approver_id: int) -> None:
        if proposer_id is not None and proposer_id == approver_id:
            raise ForbiddenException("You proposed this change; a different user must approve or reject it.")

    def _role_of(self, user_id):
        from app.modules.auth.models import User

        u = self.db.get(User, user_id)
        return getattr(getattr(u, "role", None), "value", None)

    def _notify_requested(self, organization_id, actor_id, what, entity_type, entity_id):
        from app.modules.tax.approval_notices import approval_requested

        approval_requested(self.db, organization_id, actor_id, what, entity_type=entity_type, entity_id=entity_id)

    def _notify_decided(self, organization_id, maker_id, what, approved, reason, entity_type, entity_id):
        from app.modules.tax.approval_notices import approval_decided

        approval_decided(self.db, organization_id, maker_id, what, approved, reason=reason, entity_type=entity_type,
                         entity_id=entity_id)

    # ── registrations ──
    def list_registrations(self, organization_id: int, seller_entity_id: Optional[int] = None):
        q = self.db.query(EntityTaxRegistration).filter(EntityTaxRegistration.organization_id == organization_id)
        if seller_entity_id:
            q = q.filter(EntityTaxRegistration.seller_entity_id == seller_entity_id)
        return q.order_by(EntityTaxRegistration.id).all()

    def resolve_jurisdiction(self, jurisdiction_id: Optional[int], country_code: Optional[str],
                             subdivision_code: Optional[str]) -> int:
        """The jurisdiction a registration is for, from its id or from country (+ state). Refuses when the pair does not
        match one jurisdiction in the tax reference data: nothing is guessed."""
        country = (country_code or "").upper() or None
        state = (subdivision_code or "").upper() or None
        if jurisdiction_id is not None:
            found = self.db.get(TaxJurisdiction, jurisdiction_id)
            if found is None:
                raise BadRequestException(f"Jurisdiction {jurisdiction_id} is not in the tax reference registry.")
            if (country or state) and (geo_of(found) != (country, state) and not (state is None and geo_of(found)[0] == country)):
                raise BadRequestException("The country and state do not match the chosen jurisdiction.")
            return found.id
        if country is None:
            raise BadRequestException("Choose a country (and a state where the country has them).")
        if state is not None and not state.startswith(f"{country}-"):
            raise BadRequestException("The state does not belong to that country.")
        suffix = state.split("-", 1)[1] if state else None
        rows = self.db.query(TaxJurisdiction).filter(TaxJurisdiction.country_code == country, TaxJurisdiction.is_active == True)  # noqa: E712
        rows = rows.filter(TaxJurisdiction.subdivision_code == suffix) if suffix else rows.filter(TaxJurisdiction.subdivision_code.is_(None))
        matches = rows.all()
        if len(matches) != 1:
            where = f"{country}{'-' + suffix if suffix else ''}"
            raise BadRequestException(
                f"{where} is not set up in the tax reference data yet, so a registration cannot be recorded for it. "
                "Ask your organization admin to contact Zoiko.")
        return matches[0].id

    def create_registration(self, organization_id: int, actor_id: int, *, seller_entity_id: int,
                            jurisdiction_id: Optional[int] = None, tax_type_id: int, registration_number: str, valid_from: date,
                            country_code: Optional[str] = None, subdivision_code: Optional[str] = None,
                            valid_to: Optional[date] = None, status: RegistrationStatus = RegistrationStatus.ACTIVE,
                            evidence_ref: Optional[str] = None, notes: Optional[str] = None) -> EntityTaxRegistration:
        """An organization with a Finance Approver always gets their check, from every screen (item 212, decided 30 Dec 2026;
        there is no switch). Without one the registration takes effect at once and is shown as "No tenant check"."""
        self._entity(seller_entity_id, organization_id)
        jurisdiction_id = self.resolve_jurisdiction(jurisdiction_id, country_code, subdivision_code)
        self._scope_refs(jurisdiction_id, tax_type_id)
        if not (registration_number or "").strip():
            raise BadRequestException("A registration number is required.")
        if valid_to is not None and valid_to <= valid_from:
            raise BadRequestException("valid_to must be after valid_from (the interval is end-exclusive).")
        has_approver = held = tenant_has_finance_approver(self.db, organization_id)
        country, subdivision = geo_of(self.db.get(TaxJurisdiction, jurisdiction_id))
        from app.core import company_numbers

        kind = self.db.get(TaxTypeDefinition, tax_type_id).code
        if company_numbers.type_is_checked(kind, country):          # item 381
            registration_number = company_numbers.checked(self.db, organization_id, registration_number, country, state=subdivision)
        row = EntityTaxRegistration(
            country_code=country, subdivision_code=subdivision, geo_review=None if country else REVIEW,
            organization_id=organization_id, seller_entity_id=seller_entity_id, jurisdiction_id=jurisdiction_id,
            tax_type_id=tax_type_id, registration_number=registration_number.strip(), valid_from=valid_from,
            valid_to=valid_to, evidence_ref=evidence_ref, notes=notes,
            created_by=actor_id, created_at=_now(),
            # Held for the Finance Approver: stored PENDING (not effective, fail closed) with the wanted status kept.
            status=RegistrationStatus.PENDING if held else status,
            check_state="pending" if held else None,
            pending_changes={"status": status.name} if held else None,
            check_proposed_by=actor_id if held else None,
        )
        self.db.add(row)
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.CREATE, "EntityTaxRegistration", row.id,
                  new_values={"jurisdiction_id": jurisdiction_id, "tax_type_id": tax_type_id,
                              "valid_from": valid_from.isoformat(), "finance_approver_at_request": has_approver})
        if held:
            self._notify_requested(organization_id, actor_id, "New tax registration", "EntityTaxRegistration", row.id)
        else:
            number_fill.fill(self.db, row, actor_id)               # item 319: in force at once
        self.db.commit()
        return row

    def update_registration(self, organization_id: int, actor_id: int, registration_id: int, **changes):
        """Only the end of validity, status, verification facts and notes can be
        recorded after creation; key fields are immutable (new registration)."""
        row = self._get(EntityTaxRegistration, registration_id, organization_id, "Tax registration")
        allowed = {"valid_to", "status", "verification_status", "verification_method", "verification_response",
                   "verified_at", "verification_expires_at", "evidence_ref", "notes"}
        unknown = set(changes) - allowed
        if unknown:
            raise BadRequestException(f"Not editable: {', '.join(sorted(unknown))}. Record a new registration instead.")
        if "valid_to" in changes and changes["valid_to"] is not None and changes["valid_to"] <= row.valid_from:
            raise BadRequestException("valid_to must be after valid_from.")
        if changes.get("verification_status") == VerificationStatus.VERIFIED and not (
            changes.get("verification_method") or row.verification_method
        ):
            raise BadRequestException("A VERIFIED registration needs the verification method recorded.")
        if changes.get("verification_status") == VerificationStatus.VERIFIED and self._is_indian_gst(row):
            from app.modules.tax.india_gst import check_gstin

            if not check_gstin(row.registration_number).ok:
                raise BadRequestException("This GSTIN fails the syntax/checksum check and cannot be recorded as VERIFIED.")
        if row.check_state == "pending":
            raise BadRequestException("This registration is waiting for the Finance Approver; it cannot be changed until "
                                      "they approve or reject it.")
        if tenant_has_finance_approver(self.db, organization_id):
            # The registration stays as it is (and stays effective) until the Finance Approver approves the change.
            row.pending_changes = number_check.with_beside(row, {k: _plain(v) for k, v in changes.items()})
            row.check_state, row.check_proposed_by = "pending", actor_id
            row.checked_by = row.checked_at = row.check_reason = None
            self.db.flush()
            self._log(organization_id, actor_id, BillingAuditAction.UPDATE, "EntityTaxRegistration", row.id,
                      new_values={"held_for_finance_approver": sorted(changes)})
            self._notify_requested(organization_id, actor_id, "Change to a tax registration", "EntityTaxRegistration", row.id)
            self.db.commit()
            return row
        before = {k: _name(getattr(row, k)) for k in changes}
        for key, value in changes.items():
            setattr(row, key, value)
        row.updated_by = actor_id
        row.updated_at = _now()
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.UPDATE, "EntityTaxRegistration", row.id,
                  old_values=before, new_values={k: _name(v) for k, v in changes.items()})
        self.db.commit()
        return row

    def decide_registration_check(self, organization_id: int, approver_id: int, registration_id: int, *,
                                  approve: bool, reason: Optional[str] = None,
                                  confirm_self: bool = False) -> EntityTaxRegistration:
        """The tenant Finance Approver approves or rejects a held registration or change. Never the proposer."""
        row = self._get(EntityTaxRegistration, registration_id, organization_id, "Tax registration")
        if row.check_state != "pending":
            raise BadRequestException("This registration is not waiting for a decision.")
        if approver_id in (row.check_proposed_by, row.created_by):
            # Maker = checker is refused, except the single-user rule (no Finance Approver, only one Org Admin, confirmed).
            from app.modules.tax.approval_fallback import self_gate

            self_gate(self.db, organization_id, approver_id, confirm=confirm_self, approve=approve,
                      entity_type="EntityTaxRegistration", entity_id=row.id,
                      refusal="You proposed this change; a different user must approve or reject it.")
        reason = require_decision_reason(reason, approve)
        changes = _restore(number_check.own_changes(row))
        new_record = row.status == RegistrationStatus.PENDING and set(changes) == {"status"} and row.updated_at is None
        if approve:
            if changes.get("verification_status") == VerificationStatus.VERIFIED and self._is_indian_gst(row):
                from app.modules.tax.india_gst import check_gstin

                if not check_gstin(row.registration_number).ok:
                    raise BadRequestException("This GSTIN fails the syntax/checksum check and cannot be recorded as VERIFIED.")
            for key, value in changes.items():
                setattr(row, key, value)
            row.updated_by, row.updated_at = approver_id, _now()
        # A rejected new registration stays PENDING (never effective); a rejected change leaves the row as it was.
        row.check_state = "approved" if approve else "rejected"
        waiting = number_check.waiting_check(row)
        row.pending_changes = number_check.with_beside(row, None)
        if waiting is not None and new_record and not approve:     # item 326: nothing left to decide; the check stays as history
            row.pending_changes = {number_check.BESIDE: {**waiting, "state": "registration_rejected"}}
        row.checked_by, row.checked_at, row.check_reason = approver_id, _now(), reason
        self.db.flush()
        if approve:
            number_fill.fill(self.db, row, approver_id)            # item 319: the approved number is what invoices print
        self._log(organization_id, approver_id, BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
                  "EntityTaxRegistration", row.id, new_values={"check_state": row.check_state, "new": new_record,
                                                              "approved_by_role": self._role_of(approver_id), "reason": reason})
        self._notify_decided(organization_id, row.check_proposed_by, "Tax registration", approve, reason,
                             "EntityTaxRegistration", row.id)
        self.db.commit()
        return row

    def decide_activation_check(self, organization_id: int, approver_id: int, activation_id: int, *,
                                approve: bool, reason: Optional[str] = None) -> EntityTaxActivation:
        """The tenant Finance Approver's step before Zoiko's tenant tax approver. Never the proposer."""
        row = self._get(EntityTaxActivation, activation_id, organization_id, "Tax activation")
        if row.status != TenantApprovalStatus.PROPOSED or row.tenant_check_state != "pending":
            raise BadRequestException("This activation is not waiting for the Finance Approver.")
        self._assert_checker(row.proposed_by, approver_id)
        reason = require_decision_reason(reason, approve)
        row.tenant_check_state = "approved" if approve else "rejected"
        row.tenant_checked_by, row.tenant_checked_at, row.tenant_check_reason = approver_id, _now(), (reason or None)
        if not approve:
            row.status, row.decision_reason = TenantApprovalStatus.REJECTED, f"Rejected by the Finance Approver: {reason.strip()}"
        self.db.flush()
        self._log(organization_id, approver_id, BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
                  "EntityTaxActivation", row.id, new_values={"tenant_check_state": row.tenant_check_state, "reason": reason})
        self._notify_decided(organization_id, row.proposed_by, "Tax activation request", approve, reason,
                             "EntityTaxActivation", row.id)
        self.db.commit()
        if approve:
            self._policy(row)
        return row

    def _is_indian_gst(self, row: EntityTaxRegistration) -> bool:
        jurisdiction = self.db.get(TaxJurisdiction, row.jurisdiction_id)
        return jurisdiction is not None and jurisdiction.code == "IN"

    @staticmethod
    def registration_valid_on(row: Optional[EntityTaxRegistration], day: date) -> list[str]:
        if row is None:
            return ["no registration"]
        problems = []
        if row.status != RegistrationStatus.ACTIVE:
            problems.append(f"registration {row.id} is {row.status.name}")
        if not _in_interval(day, row.valid_from, row.valid_to):
            problems.append(f"registration {row.id} is not valid on {day.isoformat()}")
        return problems

    # ── legal bases ──
    def list_legal_bases(self, organization_id: int):
        return self.db.query(EntityTaxLegalBasis).filter(
            EntityTaxLegalBasis.organization_id == organization_id).order_by(EntityTaxLegalBasis.id).all()

    def propose_legal_basis(self, organization_id: int, actor_id: int, *, seller_entity_id: int, jurisdiction_id: int,
                            tax_type_id: int, legal_basis: str, evidence_ref: str, valid_from: date,
                            valid_to: Optional[date] = None, supersedes_id: Optional[int] = None):
        self._entity(seller_entity_id, organization_id)
        self._scope_refs(jurisdiction_id, tax_type_id)
        if not (legal_basis or "").strip() or not (evidence_ref or "").strip():
            raise BadRequestException("A legal basis needs the basis text and an evidence reference.")
        if valid_to is not None and valid_to <= valid_from:
            raise BadRequestException("valid_to must be after valid_from.")
        if supersedes_id is not None:
            self._get(EntityTaxLegalBasis, supersedes_id, organization_id, "Legal basis")
        row = EntityTaxLegalBasis(
            organization_id=organization_id, seller_entity_id=seller_entity_id, jurisdiction_id=jurisdiction_id,
            tax_type_id=tax_type_id, legal_basis=legal_basis.strip(), evidence_ref=evidence_ref.strip(),
            valid_from=valid_from, valid_to=valid_to, predecessor_id=supersedes_id,
            status=TenantApprovalStatus.PROPOSED, recorded_by=actor_id, created_at=_now(),
        )
        self.db.add(row)
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.CREATE, "EntityTaxLegalBasis", row.id)
        self.db.commit()
        return row

    def decide_legal_basis(self, organization_id: int, actor_id: int, basis_id: int, *, approve: bool,
                           reason: Optional[str] = None):
        row = self._get(EntityTaxLegalBasis, basis_id, organization_id, "Legal basis")
        if row.status != TenantApprovalStatus.PROPOSED:
            raise BadRequestException(f"Legal basis {row.id} is {row.status.name}, not PROPOSED.")
        self._assert_checker(row.recorded_by, actor_id)
        now = _now()
        if approve and row.predecessor_id:
            prior = self._get(EntityTaxLegalBasis, row.predecessor_id, organization_id, "Legal basis")
            if prior.status == TenantApprovalStatus.APPROVED:
                prior.status = TenantApprovalStatus.SUPERSEDED
                prior.superseded_at = now
        row.status = TenantApprovalStatus.APPROVED if approve else TenantApprovalStatus.REJECTED
        row.approved_by = actor_id
        row.approved_at = now
        row.decision_reason = reason
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
                  "EntityTaxLegalBasis", row.id)
        self.db.commit()
        return row

    @staticmethod
    def legal_basis_valid_on(row: Optional[EntityTaxLegalBasis], day: date) -> list[str]:
        if row is None:
            return ["no legal basis"]
        problems = []
        if row.status != TenantApprovalStatus.APPROVED:
            problems.append(f"legal basis {row.id} is {row.status.name}")
        if not _in_interval(day, row.valid_from, row.valid_to):
            problems.append(f"legal basis {row.id} is not valid on {day.isoformat()}")
        return problems

    # ── activations ──
    def list_activations(self, organization_id: int, seller_entity_id: Optional[int] = None):
        q = self.db.query(EntityTaxActivation).filter(EntityTaxActivation.organization_id == organization_id)
        if seller_entity_id:
            q = q.filter(EntityTaxActivation.seller_entity_id == seller_entity_id)
        return q.order_by(EntityTaxActivation.id).all()

    def propose_activation(self, organization_id: int, actor_id: int, *, seller_entity_id: int, jurisdiction_id: int,
                           tax_type_id: int, transaction_class: TransactionClass, mode: TaxOperatingMode,
                           effective_from: date, effective_to: Optional[date] = None,
                           registration_id: Optional[int] = None, legal_basis_id: Optional[int] = None,
                           tenant_rate_percent: Optional[Decimal] = None, tenant_source_citation: Optional[str] = None,
                           tenant_source_url: Optional[str] = None,
                           provider_connection_id: Optional[int] = None) -> EntityTaxActivation:
        self._entity(seller_entity_id, organization_id)
        self._scope_refs(jurisdiction_id, tax_type_id)
        if mode not in TENANT_ACTIVATION_MODES:
            raise BadRequestException(f"{_name(mode)} is not an activatable mode; choose a calculating mode.")
        if effective_to is not None and effective_to <= effective_from:
            raise BadRequestException("effective_to must be after effective_from.")
        if (registration_id is None) == (legal_basis_id is None):
            raise BadRequestException("Reference exactly one: a registration, or an approved legal basis for "
                                      "collecting without one.")
        if registration_id is not None:
            self._get(EntityTaxRegistration, registration_id, organization_id, "Tax registration")
        if legal_basis_id is not None:
            self._get(EntityTaxLegalBasis, legal_basis_id, organization_id, "Legal basis")
        self._check_tenant_config_fields(mode, tenant_rate_percent, tenant_source_citation, tenant_source_url)
        self._refuse_past_dated_tenant_rate(organization_id, seller_entity_id, jurisdiction_id, mode, effective_from)
        if (mode == TaxOperatingMode.PROVIDER_APPROVED) != (provider_connection_id is not None):
            raise BadRequestException("A provider activation references exactly one provider connection; other "
                                      "modes reference none.")
        if provider_connection_id is not None:
            from app.modules.tax.provider_models import TaxProviderConnection

            connection = self._get(TaxProviderConnection, provider_connection_id, organization_id, "Provider connection")
            if connection.seller_entity_id != seller_entity_id:
                raise BadRequestException("The provider connection belongs to a different seller entity.")
        row = EntityTaxActivation(
            organization_id=organization_id, seller_entity_id=seller_entity_id, jurisdiction_id=jurisdiction_id,
            tax_type_id=tax_type_id, transaction_class=transaction_class, mode=mode, effective_from=effective_from,
            effective_to=effective_to, registration_id=registration_id, legal_basis_id=legal_basis_id,
            tenant_rate_percent=tenant_rate_percent, tenant_source_citation=tenant_source_citation,
            tenant_source_url=tenant_source_url, provider_connection_id=provider_connection_id,
            status=TenantApprovalStatus.PROPOSED, proposed_by=actor_id,
            created_at=_now(),
            tenant_check_state="pending" if must_hold(self.db, "tax_activation.checker", organization_id) else None,
        )
        self.db.add(row)
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.CREATE, "EntityTaxActivation", row.id,
                  new_values={"mode": mode.name, "transaction_class": transaction_class.name,
                              "finance_approver_at_request": tenant_has_finance_approver(self.db, organization_id)})
        if row.tenant_check_state == "pending":
            self._notify_requested(organization_id, actor_id, "Tax activation request", "EntityTaxActivation", row.id)
        self.db.commit()
        self._policy(row)
        return row

    def _policy(self, row: EntityTaxActivation) -> None:
        """Item 232: only where two platform administrators switched the policy on (off everywhere today)."""
        from app.modules.tax import policy_approval

        policy_approval.run(self.db, row)

    @staticmethod
    def _check_tenant_config_fields(mode, rate, citation, url) -> None:
        tenant_fields = (rate, citation, url)
        if mode != TaxOperatingMode.TENANT_CONFIG_APPROVED:
            if any(v is not None for v in tenant_fields):
                raise BadRequestException("Tenant rate fields are only allowed for TENANT_CONFIG_APPROVED.")
            return
        if rate is None or not (citation or "").strip() or not (url or "").strip().lower().startswith("https://"):
            raise BadRequestException("TENANT_CONFIG_APPROVED needs the tenant's rate, a citation of its own legal "
                                      "source and an https:// URL for it.")
        try:
            rate = Decimal(rate)
        except InvalidOperation:
            raise BadRequestException("tenant_rate_percent is not a decimal number.")
        if rate < 0 or rate >= 100 or rate != rate.quantize(Decimal("0.000001")):
            raise BadRequestException("tenant_rate_percent must be in [0, 100) with at most 6 decimals.")

    def approval_problems(self, row: EntityTaxActivation, on_date: Optional[date] = None) -> list[str]:
        """Why this activation can't be (or no longer is) in force. Empty list
        = OK. Used at approval and, with on_date, at use time."""
        day = on_date or row.effective_from
        problems: list[str] = []
        jurisdiction = self.db.get(TaxJurisdiction, row.jurisdiction_id)
        if jurisdiction is None or not jurisdiction.is_active:
            problems.append("jurisdiction is not active in the tax reference registry")
        availability = current_availability(self.db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
        if availability is None:
            problems.append("the platform has not made this market available")
        elif availability.mode in (TaxOperatingMode.SUSPENDED, TaxOperatingMode.UNSUPPORTED):
            problems.append(f"the platform has marked this market {availability.mode.name}")
        elif row.mode == TaxOperatingMode.TENANT_CONFIG_APPROVED:
            if not availability.tenant_config_permitted:
                problems.append("the platform does not permit tenant-configured rates for this market")
        elif availability.mode != row.mode:
            problems.append(f"the platform makes this market available as {availability.mode.name}, "
                            f"not {row.mode.name}")
        if row.registration_id is not None:
            problems += self.registration_valid_on(row.registration, day)
            reg = row.registration
            if reg is not None and (reg.seller_entity_id, reg.jurisdiction_id, reg.tax_type_id) != (
                row.seller_entity_id, row.jurisdiction_id, row.tax_type_id
            ):
                problems.append("the registration is for a different entity, jurisdiction or tax type")
        elif row.legal_basis_id is not None:
            problems += self.legal_basis_valid_on(row.legal_basis, day)
            basis = row.legal_basis
            if basis is not None and (basis.seller_entity_id, basis.jurisdiction_id, basis.tax_type_id) != (
                row.seller_entity_id, row.jurisdiction_id, row.tax_type_id
            ):
                problems.append("the legal basis is for a different entity, jurisdiction or tax type")
        else:
            problems.append("no registration or legal basis")
        if row.mode == TaxOperatingMode.PROVIDER_APPROVED:
            # The third approval of a provider market (with the platform's
            # availability and this activation): an approved, usable connection.
            from app.modules.tax.connection_service import ProviderConnectionService
            from app.modules.tax.provider_models import TaxProviderConnection

            connection = self.db.get(TaxProviderConnection, row.provider_connection_id) \
                if row.provider_connection_id else None
            problem = ProviderConnectionService(self.db).usable_problem(connection)
            if problem:
                problems.append(problem)
            elif connection.seller_entity_id != row.seller_entity_id:
                problems.append("the provider connection belongs to a different seller entity")
        return problems

    def _refuse_past_dated_tenant_rate(self, organization_id: int, seller_entity_id: int, jurisdiction_id: int,
                                       mode, effective_from: date) -> None:
        """Phase 8 PR 4: a tenant-configured rate can't start on a past date
        that already has committed invoices in that jurisdiction: there is no
        tenant retroactive analysis yet, so fail closed."""
        if mode != TaxOperatingMode.TENANT_CONFIG_APPROVED or effective_from is None:
            return
        from app.modules.tax.enums import TaxQuoteStatus
        from app.modules.tax.quote_models import TaxQuote, TaxQuoteComponent
        from app.modules.tax.retro_service import legal_today

        jurisdiction = self.db.get(TaxJurisdiction, jurisdiction_id)
        if effective_from >= legal_today(jurisdiction.timezone if jurisdiction else None):
            return
        issued = self.db.query(TaxQuote.id).join(TaxQuoteComponent, TaxQuoteComponent.tax_quote_id == TaxQuote.id).filter(
            TaxQuote.organization_id == organization_id, TaxQuote.seller_entity_id == seller_entity_id,
            TaxQuote.status == TaxQuoteStatus.COMMITTED, TaxQuote.tax_date >= effective_from,
            TaxQuoteComponent.jurisdiction_id == jurisdiction_id).first()
        if issued is not None:
            raise BadRequestException(
                "A tenant-configured rate can't start on a past date that already has issued invoices in this "
                "jurisdiction: retroactive analysis of tenant rates isn't available yet. Start it today or later.")

    def decide_activation(self, organization_id: int, actor_id: Optional[int], activation_id: int, *, approve: bool,
                          reason: Optional[str] = None) -> EntityTaxActivation:
        row = self._get(EntityTaxActivation, activation_id, organization_id, "Tax activation")
        if row.status != TenantApprovalStatus.PROPOSED:
            raise BadRequestException(f"Activation {row.id} is {row.status.name}, not PROPOSED.")
        self._assert_checker(row.proposed_by, actor_id)
        now = _now()
        if approve:
            self._refuse_past_dated_tenant_rate(organization_id, row.seller_entity_id, row.jurisdiction_id, row.mode,
                                                row.effective_from)
            problems = self.approval_problems(row)
            if row.mode == TaxOperatingMode.PROVIDER_APPROVED:
                from app.modules.tax.pseudonym import key_fingerprint

                jurisdiction = self.db.get(TaxJurisdiction, row.jurisdiction_id)
                if jurisdiction is not None and jurisdiction.country_code == "US" and key_fingerprint() is None:
                    problems.append("TAX_PROVIDER_PSEUDONYM_KEY is not set (US provider markets send a "
                                    "pseudonymous customer reference)")
            if problems:
                raise BadRequestException("Activation cannot be approved: " + "; ".join(problems) + ".")
            availability = current_availability(self.db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
            prior = self.db.query(EntityTaxActivation).filter(
                EntityTaxActivation.organization_id == organization_id,
                EntityTaxActivation.seller_entity_id == row.seller_entity_id,
                EntityTaxActivation.jurisdiction_id == row.jurisdiction_id,
                EntityTaxActivation.tax_type_id == row.tax_type_id,
                EntityTaxActivation.transaction_class == row.transaction_class,
                EntityTaxActivation.status == TenantApprovalStatus.APPROVED,
            ).first()
            if prior is not None:
                prior.status = TenantApprovalStatus.SUPERSEDED
                prior.superseded_at = now
                self.db.flush()
                row.predecessor_id = prior.id
            row.availability_version_id = availability.id
            row.status = TenantApprovalStatus.APPROVED
        else:
            row.status = TenantApprovalStatus.REJECTED
        row.approved_by = actor_id
        row.approved_at = now
        row.decision_reason = reason
        self.db.flush()
        if approve and row.mode == TaxOperatingMode.PROVIDER_APPROVED:
            from app.modules.tax.pseudonym import PseudonymKeyService

            PseudonymKeyService(self.db).baseline_on_activation(organization_id, row)
        self._log(organization_id, actor_id, BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
                  "EntityTaxActivation", row.id, new_values={"status": row.status.name})
        self.db.commit()
        return row

    def withdraw(self, model, label: str, organization_id: int, actor_id: int, record_id: int):
        """The proposer (or any proposer-role user) withdraws an undecided proposal."""
        row = self._get(model, record_id, organization_id, label)
        if row.status != TenantApprovalStatus.PROPOSED:
            raise BadRequestException(f"{label} {row.id} is {row.status.name}; only proposals can be withdrawn.")
        row.status = TenantApprovalStatus.WITHDRAWN
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.CANCEL, model.__name__, row.id)
        self.db.commit()
        return row

    def effective_state(self, row: EntityTaxActivation, on_date: date) -> dict:
        """Recomputed at use time from the current platform availability,
        the tenant activation and registration validity (no waiting for T14)."""
        reasons = []
        if row.status != TenantApprovalStatus.APPROVED:
            reasons.append(f"activation is {row.status.name}")
        if not _in_interval(on_date, row.effective_from, row.effective_to):
            reasons.append(f"activation is not in effect on {on_date.isoformat()}")
        reasons += self.approval_problems(row, on_date)
        from app.modules.tax import pause_drill

        if pause_drill.holds(self.db, row.organization_id, row.jurisdiction.country_code or row.jurisdiction.code):
            reasons.append(pause_drill.WORDS)                       # item 246: one test organization, never another
        availability = current_availability(self.db, row.jurisdiction_id, row.tax_type_id, row.transaction_class)
        return {
            "activation_id": row.id,
            "on_date": on_date,
            "effective": not reasons,
            "reasons": reasons,
            "mode": row.mode.name,
            "availability_version_id": availability.id if availability else None,
            "availability_mode": availability.mode.name if availability else None,
        }

    # ── GOVERNED regime (Phase 3b) ──
    def governed_backing_problem(self, activation: EntityTaxActivation) -> Optional[str]:
        """Why an activation cannot back GOVERNED, or None when it can: a
        native pack whose registry row is published (drafts never qualify),
        an approved positive tenant-configured rate, or a configured provider."""
        from app.modules.tax.engines import EngineResolver

        if activation.mode == TaxOperatingMode.TENANT_CONFIG_APPROVED:
            rate = activation.tenant_rate_percent
            return None if rate is not None and Decimal(rate) > 0 else "its tenant-configured rate is not positive"
        engine, reason = EngineResolver(self.db).engine_for(activation)
        return None if engine is not None else (reason or "no engine applies").rstrip(".")

    def regime_eligibility(self, organization_id: int, entity_id: int, on_date: Optional[date] = None) -> dict:
        entity = self._entity(entity_id, organization_id)
        day = on_date or _now().date()
        activations = self.db.query(EntityTaxActivation).filter(
            EntityTaxActivation.organization_id == organization_id,
            EntityTaxActivation.seller_entity_id == entity.id,
            EntityTaxActivation.status == TenantApprovalStatus.APPROVED,
        ).all()
        by_id = {a.id: a for a in activations}

        def market(activation_id: int) -> str:
            v = view_activation(by_id[activation_id])
            kind = str(getattr(v["transaction_class"], "value", v["transaction_class"]) or "").replace("_", " ")
            return " ".join(str(p) for p in (v["jurisdiction_code"], v["tax_type"], kind.lower().replace("b2b", "B2B").replace("b2c", "B2C")) if p)

        states = [self.effective_state(a, day) for a in activations if a.mode in CALCULATING_MODES]
        effective = [s for s in states if s["effective"]]
        problems = {s["activation_id"]: self.governed_backing_problem(by_id[s["activation_id"]]) for s in effective}
        backed = [i for i, p in problems.items() if p is None]
        unmet = []
        if not activations:
            unmet.append("This company has no approved tax activation yet.")
        elif not effective:
            unmet.append("None of this company's approved activations that work out tax is in effect today.")
            unmet += [f"{market(s['activation_id'])}: {_plain_reason(r)}." for s in states for r in s["reasons"]]
        elif not backed:
            unmet.append("None of this company's activations is backed by a published rule pack, an approved rate of your own "
                         "or a connected tax provider.")
            unmet += [f"{market(i)}: {_plain_reason(p)}." for i, p in problems.items() if p]
        if not entity.is_active:
            unmet.append("This company is inactive.")
        return {
            "entity_id": entity.id,
            "current_regime": entity.tax_regime.name,
            "evaluated_on": day,
            "would_qualify": not unmet,
            "governed_available": True,
            "unmet_conditions": unmet,
            "effective_activations": [s["activation_id"] for s in effective],
            "backing_activations": backed,
        }

    def set_regime_for_migration(self, entity, target: EntityTaxRegime) -> None:
        """The ONE place besides decide_regime_change that writes a seller's regime (tenant_migration calls it: the move on its
        effective date, its rollback, and the dry run's temporary switch inside a savepoint that is always undone). No commit."""
        entity.tax_regime = target
        entity.version = (entity.version or 1) + 1           # open quotes go stale; issued records are untouched

    def propose_regime_change(self, organization_id: int, actor_id: int, entity_id: int, regime: EntityTaxRegime,
                              reason: Optional[str] = None):
        """A regime change in either direction is a proposal (product question
        6): a different finance approver decides it. GOVERNED is proposable
        only when the entity qualifies (T12); leaving GOVERNED never alters
        issued invoices or committed quotes."""
        from app.modules.tax.models import TaxRegimeChange

        entity = self._entity(entity_id, organization_id)
        if entity.tax_regime == regime:
            raise BadRequestException(f"The entity is already {regime.name}.")
        eligibility = self.regime_eligibility(organization_id, entity_id)
        if regime == EntityTaxRegime.GOVERNED and not eligibility["would_qualify"]:
            raise BadRequestException(_not_qualified(entity, eligibility))
        open_change = self.db.query(TaxRegimeChange).filter(
            TaxRegimeChange.seller_entity_id == entity.id, TaxRegimeChange.status == TenantApprovalStatus.PROPOSED).first()
        if open_change is not None:
            raise BadRequestException("A switch for this company is already waiting for a decision.")
        row = TaxRegimeChange(
            organization_id=organization_id, seller_entity_id=entity.id, from_regime=entity.tax_regime.name,
            to_regime=regime.name, reason=reason, eligibility=_jsonable(eligibility),
            status=TenantApprovalStatus.PROPOSED, proposed_by=actor_id, created_at=_now())
        self.db.add(row)
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.CREATE, "TaxRegimeChange", row.id,
                  new_values={"from": row.from_regime, "to": row.to_regime})
        self.db.commit()
        return row

    def request_regime(self, organization_id: int, actor_id: int, entity_id: int, regime: EntityTaxRegime,
                       reason: Optional[str] = None):
        """POST /regime: records a proposal (see propose_regime_change)."""
        return self.propose_regime_change(organization_id, actor_id, entity_id, regime, reason)

    def decide_regime_change(self, organization_id: int, actor_id: int, change_id: int, *, approve: bool,
                             reason: Optional[str] = None):
        from app.modules.tax.models import TaxRegimeChange

        row = self._get(TaxRegimeChange, change_id, organization_id, "Regime change")
        if row.status != TenantApprovalStatus.PROPOSED:
            raise BadRequestException(f"Regime change {row.id} is {row.status.name}, not PROPOSED.")
        self._assert_checker(row.proposed_by, actor_id)
        entity = self._entity(row.seller_entity_id, organization_id)
        target = EntityTaxRegime[row.to_regime]
        if approve:
            if entity.tax_regime.name != row.from_regime:
                raise BadRequestException("The entity's regime changed since this proposal; propose again.")
            if target == EntityTaxRegime.GOVERNED:
                eligibility = self.regime_eligibility(organization_id, entity.id)
                if not eligibility["would_qualify"]:
                    raise BadRequestException(_not_qualified(entity, eligibility))
            old = entity.tax_regime
            entity.tax_regime = target
            entity.version = (entity.version or 1) + 1          # open quotes go stale; issued records untouched
            entity.updated_by = actor_id
            self._log(organization_id, actor_id, BillingAuditAction.UPDATE, "SellerLegalEntity", entity.id,
                      old_values={"tax_regime": old.name},
                      new_values={"tax_regime": target.name, "regime_change_id": row.id})
        row.status = TenantApprovalStatus.APPROVED if approve else TenantApprovalStatus.REJECTED
        row.approved_by, row.approved_at, row.decision_reason = actor_id, _now(), reason
        self.db.flush()
        self._log(organization_id, actor_id, BillingAuditAction.APPROVE if approve else BillingAuditAction.REJECT,
                  "TaxRegimeChange", row.id, new_values={"status": row.status.name})
        self.db.commit()
        return row

    def list_regime_changes(self, organization_id: int, entity_id: Optional[int] = None) -> list:
        from app.modules.tax.models import TaxRegimeChange

        q = self.db.query(TaxRegimeChange).filter(TaxRegimeChange.organization_id == organization_id)
        if entity_id is not None:
            q = q.filter(TaxRegimeChange.seller_entity_id == entity_id)
        return q.order_by(TaxRegimeChange.id).all()


def _jsonable(value):
    import json

    return json.loads(json.dumps(value, default=str))


def attach_obligation_evidence(db, organization_id: int, actor_id: int, kind: str, record_id: int, *,
                               content: bytes, media_type: str, filename=None, expected_sha256=None):
    """Phase 5b: the evidence document of a registration (any time) or a
    legal basis (while PROPOSED), once; same type, size and hash rules as
    certificate evidence. Audited."""
    from app.core.exceptions import NotFoundException
    from app.modules.billing.services.audit_service import BillingAuditService
    from app.modules.tax.buyer_evidence_service import store_evidence_file

    model = EntityTaxRegistration if kind == "registration" else EntityTaxLegalBasis
    row = db.query(model).filter(model.id == record_id, model.organization_id == organization_id).first()
    if row is None:
        raise NotFoundException("Registration" if kind == "registration" else "Legal basis", record_id)
    if kind == "legal_basis" and row.status != TenantApprovalStatus.PROPOSED:
        raise BadRequestException(f"Legal basis {row.id} is {row.status.name}; evidence is attached while proposed.")
    if row.evidence_file_id is not None:
        raise BadRequestException("This record already has its evidence document; it is write-once."
                                  + (" Use Replace, with a reason." if kind == "registration" else ""))
    stored = store_evidence_file(db, organization_id, actor_id, content=content, media_type=media_type,
                                 filename=filename, expected_sha256=expected_sha256)
    row.evidence_file_id = stored.id
    db.flush()
    BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.UPDATE, model.__name__,
                                          row.id, new_values={"evidence_sha256": stored.sha256})
    db.commit()
    return row


def obligation_evidence(db, organization_id: int, kind: str, record_id: int):
    from app.core.exceptions import NotFoundException
    from app.modules.tax.models import TaxEvidenceFile

    model = EntityTaxRegistration if kind == "registration" else EntityTaxLegalBasis
    row = db.query(model).filter(model.id == record_id, model.organization_id == organization_id).first()
    if kind == "registration" and row is not None:
        from app.modules.tax.registration_certificate import current

        stored = current(db, row)                                 # item 325: the newest certificate
    else:
        stored = db.get(TaxEvidenceFile, row.evidence_file_id) if row is not None and row.evidence_file_id else None
    if stored is None or stored.organization_id != organization_id:
        raise NotFoundException("Evidence", record_id)
    return stored


def view_regime_change(row) -> dict:
    return {
        "id": row.id, "seller_entity_id": row.seller_entity_id, "from_regime": row.from_regime,
        "to_regime": row.to_regime, "reason": row.reason, "status": row.status.name,
        "proposed_by": row.proposed_by, "approved_by": row.approved_by, "approved_at": row.approved_at,
        "decision_reason": row.decision_reason, "created_at": row.created_at,
        "eligibility_at_proposal": row.eligibility,
    }


def _number_check(row: EntityTaxRegistration) -> Optional[dict]:
    """What a person recorded from HMRC or ABN Lookup (item 245), without the ids. A lookup by the app has its own fields."""
    said = row.verification_response
    if not isinstance(said, dict) or said.get("source") != "recorded by a person":
        return None
    return {k: said.get(k) for k in ("place", "checked_on", "result", "name", "address", "filename")}


def _certificates(row: EntityTaxRegistration) -> list:
    """Every certificate the registration has had, oldest first (item 325)."""
    from sqlalchemy.orm import object_session

    from app.modules.tax.registration_certificate import history

    db = object_session(row) if row.evidence_file_id else None
    return history(db, row) if db is not None else []


def _date_confirmed(row: EntityTaxRegistration):
    """When a person compared the start date with the certificate on file (item 340), or None."""
    from sqlalchemy.orm import object_session

    from app.modules.tax.registration_date import confirmed_at

    db = object_session(row) if row.evidence_file_id else None
    return confirmed_at(db, row) if db is not None else None


def view_registration(row: EntityTaxRegistration) -> dict:
    return {
        "id": row.id, "seller_entity_id": row.seller_entity_id, "jurisdiction_id": row.jurisdiction_id,
        "jurisdiction_code": row.jurisdiction.code if row.jurisdiction else None,
        "tax_type": row.tax_type.code if row.tax_type else None, "tax_type_id": row.tax_type_id,
        "registration_number": mask_from_last4(row.registration_number_last4 or last4(row.registration_number)),
        "valid_from": row.valid_from, "valid_to": row.valid_to,
        "status": row.status.name, "verification_status": row.verification_status.name,
        "verification_method": row.verification_method, "verified_at": row.verified_at,
        "number_check": _number_check(row),
        "verification_expires_at": row.verification_expires_at, "evidence_ref": row.evidence_ref,
        "evidence_attached": row.evidence_file_id is not None, "certificates": _certificates(row),
        "date_confirmed_at": _date_confirmed(row),
        "notes": row.notes, "created_by": row.created_by, "created_at": row.created_at,
        "number_check_beside": number_check.view_beside(row),
        "check_state": row.check_state, "pending_changes": number_check.own_changes(row) or None,
        "check_proposed_by": row.check_proposed_by, "checked_by": row.checked_by, "checked_at": row.checked_at,
        "check_reason": row.check_reason,
        "country_code": row.country_code, "subdivision_code": row.subdivision_code, "geo_review": row.geo_review,
    }


def view_legal_basis(row: EntityTaxLegalBasis) -> dict:
    return {
        "id": row.id, "seller_entity_id": row.seller_entity_id, "jurisdiction_id": row.jurisdiction_id,
        "tax_type_id": row.tax_type_id, "legal_basis": row.legal_basis, "evidence_ref": row.evidence_ref,
        "evidence_attached": row.evidence_file_id is not None,
        "valid_from": row.valid_from, "valid_to": row.valid_to, "status": row.status.name,
        "recorded_by": row.recorded_by, "approved_by": row.approved_by, "approved_at": row.approved_at,
        "decision_reason": row.decision_reason, "predecessor_id": row.predecessor_id,
    }


def view_activation(row: EntityTaxActivation) -> dict:
    tenant_config = row.mode == TaxOperatingMode.TENANT_CONFIG_APPROVED
    return {
        "id": row.id, "seller_entity_id": row.seller_entity_id, "jurisdiction_id": row.jurisdiction_id,
        "jurisdiction_code": row.jurisdiction.code if row.jurisdiction else None,
        "tax_type_id": row.tax_type_id, "tax_type": row.tax_type.code if row.tax_type else None,
        "transaction_class": row.transaction_class.name, "mode": row.mode.name,
        "effective_from": row.effective_from, "effective_to": row.effective_to,
        "registration_id": row.registration_id, "legal_basis_id": row.legal_basis_id,
        "availability_version_id": row.availability_version_id,
        "tenant_rate_percent": row.tenant_rate_percent, "tenant_source_citation": row.tenant_source_citation,
        "tenant_source_url": row.tenant_source_url,
        "provider_connection_id": row.provider_connection_id,
        # Every response for a tenant-configured activation carries the label.
        "verification_label": TENANT_CONFIG_LABEL if tenant_config else None,
        "status": row.status.name, "proposed_by": row.proposed_by, "approved_by": row.approved_by,
        "approved_at": row.approved_at, "decision_reason": row.decision_reason, "predecessor_id": row.predecessor_id,
        "created_at": row.created_at, "superseded_at": row.superseded_at,
        "tenant_check_state": row.tenant_check_state, "tenant_checked_by": row.tenant_checked_by,
        "tenant_checked_at": row.tenant_checked_at, "tenant_check_reason": row.tenant_check_reason,
    }
