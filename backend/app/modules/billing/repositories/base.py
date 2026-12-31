"""
modules/billing/repositories/base.py
-------------------------------------
Generic base repository with common CRUD operations.
All billing repositories inherit from this class.
"""

from datetime import date, datetime, timedelta
from typing import Any, Dict, Generic, List, Optional, Sequence, Tuple, Type, TypeVar

from sqlalchemy import asc, desc, func, or_, cast
from sqlalchemy.types import String as SAString
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import (
    AlreadyExistsException,
    BadRequestException,
    NotFoundException,
)

ModelType = TypeVar("ModelType")


def _integrity_error_field(e: IntegrityError) -> str:
    """A safe, user-facing label for a duplicate-key IntegrityError.

    Never interpolate str(e) directly into a client-facing message -- on
    Postgres/psycopg2 that string includes the raw SQL, table/constraint
    internals, and parameter values, all of which would otherwise leak
    straight into a 409 response body. Only the constraint name (already a
    bounded, non-sensitive identifier such as
    "uq_billing_customers_org_code") is used when the driver exposes one.
    """
    constraint_name = getattr(getattr(e.orig, "diag", None), "constraint_name", None)
    return constraint_name or "a unique field"


class BaseRepository(Generic[ModelType]):
    def __init__(self, db: Session, model: Type[ModelType]):
        self.db = db
        self.model = model

    # ── Helpers ──────────────────────────────────────────────────────────────

    @property
    def _has_organization_id(self) -> bool:
        return hasattr(self.model, "organization_id")

    @property
    def _has_is_active(self) -> bool:
        return hasattr(self.model, "is_active")

    @property
    def _has_deleted_at(self) -> bool:
        return hasattr(self.model, "deleted_at")

    @property
    def _has_created_by(self) -> bool:
        return hasattr(self.model, "created_by")

    def _org_filter(self, query, organization_id: int):
        if self._has_organization_id:
            return query.filter(self.model.organization_id == organization_id)
        return query

    def _active_filter(self, query, active_only: bool = True):
        if active_only and self._has_is_active:
            return query.filter(self.model.is_active == True)
        return query

    def _apply_filter(self, query, field: str, value: Any):
        """Apply a filter, supporting comma-separated values as IN clauses."""
        col = getattr(self.model, field, None)
        if col is None:
            return query
        if isinstance(value, str) and "," in value:
            parts = [v.strip() for v in value.split(",") if v.strip()]
            if parts:
                return query.filter(col.in_(parts))
        return query.filter(col == value)

    def _apply_eager_loads(self, query):
        """Subclasses override to add joinedload/selectinload options so list
        paths that serialize relationship-backed model properties (e.g.
        CreditNote.customer_*) don't trigger a per-row lazy-load query (N+1)."""
        return query

    # ── Exists / Count ───────────────────────────────────────────────────────

    def exists(self, organization_id: int, **filters: Any) -> bool:
        query = self.db.query(self.model)
        query = self._org_filter(query, organization_id)
        for field, value in filters.items():
            query = self._apply_filter(query, field, value)
        return query.first() is not None

    def count(
        self,
        organization_id: int,
        active_only: bool = True,
        **filters: Any,
    ) -> int:
        query = self.db.query(func.count(self.model.id))
        query = self._org_filter(query, organization_id)
        query = self._active_filter(query, active_only)
        if self._has_deleted_at:
            query = query.filter(self.model.deleted_at.is_(None))
        for field, value in filters.items():
            if value is not None:
                query = self._apply_filter(query, field, value)
        return query.scalar() or 0

    # ── Create ───────────────────────────────────────────────────────────────

    def create(self, organization_id: int, **data: Any) -> ModelType:
        if self._has_organization_id:
            obj = self.model(organization_id=organization_id, **data)
        else:
            obj = self.model(**data)
        self.db.add(obj)
        try:
            self.db.commit()
        except IntegrityError as e:
            self.db.rollback()
            raise AlreadyExistsException(self.model.__name__, _integrity_error_field(e))
        self.db.refresh(obj)
        return obj

    def create_no_commit(self, organization_id: int, **data: Any) -> ModelType:
        """Same as create() but only flushes -- the row is persisted by the
        caller's own commit. Used inside multi-statement transactions (e.g.
        registration) so this row can never be orphaned/partially seeded if
        the outer transaction later rolls back.

        On a collision, only a SAVEPOINT is rolled back (via begin_nested),
        never the whole session -- a plain self.db.rollback() here would also
        discard every other not-yet-committed row the caller's outer
        transaction is holding (e.g. the Organization/User being registered
        in the same transaction as this seed call)."""
        if self._has_organization_id:
            obj = self.model(organization_id=organization_id, **data)
        else:
            obj = self.model(**data)
        try:
            with self.db.begin_nested():
                self.db.add(obj)
                self.db.flush()
        except IntegrityError as e:
            raise AlreadyExistsException(self.model.__name__, _integrity_error_field(e))
        return obj

    def bulk_create(self, organization_id: int, items: List[Dict[str, Any]]) -> List[ModelType]:
        if self._has_organization_id:
            objs = [self.model(organization_id=organization_id, **item) for item in items]
        else:
            objs = [self.model(**item) for item in items]
        self.db.add_all(objs)
        try:
            self.db.commit()
        except IntegrityError as e:
            self.db.rollback()
            raise AlreadyExistsException(self.model.__name__, str(e))
        for obj in objs:
            self.db.refresh(obj)
        return objs

    # ── Read ─────────────────────────────────────────────────────────────────

    def get_by_id(self, id: int, organization_id: int) -> ModelType:
        query = self.db.query(self.model).filter(self.model.id == id)
        query = self._org_filter(query, organization_id)
        if self._has_deleted_at:
            query = query.filter(self.model.deleted_at.is_(None))
        obj = query.first()
        if not obj:
            raise NotFoundException(self.model.__name__, id)
        return obj

    def get_by_ids(self, ids: List[int], organization_id: int) -> List[ModelType]:
        query = self.db.query(self.model).filter(self.model.id.in_(ids))
        query = self._org_filter(query, organization_id)
        return query.all()

    def get_first(self, organization_id: int, **filters: Any) -> Optional[ModelType]:
        query = self.db.query(self.model)
        query = self._org_filter(query, organization_id)
        for field, value in filters.items():
            query = self._apply_filter(query, field, value)
        return query.first()

    def list_all(
        self,
        organization_id: int,
        active_only: bool = True,
        **filters: Any,
    ) -> List[ModelType]:
        query = self.db.query(self.model)
        query = self._org_filter(query, organization_id)
        query = self._active_filter(query, active_only)
        if self._has_deleted_at:
            query = query.filter(self.model.deleted_at.is_(None))
        for field, value in filters.items():
            if value is not None:
                query = self._apply_filter(query, field, value)
        # Same eager loads as list_paginated: without them every row's
        # customer / plan / quotation was lazy-loaded one query at a time
        # (e.g. /contracts/active and /subscriptions/active ran 2 queries per row).
        query = self._apply_eager_loads(query)
        return query.all()

    # ── Paginated List —───────────────────────────────────────────────────────

    def list_paginated(
        self,
        organization_id: int,
        page: int = 1,
        per_page: int = 20,
        sort_by: Optional[str] = None,
        sort_order: str = "asc",
        active_only: bool = True,
        search_term: Optional[str] = None,
        search_fields: Optional[List[str]] = None,
        date_field: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        extra_conditions: Optional[List[Any]] = None,
        **filters: Any,
    ) -> Dict[str, Any]:
        per_page = min(max(per_page, 1), 200)
        page = max(page, 1)

        filters.pop("search_fields", None)

        base_query = self.db.query(self.model)
        base_query = self._org_filter(base_query, organization_id)
        base_query = self._active_filter(base_query, active_only)
        if self._has_deleted_at:
            base_query = base_query.filter(self.model.deleted_at.is_(None))
        if extra_conditions:
            base_query = base_query.filter(*extra_conditions)

        for field, value in filters.items():
            if value is not None:
                base_query = self._apply_filter(base_query, field, value)

        if date_field and hasattr(self.model, date_field):
            date_col = getattr(self.model, date_field)
            if date_from:
                base_query = base_query.filter(date_col >= self._parse_date_boundary(date_from, "date_from"))
            if date_to:
                # date_to is a calendar day with no time component — push it to the
                # end of that day so rows created later on the same day aren't excluded.
                to_dt = self._parse_date_boundary(date_to, "date_to")
                base_query = base_query.filter(date_col <= to_dt + timedelta(days=1) - timedelta(microseconds=1))

        if search_term and search_fields:
            conditions = []
            for field in search_fields:
                column = getattr(self.model, field)
                # Cast defensively: several repositories list non-string
                # columns (integer FKs, enums) in search_fields, and
                # Postgres has no ILIKE operator for those types -- that
                # previously 500'd on every search request instead of
                # simply not matching. CAST(... AS VARCHAR) makes any
                # column type safely searchable as text.
                if not isinstance(column.type, SAString):
                    column = cast(column, SAString)
                conditions.append(column.ilike(f"%{search_term}%"))
            base_query = base_query.filter(or_(*conditions))

        if sort_by and hasattr(self.model, sort_by):
            order_fn = asc if sort_order == "asc" else desc
            # The id settles equal values, so a row is never on two pages or on none.
            base_query = base_query.order_by(order_fn(getattr(self.model, sort_by)), self.model.id)

        base_query = self._apply_eager_loads(base_query)

        # Fetch the page of rows and the total matching count in a single
        # round trip via a window function, instead of two sequential
        # queries (count() then the page select). On a remote database each
        # round trip costs real, fixed network latency regardless of how
        # small the result set is -- e.g. this is what made the customer
        # search-as-you-type feel sluggish, since every keystroke paid for
        # two full round trips back-to-back.
        windowed_query = base_query.add_columns(func.count().over().label("__total_count"))
        rows = windowed_query.offset((page - 1) * per_page).limit(per_page).all()
        if rows:
            items = [row[0] for row in rows]
            total = rows[0][1]
        else:
            items = []
            # A window function only sees rows the LIMIT/OFFSET actually
            # returned, so zero rows is ambiguous: either there are truly no
            # matches (page 1), or `page` overshot the last page of an
            # otherwise non-empty result set. Only that second, uncommon
            # case pays for a second round trip.
            total = base_query.count() if page > 1 else 0

        return {
            "total": total,
            "page": page,
            "per_page": per_page,
            "pages": (total + per_page - 1) // per_page if total else 0,
            "items": items,
        }

    @staticmethod
    def _parse_date_boundary(value: str, field_name: str) -> datetime:
        """Parse a date_from/date_to query value into a datetime for comparison
        against a timestamp column. Postgres rejects comparing timestamptz to a
        bare string, so this must run before the value reaches the query."""
        try:
            parsed = date.fromisoformat(value[:10])
            return datetime(parsed.year, parsed.month, parsed.day)
        except ValueError:
            raise BadRequestException(f"Invalid {field_name} date: {value!r}. Expected format YYYY-MM-DD.")

    @classmethod
    def _as_date(cls, value: Any, field_name: str = "date") -> date:
        """A real `date` for comparing against a DATE column. SQLAlchemy binds a
        plain string as VARCHAR there, and Postgres has no `date <= varchar`
        operator (SQLite accepts it, so tests alone don't catch it)."""
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return cls._parse_date_boundary(str(value), field_name).date()

    # ── Update ───────────────────────────────────────────────────────────────

    def update(self, id: int, organization_id: int, **data: Any) -> ModelType:
        obj = self.get_by_id(id, organization_id)
        for field, value in data.items():
            if hasattr(obj, field):
                setattr(obj, field, value)
        try:
            self.db.commit()
        except IntegrityError as e:
            self.db.rollback()
            raise AlreadyExistsException(self.model.__name__, str(e))
        self.db.refresh(obj)
        return obj

    def bulk_update(self, items: List[Dict[str, Any]], organization_id: int) -> List[ModelType]:
        updated = []
        for item in items:
            obj_id = item.pop("id", None)
            if not obj_id:
                continue
            query = self.db.query(self.model).filter(self.model.id == obj_id)
            query = self._org_filter(query, organization_id)
            obj = query.first()
            if not obj:
                continue
            for field, value in item.items():
                if hasattr(obj, field):
                    setattr(obj, field, value)
            updated.append(obj)
        try:
            self.db.commit()
        except IntegrityError as e:
            self.db.rollback()
            raise BadRequestException(f"Bulk update failed: {e}")
        for obj in updated:
            self.db.refresh(obj)
        return updated

    # ── Delete ───────────────────────────────────────────────────────────────

    def soft_delete(self, id: int, organization_id: int) -> ModelType:
        obj = self.get_by_id(id, organization_id)
        if self._has_is_active:
            obj.is_active = False
        if self._has_deleted_at:
            obj.deleted_at = func.now()
        self.db.commit()
        self.db.refresh(obj)
        return obj

    def hard_delete(self, id: int, organization_id: int) -> None:
        self.get_by_id(id, organization_id)
        query = self.db.query(self.model).filter(self.model.id == id)
        query = self._org_filter(query, organization_id)
        try:
            query.delete(synchronize_session=False)
            self.db.commit()
        except IntegrityError as e:
            self.db.rollback()
            raise BadRequestException(
                f"{self.model.__name__} cannot be hard deleted while related records still exist"
            ) from e

    def restore(self, id: int, organization_id: int) -> Optional[ModelType]:
        query = self.db.query(self.model)
        query = self._org_filter(query, organization_id)
        query = query.filter(self.model.id == id)
        obj = query.first()
        if obj is None:
            return None
        if self._has_is_active:
            obj.is_active = True
        if hasattr(self.model, "deleted_at"):
            obj.deleted_at = None
        self.db.commit()
        self.db.refresh(obj)
        return obj

    def bulk_hard_delete(self, ids: List[int], organization_id: int) -> int:
        query = self.db.query(self.model).filter(self.model.id.in_(ids))
        query = self._org_filter(query, organization_id)
        # Same IntegrityError handling as hard_delete: a selected record that
        # still has related rows (a customer's contacts, invoices, payments)
        # used to escape as an unhandled 500.
        try:
            deleted = query.delete(synchronize_session="fetch")
            self.db.commit()
        except IntegrityError as e:
            self.db.rollback()
            raise BadRequestException(
                f"{self.model.__name__} records cannot be hard deleted while related records still exist. "
                "Deactivate them instead, or remove the related records first."
            ) from e
        return deleted

    # ── Search ───────────────────────────────────────────────────────────────

    def search_by_name(
        self,
        organization_id: int,
        term: str,
        name_field: str = "name",
        active_only: bool = True,
        limit: int = 20,
    ) -> List[ModelType]:
        limit = min(max(limit, 1), 200)
        query = self.db.query(self.model)
        query = self._org_filter(query, organization_id)
        query = self._active_filter(query, active_only)
        query = query.filter(getattr(self.model, name_field).ilike(f"%{term}%"))
        return query.limit(limit).all()

    def search_by_status(
        self,
        organization_id: int,
        status_value: str,
        status_field: str = "status",
        active_only: bool = True,
    ) -> List[ModelType]:
        query = self.db.query(self.model)
        query = self._org_filter(query, organization_id)
        query = self._active_filter(query, active_only)
        query = self._apply_filter(query, status_field, status_value)
        return query.all()
