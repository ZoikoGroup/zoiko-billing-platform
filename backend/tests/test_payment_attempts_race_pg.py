"""tests/test_payment_attempts_race_pg.py
UK Part C, C2 on a real PostgreSQL: two payment requests for one invoice at the same moment never leave two payable
attempts. create_checkout_session and create_payment_intent lock the invoice row (SELECT ... FOR UPDATE) after
ensure_customer, so the second request waits, re-reads the invoice and sees (and retires or reuses) the first attempt.
SQLite ignores row locks, so this runs only on PostgreSQL. Stripe is an in-memory fake; nothing reaches the network.
Commits to a throwaway database, so it runs only with TAX_PG_TEST_URL plus TAX_PG_RACE_COMMITS=1 (never locally)."""
import itertools
import os
import threading
import time
import uuid
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

PG_URL = os.environ.get("TAX_PG_TEST_URL", "").strip()
pytestmark = pytest.mark.skipif(
    not (PG_URL and os.environ.get("TAX_PG_RACE_COMMITS") == "1"),
    reason="needs TAX_PG_TEST_URL and TAX_PG_RACE_COMMITS=1 (commits to a throwaway PostgreSQL database)",
)

from app.core.exceptions import ZoikoException  # noqa: E402
from app.modules.billing.models import (  # noqa: E402
    BillingCustomer, IntegrationConnectionStatus, IntegrationEnvironment, Invoice, InvoiceStatus,
    StripeConnectedAccount,
)
from app.modules.billing.services.stripe_service import StripeService  # noqa: E402

MODULE = "app.modules.billing.services.stripe_service"


class FakeStripe:
    """Thread-safe stand-in for the stripe module: sessions and PaymentIntents with real status changes. create()
    sleeps a little so that, without the row lock, both requests would read the invoice before either saved an id."""

    def __init__(self):
        self.lock = threading.Lock()
        self.sessions, self.intents = {}, {}
        self.ids = itertools.count(1)
        fake = self

        class _Customer:
            @staticmethod
            def retrieve(cid, **k):
                return SimpleNamespace(id=cid)

            @staticmethod
            def create(**k):
                return SimpleNamespace(id=f"cus_{next(fake.ids)}")

        class _Session:
            @staticmethod
            def create(**k):
                time.sleep(0.3)
                with fake.lock:
                    sid = f"cs_{next(fake.ids)}"
                    amount = k["line_items"][0]["price_data"]["unit_amount"]
                    fake.sessions[sid] = SimpleNamespace(id=sid, status="open", amount_total=amount,
                                                         currency=k["line_items"][0]["price_data"]["currency"],
                                                         url=f"https://pay/{sid}", payment_intent=None)
                    return fake.sessions[sid]

            @staticmethod
            def retrieve(sid, **k):
                with fake.lock:
                    return fake.sessions[sid]

            @staticmethod
            def expire(sid, **k):
                with fake.lock:
                    fake.sessions[sid].status = "expired"
                    return fake.sessions[sid]

        class _Intent:
            @staticmethod
            def create(**k):
                time.sleep(0.3)
                with fake.lock:
                    pid = f"pi_{next(fake.ids)}"
                    fake.intents[pid] = SimpleNamespace(id=pid, status="requires_payment_method", amount=k["amount"],
                                                        currency=k["currency"], customer=k["customer"],
                                                        client_secret=f"{pid}_secret")
                    return fake.intents[pid]

            @staticmethod
            def retrieve(pid, **k):
                with fake.lock:
                    return fake.intents[pid]

            @staticmethod
            def cancel(pid, **k):
                with fake.lock:
                    fake.intents[pid].status = "canceled"
                    return fake.intents[pid]

        self.Customer, self.PaymentIntent = _Customer, _Intent
        self.checkout = SimpleNamespace(Session=_Session)

    def payable(self):
        with self.lock:
            return ([s.id for s in self.sessions.values() if s.status == "open"]
                    + [p.id for p in self.intents.values() if p.status == "requires_payment_method"])


@pytest.fixture(scope="module")
def engine():
    from app.database import Base

    eng = create_engine(PG_URL, pool_size=8)
    assert eng.dialect.name == "postgresql"
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def _seed(engine):
    from app.modules.organizations.models import Organization

    tag = uuid.uuid4().hex[:8]
    with Session(engine) as s:
        org = Organization(organization_name=f"Attempts Race {tag}", organization_code=f"PA{tag}"[:20])
        s.add(org)
        s.flush()
        s.add(StripeConnectedAccount(organization_id=org.id, environment=IntegrationEnvironment.TEST,
                                     connected_account_id=f"acct_{tag}", status=IntegrationConnectionStatus.ACTIVE,
                                     charges_enabled=True, payouts_enabled=True, details_submitted=True))
        cust = BillingCustomer(organization_id=org.id, customer_code=f"C{tag}", company_name="Race Co",
                               display_name="Race Co", currency="GBP", stripe_customer_id=f"cus_{tag}")
        s.add(cust)
        s.flush()
        inv = Invoice(organization_id=org.id, customer_id=cust.id, invoice_number=f"INV-{tag}",
                      status=InvoiceStatus.SENT, total_amount=Decimal("100"), balance_due=Decimal("100"),
                      paid_amount=Decimal("0"), currency="GBP", issue_date=date.today(), due_date=date.today())
        s.add(inv)
        s.commit()
        return org.id, inv.id


def _race(engine, fake, jobs):
    gate = threading.Barrier(len(jobs), timeout=30)
    out = [None] * len(jobs)

    def run(i):
        with Session(engine) as db:
            try:
                gate.wait()
                out[i] = ("ok", jobs[i](db))
            except ZoikoException as exc:
                out[i] = ("refused", exc.status_code, str(exc))
            except Exception as exc:                                              # noqa: BLE001
                out[i] = ("error", repr(exc))

    with patch(f"{MODULE}._stripe_module", return_value=fake):
        threads = [threading.Thread(target=run, args=(i,)) for i in range(len(jobs))]
        [t.start() for t in threads]
        [t.join(90) for t in threads]
    return out


def _stored(engine, inv_id):
    with Session(engine) as s:
        inv = s.get(Invoice, inv_id)
        return inv.stripe_checkout_session_id, inv.stripe_payment_intent_id


def _checkout(org_id, inv_id):
    return lambda db: StripeService(db).create_checkout_session(org_id, inv_id, "https://ok", "https://cancel")


def _intent(org_id, inv_id):
    return lambda db: StripeService(db).create_payment_intent(org_id, inv_id, None)


@pytest.mark.parametrize("pair", ["checkout+intent", "intent+checkout", "checkout+checkout", "intent+intent"])
def test_two_requests_at_once_leave_exactly_one_payable_attempt(engine, pair):
    org_id, inv_id = _seed(engine)
    fake = FakeStripe()
    make = {"checkout": _checkout, "intent": _intent}
    out = _race(engine, fake, [make[k](org_id, inv_id) for k in pair.split("+")])
    assert not [o for o in out if o is None or o[0] == "error"], out
    payable = fake.payable()
    assert len(payable) == 1, (payable, out)
    # The one payable attempt is the one stored on the invoice, so nothing is lost track of.
    assert payable[0] in _stored(engine, inv_id), (payable, _stored(engine, inv_id))
