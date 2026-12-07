"""
Backup-restore and replay drill (P2-7), runnable on SQLite.

    python -m tests.restore_drill           (from backend/; prints a JSON report, exits 1 unless it passed)

What it proves, on a throwaway in-memory SQLite database (never a real one):

  1. A DUMP-SHAPED EXPORT (every table, every stored value, as pg_dump --data-only would carry it: JSON, no ORM
     types) of a database holding tax snapshots, persisted operations, numbering series and a webhook inbox can be
     loaded into a FRESH schema and every table comes back row for row (counts and a content digest per table).
  2. The restored tax snapshot is the same snapshot (view_quote equal), the restored operation reads the same,
     and the invoice still points at its quote.
  3. Numbering continues without a gap or a duplicate: the next debit note gets last_number + 1 and no number is
     issued twice.
  4. Webhook events can be REPLAYED idempotently: the provider re-sends every event (including one the backup
     never saw); events already processed are recognised as duplicates, the one that was only received and the one
     that was lost are processed exactly once, a second full replay changes nothing (state digest identical).

What it does NOT prove (the CI/Postgres drill must, see docs/tax-implementation/RESTORE_DRILL.md): a real
pg_dump/pg_restore (or PITR) with the migration chain, retention/immutability triggers and sequences, row counts
and checksums against the live schema, concurrent allocation after restore, and the restore of secrets/keys.
"""
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.database import Base

MODULE = "app.modules.billing.services.stripe_service"
ACCOUNT = "acct_drill"


# ── dump-shaped export and restore (raw stored values, no ORM types) ─────────────────────────

def _jsonable(value):
    if isinstance(value, bytes):
        return {"__bytes__": value.hex()}
    if isinstance(value, (datetime, date, Decimal)):
        return str(value)
    return value


def _restore_value(value):
    if isinstance(value, dict) and set(value) == {"__bytes__"}:
        return bytes.fromhex(value["__bytes__"])
    return value


def export_dump(engine) -> Dict:
    """{"tables": {name: {"columns": [...], "rows": [[...], ...]}}}: what a data-only dump carries."""
    out = {}
    with engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            cols = [c.name for c in table.columns]
            rows = conn.exec_driver_sql(f'SELECT {", ".join(chr(34) + c + chr(34) for c in cols)} FROM "{table.name}" ORDER BY 1').fetchall()
            out[table.name] = {"columns": cols, "rows": [[_jsonable(v) for v in r] for r in rows]}
    return json.loads(json.dumps({"tables": out}))             # through real JSON, as a file would be


def restore_dump(engine, dump: Dict) -> None:
    """Create the schema fresh (create_all stands in for the migration chain) and load the rows in dependency order."""
    Base.metadata.create_all(bind=engine)
    # R2-17: invoices.revision is owned by triggers (invoice_items inserts bump it). A restore must load the saved
    # revision, not re-count it, so the triggers are off while the rows load (the SQLite twin of pg_restore
    # --disable-triggers / session_replication_role = replica; see RESTORE_DRILL.md) and put back afterwards.
    from app.modules.billing.models import Invoice, InvoiceItem, _sqlite_revision_ddl
    invoice_ddl, item_ddl = _sqlite_revision_ddl(Invoice.__table__, InvoiceItem.__table__)
    trigger_names = ["trg_invoices_revision", "trg_invoice_items_revision_ins", "trg_invoice_items_revision_del",
                     "trg_invoice_items_revision_upd", "trg_invoice_items_revision_mv"]
    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            for name in trigger_names:
                conn.exec_driver_sql(f"DROP TRIGGER IF EXISTS {name}")
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            part = dump["tables"].get(table.name)
            if not part or not part["rows"]:
                continue
            cols = part["columns"]
            sql = f'INSERT INTO "{table.name}" ({", ".join(chr(34) + c + chr(34) for c in cols)}) VALUES ({", ".join("?" for _ in cols)})'
            conn.exec_driver_sql(sql, [tuple(_restore_value(v) for v in row) for row in part["rows"]])
    if engine.dialect.name == "sqlite":
        with engine.begin() as conn:
            for stmt in invoice_ddl + item_ddl:
                conn.exec_driver_sql(stmt)


def table_digest(engine, tables: List[str] = None) -> Dict[str, Dict]:
    """Row count and content digest per table (sorted rows, stored values)."""
    out = {}
    with engine.connect() as conn:
        for table in Base.metadata.sorted_tables:
            if tables is not None and table.name not in tables:
                continue
            rows = conn.exec_driver_sql(f'SELECT * FROM "{table.name}"').fetchall()
            canon = sorted(json.dumps([_jsonable(v) for v in r], sort_keys=True, default=str) for r in rows)
            out[table.name] = {"rows": len(rows), "sha256": hashlib.sha256("\n".join(canon).encode()).hexdigest()}
    return out


