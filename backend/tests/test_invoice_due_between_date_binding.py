"""GET /invoices/due-between compared invoices.due_date (DATE) with ISO strings.
Postgres rejects that ("operator does not exist: date >= character varying");
SQLite accepts it, so the compiled Postgres SQL is checked as well as the rows."""
import re
from datetime import date, timedelta

from sqlalchemy import event
from sqlalchemy.dialects.postgresql import psycopg

from app.modules.billing.models import Invoice
from app.modules.billing.repositories.invoice import InvoiceRepository
from tests.conftest import make_customer, make_organization


def test_due_between_binds_real_dates_and_includes_both_ends(db_session):
    org = make_organization(db_session, code="DUEB", name="Due Between")
    customer = make_customer(db_session, org.id)
    start, end = date(2026, 3, 1), date(2026, 3, 31)
    for n, due in enumerate((start - timedelta(days=1), start, end, end + timedelta(days=1))):
        db_session.add(Invoice(
            organization_id=org.id, customer_id=customer.id, invoice_number=f"DUEB-{n}",
            issue_date=date(2026, 2, 1), due_date=due,
        ))
    db_session.commit()

    compiled = []
    event.listen(db_session, "do_orm_execute",
                 lambda state: compiled.append(str(state.statement.compile(dialect=psycopg.dialect()))))
    repo = InvoiceRepository(db_session)
    for args in ((start.isoformat(), end.isoformat()), (start, end)):
        rows = repo.list_due_between(org.id, *args)
        assert {r.invoice_number for r in rows} == {"DUEB-1", "DUEB-2"}

    dated = [sql for sql in compiled if "due_date >=" in sql]
    assert len(dated) == 2
    for sql in dated:
        assert not re.search(r"due_date [<>]= %\(\w+\)s::VARCHAR", sql), sql
