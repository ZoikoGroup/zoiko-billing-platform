"""C04-T30 (decided 9 Dec, pending CTO confirmation): Billing keeps no ledger; the ZoikoSuite export is the boundary.
The export's per record type and currency reconciliation is what proves invoices, payments, notes and tax lines
reached the ledger owner, and what flags a difference. These tests pin both halves of the decision."""
import re

import pytest

from app.database import Base
from app.modules.billing.models import CreditNoteStatus
from tests.test_accounting_export import records, run, world_with_documents, zs  # noqa: F401  (fixtures and helpers)
from tests.test_tax_phase3a_governed import w  # noqa: F401  (fixture)

RECORD_TYPES = {"invoice", "payment", "credit_note", "debit_note", "tax_component", "debit_note_tax_line"}
ROW_KEYS = {"billing_count", "billing_total", "exported_count", "exported_total", "count_difference",
            "total_difference", "matched"}


def test_billing_has_no_general_ledger_tables():
    """Decision 4: no ledger in Billing. A table named like a ledger or journal means the boundary moved: decide again."""
    import app.modules.billing.models  # noqa: F401
    import app.modules.tax.models  # noqa: F401

    pattern = re.compile(r"(^|_)(ledger|journal|gl)(_|$)|general_ledger|chart_of_accounts")
    assert [t for t in Base.metadata.tables if pattern.search(t)] == []


def test_the_reconciliation_covers_every_record_type_per_currency(w, zs):
    world_with_documents(w)
    out = run(w)
    by_type = out["reconciliation"]["by_type"]
    assert set(by_type) == RECORD_TYPES
    assert set(by_type["payment"]) == {"GBP", "USD"}
    for rtype, currencies in by_type.items():
        for currency, row in currencies.items():
            assert set(row) == ROW_KEYS, (rtype, currency)
            assert row["matched"] is True and row["count_difference"] == 0 and row["total_difference"] == "0.00"
    assert out["reconciled"] is True and out["reconciliation"]["stale_exported_records"] == 0


def test_a_voided_note_is_re_sent_as_a_revision_and_the_totals_still_agree(w, zs):
    """A source change is never silent: the ledger owner receives a revision that names the old key."""
    docs = world_with_documents(w)
    run(w)
    old_key = records(w, record_type="credit_note", record_id=docs["cn"].id)[0].idempotency_key
    docs["cn"].status = CreditNoteStatus.VOIDED
    w["db"].commit()
    again = run(w)
    rows = records(w, record_type="credit_note", record_id=docs["cn"].id)
    assert {r.status for r in rows} == {"sent", "superseded"}
    assert next(r for r in rows if r.status == "sent").supersedes_key == old_key
    assert again["reconciled"] is True


def test_the_export_is_the_only_outbound_path_for_ledger_data(w, zs):
    """Everything the ledger owner receives is in the sink's entries, keyed and revisioned; nothing else is written."""
    world_with_documents(w)
    run(w)
    sent = records(w, status="sent")
    assert len(sent) == len(zs.entries) and {r.idempotency_key for r in sent} == set(zs.entries)
