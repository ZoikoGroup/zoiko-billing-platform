"""
modules/super_admin/organization_purge_service.py
-------------------------------------------------
Permanent (hard) deletion of an Organization and every row that belongs to it.

This is the ONLY code path that physically removes a tenant. The documented
default offboarding path remains the governed, non-destructive
``TenantLifecycleService`` transition (SUSPENDED -> DEACTIVATING ->
DEACTIVATED), which preserves billing history. A purge is reserved for
demo/test cleanup and right-to-erasure requests, and is gated at the router by
an exact ``organization_code`` confirmation plus a mandatory reason.

Why this is metadata-driven instead of a hand-written table list:
  * 86 tables carry ``organization_id`` and most FKs are ``ON DELETE RESTRICT``
    — a naïve ``DELETE FROM organizations`` fails, and a hand-maintained
    ordering drifts the moment a new table is added.
  * Some tables belong to the tenant transitively via FK (AI conversation
    trees, commercial/platform rows) without their own ``organization_id``.

Algorithm:
  1. Seed every table that has an ``organization_id`` column with the rows
     whose value equals the target org, plus the ``organizations`` row itself.
  2. Breadth-first follow every FOREIGN KEY edge from the rows already
     selected to collect the rest of the tenant graph (this catches the
     transitive children).
  3. Delete the collected rows child-before-parent. A table may only be
     deleted once no *remaining* table holds a RESTRICT / NO ACTION FK into
     it; SET NULL and CASCADE children never block.
  4. Record the purge on the platform audit trail (organization_id left NULL,
     because the row it referred to no longer exists).

Everything runs inside the caller's transaction: a single ``commit`` makes the
purge durable, a rollback removes all of it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Dict, Iterable, Set, Tuple

from sqlalchemy import delete as sa_delete
from sqlalchemy import literal, select, text, tuple_, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import ConflictException
from app.database import Base
from app.modules.super_admin.audit_service import PlatformAuditService
from app.modules.super_admin.models import PlatformAuditAction

logger = logging.getLogger("zoiko_billing.super_admin.purge")

# FK delete actions that do NOT require the referenced row to be removed first.
_NON_BLOCKING_FK_ACTIONS = {"CASCADE", "SET NULL", "SET DEFAULT"}

# The canonical tenant key. ``tenant_id`` (used by the AI context tables) is
# reached through its FK edge, so it does not need seeding here.
_ORG_COLUMN = "organization_id"

# Max SELECTs combined into one UNION ALL round trip.
_UNION_CHUNK = 80

_Pk = Tuple[object, ...]  # int for most tables; str for e.g. import_sessions

# The platform's own commercial organization (see chatbot/context/ai_context.py,
# which creates it on demand for Super Admin conversations). Never purgeable.
PLATFORM_ORGANIZATION_CODE = "ZOIKO_PLATFORM"


class PurgeDependencyError(RuntimeError):
    """Raised when the FK graph cannot be unwound (unexpected RESTRICT cycle)."""


@dataclass
class PurgeResult:
    organization_id: int
    organization_code: str
    organization_name: str
    tables_deleted: int
    rows_deleted: int
    per_table: Dict[str, int] = field(default_factory=dict)


def _pk_columns(table):
    return list(table.primary_key.columns)


def _pk_type_key(column) -> str:
    """Group key for primary-key columns that PostgreSQL can UNION together
    (Integer/BigInteger share one affinity; String/Text another)."""
    affinity = getattr(column.type, "_type_affinity", None) or type(column.type)
    return affinity.__name__


def _pk_predicate(table, rows: Iterable[_Pk]):
    rows = list(rows)
    cols = _pk_columns(table)
    if len(cols) == 1:
        return cols[0].in_([r[0] for r in rows])
    return tuple_(*cols).in_(rows)


def count_financial_records(db: Session, organization_id: int) -> Dict[str, int]:
    """Billing history a purge would destroy: the tenant's own invoices and
    payments (Plane 2) and what Zoiko billed the tenant (Plane 1). A purge
    with any of these must be explicitly confirmed as a data-erasure request;
    otherwise the organization should be deactivated, keeping its records."""
    from sqlalchemy import func

    from app.modules.billing.models import Invoice, Payment
    from app.modules.commercial.models import CommercialAccount, PlatformInvoice, PlatformPayment

    account_ids = [
        a for (a,) in db.query(CommercialAccount.id).filter(CommercialAccount.organization_id == organization_id).all()
    ]

    def platform_count(model) -> int:
        if not account_ids:
            return 0
        return db.query(func.count(model.id)).filter(model.commercial_account_id.in_(account_ids)).scalar() or 0

    return {
        "invoices": db.query(func.count(Invoice.id)).filter(Invoice.organization_id == organization_id).scalar() or 0,
        "payments": db.query(func.count(Payment.id)).filter(Payment.organization_id == organization_id).scalar() or 0,
        "platform_invoices": platform_count(PlatformInvoice),
        "platform_payments": platform_count(PlatformPayment),
    }


def retained_document_tables() -> list:
    """The tables whose rows are kept with an issued document (billing/issued_document_retention.json, entries only added)."""
    import json
    from pathlib import Path

    import app.modules.billing as billing

    text_ = (Path(billing.__file__).parent / "issued_document_retention.json").read_text(encoding="utf-8")
    return sorted(json.loads(text_)["tables"])


def issued_documents_reason(db: Session, organization_id: int):
    """Item 358: why an organization that issued documents cannot be deleted, or None. Nobody can override it, also not for a
    data-erasure request: the details of an issued document are kept as long as the document."""
    from sqlalchemy import func

    tables = [Base.metadata.tables[name] for name in retained_document_tables()]
    if not any(db.execute(select(t.c.id).where(t.c.organization_id == organization_id).limit(1)).first() for t in tables):
        return None
    snapshots = Base.metadata.tables["document_issuer_snapshots"]
    n = db.execute(select(func.count()).select_from(snapshots).where(snapshots.c.organization_id == organization_id)).scalar() or 0
    what = "1 issued document" if n == 1 else f"{n} issued documents"
    return (f"This organization has {what} (invoices, credit notes and debit notes) that must be kept, so it can't be deleted. "
            "Deactivate it instead.")


def describe_financial_records(counts: Dict[str, int]) -> str:
    """'12 invoices, 4 payments and 2 Zoiko plan invoices' — empty when none."""
    labels = (
        ("invoices", "invoice", "invoices"),
        ("payments", "payment", "payments"),
        ("platform_invoices", "Zoiko plan invoice", "Zoiko plan invoices"),
        ("platform_payments", "Zoiko plan payment", "Zoiko plan payments"),
    )
    parts = [f"{counts[k]} {one if counts[k] == 1 else many}" for k, one, many in labels if counts.get(k)]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


class OrganizationPurgeService:
    def __init__(self, db: Session):
        self.db = db

    # ── public API ──────────────────────────────────────────────────────────

    def purge(self, organization, *, actor, reason: str) -> PurgeResult:
        """Permanently delete *organization* and all of its tenant data.

        Does NOT commit — the caller owns the transaction boundary.
        """
        org_id = int(organization.id)
        kept = issued_documents_reason(self.db, org_id)
        if kept:                                    # item 358: every way in ends here, whatever was confirmed
            raise ConflictException(kept, "ISSUED_DOCUMENTS_KEPT")
        org_code = organization.organization_code
        org_name = organization.organization_name
        # Snapshot the fields the audit row needs before the row disappears.
        old_values = {
            "organization_name": org_name,
            "organization_code": org_code,
            "is_active": bool(organization.is_active),
            "lifecycle_state": getattr(
                getattr(organization, "lifecycle_state", None), "value", None
            ),
            "created_at": organization.created_at,
        }

        pending = self._collect(org_id)
        self._enable_tax_erasure()
        per_table = self._delete_all(pending)
        rows_deleted = sum(per_table.values())

        # organization_id is deliberately NULL: the FK it would point at is
        # gone, and the surrogate entity_id below still identifies the tenant.
        PlatformAuditService(self.db).log_no_commit(
            actor_id=getattr(actor, "id", None),
            actor_role="super_admin",
            action=PlatformAuditAction.DELETE,
            entity_type="Organization",
            entity_id=org_id,
            organization_id=None,
            old_values=old_values,
            reason=reason,
            metadata={
                "purge": True,
                "organization_code": org_code,
                "tables_deleted": len(per_table),
                "rows_deleted": rows_deleted,
            },
        )

        logger.warning(
            "HARD PURGE of organization %s (%s) by actor %s: %d rows across %d tables — %s",
            org_code,
            org_id,
            getattr(actor, "email", getattr(actor, "id", None)),
            rows_deleted,
            len(per_table),
            reason,
        )
        return PurgeResult(
            organization_id=org_id,
            organization_code=org_code,
            organization_name=org_name,
            tables_deleted=len(per_table),
            rows_deleted=rows_deleted,
            per_table=per_table,
        )

    @staticmethod
    def _platform_tables() -> Set[str]:
        """Platform-level reference tables that are never tenant data
        (ZB-TAX-ARCH-001 §12.1). Their only links to tenant rows are SET NULL
        user references, so the BFS must not walk into them: a tenant purge
        never deletes platform reference data (and tax_source_artifacts is
        keyed by a text hash, which Postgres cannot UNION with integer keys)."""
        from app.modules.tax.policy_models import POLICY_TABLES
        from app.modules.tax.registry_models import REGISTRY_TABLES
        from app.modules.tax.provider_models import PROVIDER_PLATFORM_TABLES

        return set(REGISTRY_TABLES) | set(POLICY_TABLES) | set(PROVIDER_PLATFORM_TABLES)

    def _enable_tax_erasure(self) -> None:
        """Retained tax evidence (ZB-TAX-ARCH-001 Phase 2) refuses deletion
        except inside this purge. On Postgres the guard triggers read a
        transaction-scoped flag (SET LOCAL ends with this transaction); the
        ORM guard reads session.info. Statutory retention vs. erasure is an
        open legal question — see backend/docs/TAX_PHASE2.md."""
        from app.modules.tax.models import ERASURE_FLAG

        self.db.info[ERASURE_FLAG] = True
        if self.db.get_bind().dialect.name == "postgresql":
            self.db.execute(text(f"SET LOCAL {ERASURE_FLAG} = 'on'"))

    # ── collection ──────────────────────────────────────────────────────────

    def _collect(self, org_id: int) -> Dict[str, Set[_Pk]]:
        """Return ``{table_name: {primary-key tuples}}`` for the whole tenant."""
        metadata = Base.metadata
        tables = metadata.tables

        # parent table -> [(child table, child fk column, parent referenced column, ondelete)]
        children: Dict[str, list] = {}
        platform_tables = self._platform_tables()
        for child_name, child in tables.items():
            if child_name in platform_tables:
                continue
            for fk in child.foreign_keys:
                parent_name = fk.column.table.name
                children.setdefault(parent_name, []).append(
                    (child_name, fk.parent.name, fk.column.name, fk.ondelete)
                )

        pending: Dict[str, Set[_Pk]] = {}

        def run_batched(selects) -> Dict[str, Set[_Pk]]:
            """Run many ``SELECT '<table>', <pk>`` as a few UNION ALL queries.

            Round trips dominate on a remote database (hundreds of per-edge
            queries took >1 min), so edges are combined into chunks.

            ``selects`` holds ``(pk column, select)`` pairs. PostgreSQL refuses a
            UNION whose branches mix key types ("UNION types integer and
            character varying cannot be matched", e.g. import_sessions has a
            String(36) id), so each key type is unioned separately.
            """
            by_type: Dict[str, list] = {}
            for pk_col, stmt in selects:
                by_type.setdefault(_pk_type_key(pk_col), []).append(stmt)
            found: Dict[str, Set[_Pk]] = {}
            for group in by_type.values():
                for i in range(0, len(group), _UNION_CHUNK):
                    chunk = group[i : i + _UNION_CHUNK]
                    stmt = chunk[0] if len(chunk) == 1 else union_all(*chunk)
                    for table_name, pk in self.db.execute(stmt).all():
                        found.setdefault(table_name, set()).add((pk,))
            return found

        def absorb(found: Dict[str, Set[_Pk]]) -> Dict[str, Set[_Pk]]:
            fresh_by_table: Dict[str, Set[_Pk]] = {}
            for table_name, pks in found.items():
                bucket = pending.setdefault(table_name, set())
                fresh = pks - bucket
                if fresh:
                    bucket.update(fresh)
                    fresh_by_table[table_name] = fresh
            return fresh_by_table

        # Seed 1: the organization row itself. Seed 2: every table that keys
        # directly on the org — all in one batched round trip.
        frontier = absorb({"organizations": {(org_id,)}})
        seeds = []
        for table_name, table in tables.items():
            if _ORG_COLUMN not in table.columns:
                continue
            cols = _pk_columns(table)
            if len(cols) != 1:
                continue
            seeds.append(
                (
                    cols[0],
                    select(literal(table_name).label("t"), cols[0].label("pk")).where(
                        table.columns[_ORG_COLUMN] == org_id
                    ),
                )
            )
        for table_name, pks in absorb(run_batched(seeds)).items():
            frontier.setdefault(table_name, set()).update(pks)

        # BFS across FK edges, one batched round per level, to pick up
        # transitive (non-org-column) children.
        while frontier:
            selects = []
            for parent_name, parent_pks in frontier.items():
                parent = tables[parent_name]
                parent_predicate = _pk_predicate(parent, parent_pks)
                for child_name, child_col, parent_col, _ondelete in children.get(parent_name, []):
                    child = tables[child_name]
                    cols = _pk_columns(child)
                    if len(cols) != 1:
                        continue
                    referenced = select(parent.columns[parent_col]).where(parent_predicate)
                    selects.append(
                        (
                            cols[0],
                            select(literal(child_name).label("t"), cols[0].label("pk")).where(
                                child.columns[child_col].in_(referenced)
                            ),
                        )
                    )
            frontier = absorb(run_batched(selects))

        return pending

    # ── deletion ────────────────────────────────────────────────────────────

    def _blocking_parents(self, pending: Dict[str, Set[_Pk]]) -> Dict[str, Set[str]]:
        """parent table -> child tables holding a RESTRICT/NO ACTION FK into it."""
        metadata = Base.metadata
        pending_names = set(pending)
        blocking: Dict[str, Set[str]] = {}
        for child_name in pending_names:
            child = metadata.tables[child_name]
            for fk in child.foreign_keys:
                action = (fk.ondelete or "NO ACTION").upper()
                if action in _NON_BLOCKING_FK_ACTIONS:
                    continue
                parent_name = fk.column.table.name
                if parent_name == child_name:
                    continue  # self-reference handled by the retry below
                blocking.setdefault(parent_name, set()).add(child_name)
        return blocking

    def _delete_all(self, pending: Dict[str, Set[_Pk]]) -> Dict[str, int]:
        # Fast path: no per-table SAVEPOINT (each one costs 2 extra round
        # trips). If anything trips an FK, roll back the single outer
        # savepoint and redo it with the retrying slow path.
        try:
            with self.db.begin_nested():
                return self._delete_pass(pending, savepoints=False)
        except IntegrityError:
            return self._delete_pass(pending, savepoints=True)

    def _delete_pass(self, pending: Dict[str, Set[_Pk]], *, savepoints: bool) -> Dict[str, int]:
        metadata = Base.metadata
        remaining: Dict[str, Set[_Pk]] = {k: set(v) for k, v in pending.items() if v}
        blocking = self._blocking_parents(remaining)
        per_table: Dict[str, int] = {}

        while remaining:
            progressed = False
            for table_name in list(remaining):
                blockers = {b for b in blocking.get(table_name, set()) if b != table_name}
                if blockers & set(remaining):
                    continue
                table = metadata.tables[table_name]
                rows = remaining.pop(table_name)
                try:
                    if savepoints:
                        # SAVEPOINT per table: on Postgres a failed statement
                        # poisons the whole transaction, so a retry on the next
                        # pass is only possible after rolling back to here.
                        with self.db.begin_nested():
                            self.db.execute(
                                sa_delete(table).where(_pk_predicate(table, rows))
                            )
                    else:
                        self.db.execute(
                            sa_delete(table).where(_pk_predicate(table, rows))
                        )
                except IntegrityError:
                    if not savepoints:
                        raise
                    # Either an unexpected non-collected referencing row, or a
                    # self-referential RESTRICT edge — put it back and retry on
                    # the next pass once other tables have been cleared.
                    remaining[table_name] = rows
                    continue
                per_table[table_name] = per_table.get(table_name, 0) + len(rows)
                progressed = True
            if not progressed:
                stuck = ", ".join(sorted(remaining))
                raise PurgeDependencyError(
                    "Could not resolve the tenant's foreign-key order; still "
                    f"holding rows in: {stuck}. No data was committed."
                )

        return per_table
