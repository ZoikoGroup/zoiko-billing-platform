"""Pause or resume a country's tax in one action (item 111).

One request covers every open sale type of the country and one decision by a different person carries it out, through the same
market availability versions, approval records and audit entries as the long way round. Pausing publishes a SUSPENDED version of
each open sale type: new governed invoices are held; issued invoices, their PDFs and their credit notes do not change. Resuming
publishes again what was open before the pause: same mode, same gates and evidence, checked again. Nothing here commits."""
from typing import Optional

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, ConflictException
from app.modules.tax.enums import PlatformVersionStatus as S
from app.modules.tax.enums import TaxOperatingMode
from app.modules.tax.policy_models import TaxMarketAvailabilityVersion as V
from app.modules.tax.policy_service import MarketAvailabilityService
from app.modules.tax.registry_models import TaxJurisdiction, TaxTypeDefinition

_WAITING = (S.IN_APPROVAL, S.APPROVED)
#: Short names people use; every other country goes by its name in the registry.
_LABELS = {"GB": "UK"}


def list_states(db: Session) -> list:
    """Every country that has an open or paused market, or a pause request waiting, by name."""
    codes = {country or code for country, code in db.query(TaxJurisdiction.country_code, TaxJurisdiction.code).join(
        V, V.jurisdiction_id == TaxJurisdiction.id).filter(V.status.in_((S.ACTIVE, *_WAITING)))}
    states = [MarketPauseService(db, code).state() for code in codes]
    return sorted((s for s in states if s["state"] != "NOT_OPEN" or s["waiting"]), key=lambda s: s["name"])


class MarketPauseService:
    """Covers every tax and sale type of the country, its states and provinces included."""

    def __init__(self, db: Session, country: str):
        self.db = db
        self.country = (country or "").strip().upper()
        places = db.query(TaxJurisdiction).filter(or_(
            TaxJurisdiction.country_code == self.country,
            and_(TaxJurisdiction.country_code.is_(None), TaxJurisdiction.code == self.country))).order_by(TaxJurisdiction.id).all()
        if not places:
            raise BadRequestException(f"{self.country or 'This country'} is not set up on this platform.")
        self.places = [p.id for p in places]
        top = next((p for p in places if p.code == self.country), places[0])
        self.label = _LABELS.get(self.country, top.name)
        taxes = [code for (code,) in db.query(TaxTypeDefinition.code).join(V, V.tax_type_id == TaxTypeDefinition.id).filter(
            V.jurisdiction_id.in_(self.places), V.status == S.ACTIVE).distinct().order_by(TaxTypeDefinition.code)]
        self.name = f"{self.label} {', '.join(taxes) or 'tax'}"
        self.svc = MarketAvailabilityService(db)

    def _rows(self, statuses, lock: bool = False) -> list:
        q = self.db.query(V).filter(V.jurisdiction_id.in_(self.places), V.status.in_(statuses)).order_by(V.id)
        return (q.with_for_update().populate_existing() if lock else q).all()

    def _marker(self, action: str) -> str:
        return f"{action.capitalize()} {self.label}: every sale type"

    def _is_ours(self, row, action: str) -> bool:
        # "Pause UK VAT" is how the first version of this action (item 111) marked its requests; one may still be waiting.
        return row.notes == self._marker(action) or (self.country == "GB" and row.notes == f"{action.capitalize()} UK VAT")

    def _waiting(self, lock: bool = False) -> tuple:
        for action in ("pause", "resume"):
            rows = [r for r in self._rows(_WAITING, lock) if self._is_ours(r, action)]
            if rows:
                return action, rows
        return None, []

    def _before_pause(self, row) -> Optional[V]:
        """What was published before the pause of this sale type."""
        while row is not None and row.mode == TaxOperatingMode.SUSPENDED:
            row = self.db.get(V, row.predecessor_id) if row.predecessor_id else None
        return row

    def state(self) -> dict:
        active = self._rows((S.ACTIVE,))
        paused = [r for r in active if r.mode == TaxOperatingMode.SUSPENDED]
        action, waiting = self._waiting()
        request = self.svc.approvals.get_request(waiting[0].approval_request_id) if waiting else None
        last = max(paused, key=lambda r: r.id, default=None)
        why = self.svc.approvals.get_request(last.approval_request_id) if last is not None and last.approval_request_id else None
        return {
            "country": self.country, "label": self.label, "name": self.name,
            "state": "NOT_OPEN" if not active else "PAUSED" if len(paused) == len(active) else "PARTLY_PAUSED" if paused else "OPEN",
            "sale_types": [{"transaction_class": r.transaction_class.name, "mode": r.mode.name} for r in active],
            "paused_at": last.published_at if last is not None else None, "paused_reason": why.reason if why is not None else None,
            "waiting": None if not waiting else {
                "action": action, "reason": request.reason, "requested_by": waiting[0].maker_user_id,
                "requested_at": waiting[0].submitted_at, "versions": [r.id for r in waiting]},
            "scheduled": [r.id for r in self._rows((S.SCHEDULED,))],
        }

    def request(self, *, actor_id: int, action: str, reason: str) -> dict:
        self.db.query(TaxJurisdiction.id).filter(TaxJurisdiction.id.in_(self.places)).order_by(
            TaxJurisdiction.id).with_for_update().all()
        if self._waiting()[1]:
            raise ConflictException(f"A request to pause or resume {self.name} is already waiting for approval.")
        active = self._rows((S.ACTIVE,))
        if action == "pause":
            plan = [(r, TaxOperatingMode.SUSPENDED, False, r.gates) for r in active if r.mode != TaxOperatingMode.SUSPENDED]
            nothing = f"{self.name} is not open, so there is nothing to pause."
        else:
            old = [(r, self._before_pause(r)) for r in active if r.mode == TaxOperatingMode.SUSPENDED]
            plan = [(r, o.mode, o.tenant_config_permitted, o.gates) for r, o in old if o is not None]
            nothing = f"{self.name} is not paused, so there is nothing to resume."
        if not plan:
            raise BadRequestException(nothing)
        for row, mode, permitted, gates in plan:
            new = self.svc.draft(actor_id=actor_id, jurisdiction_id=row.jurisdiction_id, tax_type_id=row.tax_type_id,
                                 transaction_class=row.transaction_class, mode=mode, tenant_config_permitted=permitted,
                                 gates=gates, notes=self._marker(action))
            self.svc.validate(actor_id=actor_id, version_id=new.id)
            if new.validation_errors:
                raise BadRequestException(f"{self.name} cannot be {action}d: {'; '.join(new.validation_errors)}")
            self.svc.submit(actor_id=actor_id, version_id=new.id, reason=reason)
        return self.state()

    def decide(self, *, actor_id: int, approve: bool, reason: str) -> dict:
        """All sale types or none: a refusal on one raises, and the caller's transaction is dropped."""
        _, rows = self._waiting(lock=True)
        if not rows:
            raise ConflictException(f"No request to pause or resume {self.name} is waiting.")
        for row in rows:
            if not approve:
                self.svc.reject(actor_id=actor_id, version_id=row.id, reason=reason)
                continue
            if row.status == S.IN_APPROVAL:
                self.svc.approve(actor_id=actor_id, version_id=row.id, reason=reason)
            self.svc.publish(actor_id=actor_id, version_id=row.id, reason=reason)
        return self.state()