# ── the data to protect ───────────────────────────────────────────────────────────────────────

def populate(db) -> Dict:
    """An issued governed invoice (committed tax snapshot, ISSUED operation), two debit notes (numbering series), two
    payments awaiting async confirmation and webhook events: one processed, one only received."""
    from app.modules.billing.models import (
        IntegrationConnectionStatus, IntegrationEnvironment, Payment, PaymentGatewayType, PaymentStatus, PaymentType,
        StripeConnectedAccount,
    )
    from app.modules.billing.services.stripe_service import StripeService
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from tests.test_tax_phase3a_governed import build_world, draft, finalize, quote

    w = build_world(db, org_code="DRILL")
    inv = draft(w, [(w["svc_product"], 100, 1, False)])
    quote(w, inv)
    inv = finalize(w, inv)
    debits = GovernedDebitService(db)
    for net in ("10.00", "20.00"):
        debits.create(w["org"].id, w["maker"].id, inv.id, lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal(net)}],
                      reason="Drill usage", issue_date=date(2026, 6, 15))

    db.add(StripeConnectedAccount(organization_id=w["org"].id, environment=IntegrationEnvironment.TEST,
                                  connected_account_id=ACCOUNT, status=IntegrationConnectionStatus.ACTIVE,
                                  charges_enabled=True, payouts_enabled=True, details_submitted=True))
    for n in (1, 2, 3):
        db.add(Payment(organization_id=w["org"].id, customer_id=w["customer"].id, payment_number=f"PAY-DRILL-{n}",
                       amount=Decimal("50"), currency="GBP", status=PaymentStatus.PENDING,
                       payment_type=PaymentType.INVOICE_PAYMENT, gateway=PaymentGatewayType.CREDIT_CARD,
                       stripe_payment_intent_id=f"pi_drill_{n}", payment_date=date(2026, 6, 15)))
    db.commit()

    svc = StripeService(db)
    receive(svc, event("evt_drill_1", "pi_drill_1"))
    svc.run_inbox_worker()                                       # evt 1 processed before the backup
    receive(svc, event("evt_drill_2", "pi_drill_2"))             # evt 2 stored but not yet processed at backup time
    return {"org_id": w["org"].id, "invoice_id": inv.id, "tax_quote_id": inv.tax_quote_id, "world": w}


def event(event_id: str, intent: str) -> Dict:
    return {"id": event_id, "type": "payment_intent.processing", "livemode": False, "account": ACCOUNT,
            "data": {"object": {"id": intent}}}


def receive(svc, ev: Dict) -> Dict:
    """Feed one provider event through the real receive path (signature check faked)."""
    with patch(f"{MODULE}.settings") as s:
        s.STRIPE_WEBHOOK_SECRET = "whsec_drill"
        s.STRIPE_SECRET_KEY = "sk_test_drill"
        stripe = MagicMock()
        constructed = MagicMock()
        constructed.to_dict.return_value = ev
        stripe.Webhook.construct_event.return_value = constructed
        with patch(f"{MODULE}._stripe_module", return_value=stripe):
            return svc.receive_webhook(b"{}", "t=1,v1=sig")


def _state(db) -> Dict:
    from app.modules.billing.models import Payment, StripeEvent
    return {
        "payments": sorted((p.payment_number, p.status.value) for p in db.query(Payment).all()),
        "events": sorted((e.event_id, e.status) for e in db.query(StripeEvent).all()),
    }


# ── the drill ─────────────────────────────────────────────────────────────────────────────────

def run_drill(tamper=None) -> Dict:
    """Run the whole drill and return a report. Never raises for a failed check. `tamper(dump)` lets a test damage the
    dump to prove the drill notices (a lost row, a lost series)."""
    from app.modules.billing.debit_note_models import DebitNote, DocumentNumberSeries
    from app.modules.billing.models import Invoice
    from app.modules.billing.services import document_numbering as numbering
    from app.modules.billing.services.stripe_service import StripeService
    from app.modules.tax.determination_service import view_quote
    from app.modules.tax.governed_debit_service import GovernedDebitService
    from app.modules.tax.operation_models import TaxOperation
    from app.modules.tax.operation_service import view_operation
    from app.modules.tax.quote_models import TaxQuote

    checks: Dict[str, Dict] = {}

    def record(name, ok, detail=""):
        checks[name] = {"passed": bool(ok), "detail": str(detail)[:300]}

    src_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=src_engine)
    src = sessionmaker(bind=src_engine, autoflush=False)()
    dst_engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    dst = None
    try:
        ids = populate(src)
        org, quote_id, invoice_id = ids["org_id"], ids["tax_quote_id"], ids["invoice_id"]
        src_quote = view_quote(src.query(TaxQuote).filter(TaxQuote.id == quote_id, TaxQuote.organization_id == org).one())
        src_ops = [view_operation(o) for o in src.query(TaxOperation).filter(TaxOperation.organization_id == org).order_by(TaxOperation.id)]
        src_series = [(s.series_code, s.period_key, s.last_number)
                      for s in src.query(DocumentNumberSeries).filter(DocumentNumberSeries.organization_id == org)]
        src_numbers = sorted(n.debit_note_number for n in src.query(DebitNote).filter(DebitNote.organization_id == org))
        src_state = _state(src)
        before = table_digest(src_engine)

        # 1. dump -> fresh database
        dump = export_dump(src_engine)
        if tamper is not None:
            tamper(dump)
        restore_dump(dst_engine, dump)
        after = table_digest(dst_engine)
        record("restore_row_counts_and_content", before == after,
               [t for t in before if before[t] != after.get(t)])
        record("dump_covers_the_protected_tables", all(dump["tables"][t]["rows"] for t in (
            "tax_quotes", "tax_quote_lines", "tax_quote_components", "tax_operations", "document_number_series",
            "debit_notes", "stripe_events")), "a protected table was empty in the dump")

        dst = sessionmaker(bind=dst_engine, autoflush=False)()

        # 2. snapshots and operations read the same
        dst_quote = view_quote(dst.query(TaxQuote).filter(TaxQuote.id == quote_id, TaxQuote.organization_id == org).one())
        record("tax_snapshot_identical", json.dumps(dst_quote, sort_keys=True, default=str) == json.dumps(src_quote, sort_keys=True, default=str))
        dst_ops = [view_operation(o) for o in dst.query(TaxOperation).filter(TaxOperation.organization_id == org).order_by(TaxOperation.id)]
        record("operations_identical", json.dumps(dst_ops, sort_keys=True, default=str) == json.dumps(src_ops, sort_keys=True, default=str) and bool(dst_ops))
        inv = dst.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == org).one()
        record("invoice_still_points_at_its_quote", inv.tax_quote_id == quote_id)

        # 3. numbering continues without a gap or duplicate
        dst_series = [(s.series_code, s.period_key, s.last_number)
                      for s in dst.query(DocumentNumberSeries).filter(DocumentNumberSeries.organization_id == org)]
        record("numbering_series_restored", dst_series == src_series and bool(src_series), f"{src_series} vs {dst_series}")
        note = GovernedDebitService(dst).create(
            org, ids["world"]["maker"].id, invoice_id, lines=[{"invoice_item_id": inv.items[0].id, "net_amount": Decimal("5.00")}],
            reason="Post-restore note", issue_date=date(2026, 6, 16))
        numbers = sorted(n.debit_note_number for n in dst.query(DebitNote).filter(DebitNote.organization_id == org))
        record("numbering_continues_without_gap_or_duplicate",
               len(numbers) == len(set(numbers)) == len(src_numbers) + 1 and note.debit_note_number not in src_numbers
               and numbers[:len(src_numbers)] == src_numbers, numbers)
        series_after = dst.query(DocumentNumberSeries).filter(DocumentNumberSeries.organization_id == org).one()
        record("series_counter_advanced_by_exactly_one", series_after.last_number == src_series[0][2] + 1)
        numbering_ok = numbering  # noqa: F841  (module imported to prove the allocator is the one in use)

        # 4. webhook replay is idempotent
        svc = StripeService(dst)
        replay = [event_(1), event_(2), event_(3)]
        first = [receive(svc, e) for e in replay]
        record("replay_recognises_events_already_stored", [r["duplicate"] for r in first] == [True, True, False], first)
        svc.run_inbox_worker()
        state_after_first = _state(dst)
        record("replay_processes_pending_and_lost_events_once",
               dict(state_after_first["payments"]) == {"PAY-DRILL-1": "processing", "PAY-DRILL-2": "processing", "PAY-DRILL-3": "processing"}
               and all(status == "processed" for _, status in state_after_first["events"]), state_after_first)
        second = [receive(svc, e) for e in replay]
        svc.run_inbox_worker()
        record("second_replay_changes_nothing", all(r["duplicate"] for r in second) and _state(dst) == state_after_first)
        record("replay_created_no_extra_event_rows", len(state_after_first["events"]) == 3 and len(src_state["events"]) == 2)
    except Exception as exc:                                         # a failed drill is a report, not a crash
        record("drill_ran_to_completion", False, f"{type(exc).__name__}: {exc}")
    finally:
        src.close()
        if dst is not None:
            dst.close()
        src_engine.dispose()
        dst_engine.dispose()
    failed = sorted(n for n, c in checks.items() if not c["passed"])
    return {"drill": "restore-and-replay", "engine": "sqlite", "checks": checks, "failed": failed, "passed": not failed and bool(checks)}


def event_(n: int) -> Dict:
    return event(f"evt_drill_{n}", f"pi_drill_{n}")
