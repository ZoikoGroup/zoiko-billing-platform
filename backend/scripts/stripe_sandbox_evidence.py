#!/usr/bin/env python
"""Stripe test-mode evidence runner (T5, 22 Dec 2026). Source: docs/tax-implementation/STRIPE_SANDBOX_EVIDENCE.md.

Runs the 13 scenarios of that runbook against a backend and writes a REDACTED evidence table (event ids first 8
characters, account ids last 4, no key, no signing secret, no body) to docs/tax-implementation/evidence/.

Two modes:
  synthetic   (default) Events are built and signed HERE with the two webhook secrets from the environment. No Stripe, no
              CLI, no key. This is a dry run of the backend's controls; its table is labelled "NOT Stripe evidence".
              Needs a seeded throwaway database (scripts/stripe_evidence_seed_local.py).
  stripe-cli  Real Stripe TEST mode through the Stripe CLI. Refuses anything but a test key. Scenarios the CLI can
              trigger are triggered against the connected account; scenarios that need a person (dashboard, MFA code,
              a real payout) are listed as MANUAL with the exact step. Scenarios 3, 4 and 5 stay locally signed because
              Stripe cannot be asked to send a bad signature or a stranger's account; the table says so.

Safety: refuses any live key (sk_live, rk_live, pk_live) in the environment or arguments, refuses a base URL that is not
localhost unless --allow-remote is given (staging only, never production), and never prints an environment value. Keys are
read from the environment only: STRIPE_API_KEY (cli mode), STRIPE_WEBHOOK_SECRET and STRIPE_WEBHOOK_CONNECT_SECRET (the same
values the backend runs with). Every payload it builds has livemode=false.

Outcomes are read from the backend's database (--database-url or BILLING_DATABASE_URL) with plain SQL; this script does
not import the application, so it never loads the application's .env.

Exact command for a person on staging, after setting the secrets in the shell (never in a file in the repo):
  python scripts/stripe_sandbox_evidence.py --mode stripe-cli --base-url https://<staging-host> --allow-remote \
      --database-url "$STAGING_DATABASE_URL" --linked-account acct_<the test connected account> --run-by "<your name>"
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

LIVE_PATTERN = re.compile(r"(sk|rk|pk)_live_[A-Za-z0-9]+")
SECRET_PATTERN = re.compile(r"(sk|rk|pk)_(test|live)_[A-Za-z0-9]+|whsec_[A-Za-z0-9]+")
TERMINAL = {"processed", "failed", "dead_letter", "quarantined", "ignored"}
EVIDENCE_DIR = Path(__file__).resolve().parents[2] / "docs" / "tax-implementation" / "evidence"


class Refused(SystemExit):
    pass


# ── safety ─────────────────────────────────────────────────────────────────────────────────────────────────────
def refuse_live(argv: list, environ: dict) -> None:
    for text in list(argv) + [v for v in environ.values() if isinstance(v, str)]:
        if LIVE_PATTERN.search(text):
            raise Refused("Refusing to run: a LIVE key was found in the arguments or environment. Test mode only.")


def check_base_url(url: str, allow_remote: bool) -> None:
    if (urlparse(url).hostname or "") in ("localhost", "127.0.0.1", "::1"):
        return
    if not allow_remote:
        raise Refused("Refusing a non-local --base-url. For a staging server add --allow-remote (never production).")


def check_cli_key(environ: dict) -> None:
    key = environ.get("STRIPE_API_KEY", "")
    if not (key.startswith("sk_test_") or key.startswith("rk_test_")):
        raise Refused("stripe-cli mode needs STRIPE_API_KEY set to a TEST key (sk_test_ or rk_test_).")


def mask_account(value) -> str:
    return "-" if not value else "…" + str(value)[-4:]


def mask_event(value) -> str:
    return "-" if not value else str(value)[:8] + "…"


def scrub(text: str) -> str:
    return SECRET_PATTERN.sub("[redacted]", text)


# ── signing and sending ─────────────────────────────────────────────────────────────────────────────────────────
def sign(body: bytes, secret: str, ts: int | None = None) -> str:
    ts = int(time.time()) if ts is None else ts
    mac = hmac.new(secret.encode(), f"{ts}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={ts},v1={mac}"


def make_event(kind: str, obj: dict, account: str | None = None, eid: str | None = None) -> dict:
    e = {"id": eid or "evt_ev" + secrets.token_hex(8), "object": "event", "type": kind, "livemode": False,
         "api_version": "2025-01-27.acacia", "created": int(time.time()), "data": {"object": obj}}
    if account:
        e["account"] = account
    return e


WEBHOOK_PATH = "/api/webhooks/stripe"


def post(base: str, body: bytes, header: str, path: str = WEBHOOK_PATH) -> tuple[int, dict]:
    req = urllib.request.Request(base.rstrip("/") + path, data=body, method="POST",
                                 headers={"Content-Type": "application/json", "Stripe-Signature": header})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, {}


# ── reading outcomes ────────────────────────────────────────────────────────────────────────────────────────────
class Observer:
    def __init__(self, url: str):
        from sqlalchemy import create_engine, text
        self._text, self.engine = text, create_engine(url)

    def one(self, sql: str, **p):
        with self.engine.connect() as c:
            return c.execute(self._text(sql), p).fetchone()

    def scalar(self, sql: str, **p):
        row = self.one(sql, **p)
        return None if row is None else row[0]

    def count(self, table: str, where: str = "1=1", **p) -> int:
        return int(self.scalar(f"select count(*) from {table} where {where}", **p) or 0)

    def snapshot(self) -> dict:
        return {"payments": self.count("payments"), "refunds": self.count("refunds"), "disputes": self.count("disputes"),
                "allocations": self.count("payment_allocations"), "events": self.count("stripe_events")}

    def event(self, event_id: str):
        return self.one("select status, organization_id from stripe_events where event_id = :e order by id desc", e=event_id)

    def events_named(self, event_id: str) -> int:
        return self.count("stripe_events", "event_id = :e", e=event_id)

    def wait_terminal(self, event_id: str, seconds: int = 25):
        end = time.time() + seconds
        while time.time() < end:
            row = self.event(event_id)
            if row and row[0] in TERMINAL:
                return row
            time.sleep(0.5)
        return self.event(event_id)

    def newest_event_since(self, kind: str, account: str, since: datetime, seconds: int = 40):
        """The newest inbox row of this type for this account that arrived after `since` (CLI-triggered events)."""
        end, cutoff = time.time() + seconds, since.replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S")
        while time.time() < end:
            row = self.one("select event_id, received_at from stripe_events where event_type = :t and connected_account_id = :a "
                           "order by id desc", t=kind, a=account)
            if row and str(row[1])[:19] >= cutoff:
                return row[0]
            time.sleep(1)
        return None


# ── the 13 scenarios ────────────────────────────────────────────────────────────────────────────────────────────
class Runner:
    def __init__(self, args, environ):
        self.a, self.env = args, environ
        self.obs = Observer(args.database_url)
        self.platform, self.connect = environ.get("STRIPE_WEBHOOK_SECRET", ""), environ.get("STRIPE_WEBHOOK_CONNECT_SECRET", "")
        self.rows: dict = {}
        self.cli = args.mode == "stripe-cli"
        self.started = datetime.now(timezone.utc)
        self.event1 = self.event1_body = self.event5 = None

    def record(self, n, result, detail, source, event_id=None, account=None):
        self.rows[n] = {"n": n, "result": result, "detail": scrub(detail), "source": source,
                        "event": mask_event(event_id), "account": mask_account(account)}

    def send_signed(self, event: dict, secret: str | None = None, mutate=None, ts=None):
        body = json.dumps(event).encode()
        header = sign(body, secret if secret is not None else (self.connect if event.get("account") else self.platform), ts)
        return post(self.a.base_url, mutate(body) if mutate else body, header, self.a.webhook_path)

    def cli_run(self, *cli_args) -> subprocess.CompletedProcess:
        # the key travels in the environment of the child process, never on a command line
        return subprocess.run([self.a.stripe_bin, *cli_args], env=dict(self.env), capture_output=True, text=True, timeout=120)

    def cli_trigger(self, n, kind):
        """Trigger a CLI fixture on the connected account and wait for the backend to process it. Returns (event id, status)."""
        t0 = datetime.now(timezone.utc)
        self.cli_run("trigger", kind, "--stripe-account", self.a.linked_account)
        eid = self.obs.newest_event_since(kind, self.a.linked_account, t0)
        if not eid:
            self.record(n, "FAIL", f"No {kind} reached the backend within 40 s.", "stripe-cli", None, self.a.linked_account)
            return None, None
        row = self.obs.wait_terminal(eid)
        return eid, (row[0] if row else None)

    # 1 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s1(self):
        a, before = self.a.linked_account, self.obs.snapshot()
        if self.cli:
            eid, status = self.cli_trigger(1, "payment_intent.succeeded")
            if eid is None:
                return
            row = self.obs.event(eid)
            self.event1 = eid
            ok = status == "processed" and row[1] is not None and self.obs.events_named(eid) == 1
            return self.record(1, "PASS" if ok else "FAIL", f"status={status}; tenant resolved={row[1] is not None}; rows={self.obs.events_named(eid)}", "stripe-cli", eid, a)
        meta = {"invoice_id": str(self.a.invoice_id)} if self.a.invoice_id else {}
        ev = make_event("payment_intent.succeeded", {"id": "pi_ev" + secrets.token_hex(6), "amount_received": 10000, "currency": "usd", "metadata": meta}, a)
        self.event1, self.event1_body = ev["id"], ev
        code, _ = self.send_signed(ev)
        row = self.obs.wait_terminal(ev["id"])
        after = self.obs.snapshot()
        ok = code == 200 and row and row[0] == "processed" and row[1] is not None and self.obs.events_named(ev["id"]) == 1
        extra = f"; payments {before['payments']}->{after['payments']}" if self.a.invoice_id else ""
        self.record(1, "PASS" if ok else "FAIL", f"HTTP {code}; status={row[0] if row else None}; tenant resolved={bool(row and row[1])}{extra}", "synthetic-signed", ev["id"], a)

    # 2 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s2(self):
        a, eid = self.a.linked_account, self.event1
        if not eid:
            return self.record(2, "SKIPPED", "Scenario 1 produced no event to repeat.", "-", None, a)
        before = self.obs.snapshot()
        if self.cli:
            self.cli_run("events", "resend", eid, "--account", a)
            time.sleep(5)
            after = self.obs.snapshot()
            ok = self.obs.events_named(eid) == 1 and after["payments"] == before["payments"] and after["allocations"] == before["allocations"]
            return self.record(2, "PASS" if ok else "FAIL", f"rows for the event={self.obs.events_named(eid)}; payments {before['payments']}->{after['payments']}", "stripe-cli", eid, a)
        code, resp = self.send_signed(self.event1_body)
        time.sleep(2)
        after = self.obs.snapshot()
        ok = code == 200 and resp.get("duplicate") is True and self.obs.events_named(eid) == 1 \
            and after["payments"] == before["payments"] and after["allocations"] == before["allocations"]
        self.record(2, "PASS" if ok else "FAIL", f"HTTP {code}; duplicate={resp.get('duplicate')}; rows={self.obs.events_named(eid)}; payments {before['payments']}->{after['payments']}", "synthetic-signed", eid, a)

    # 3 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s3(self):
        a, before = self.a.linked_account, self.obs.snapshot()
        ev = make_event("payment_intent.succeeded", {"id": "pi_ev_dest"}, a)
        code, _ = self.send_signed(ev, secret=self.platform)               # a Connect event signed by the PLATFORM destination
        ok = code == 400 and self.obs.events_named(ev["id"]) == 0 and self.obs.snapshot()["payments"] == before["payments"]
        self.record(3, "PASS" if ok else "FAIL", f"HTTP {code}; stored rows={self.obs.events_named(ev['id'])}", "synthetic-signed", ev["id"], a)

    # 4 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s4(self):
        a, before = self.a.linked_account, self.obs.snapshot()
        ev1 = make_event("payment_intent.succeeded", {"id": "pi_ev_bad"}, a)
        ev2 = make_event("payment_intent.succeeded", {"id": "pi_ev_bad2"}, a)
        ev3 = make_event("payment_intent.succeeded", {"id": "pi_ev_old"}, a)
        results = [("altered body", self.send_signed(ev1, mutate=lambda b: b.replace(b"pi_ev_bad", b"pi_ev_BAD"))[0]),
                   ("wrong secret", self.send_signed(ev2, secret="whsec_" + secrets.token_hex(12))[0]),
                   ("old timestamp", self.send_signed(ev3, ts=int(time.time()) - 7200)[0])]
        stored = sum(self.obs.events_named(e["id"]) for e in (ev1, ev2, ev3))
        ok = all(code == 400 for _, code in results) and stored == 0 and self.obs.snapshot()["events"] == before["events"]
        self.record(4, "PASS" if ok else "FAIL", "; ".join(f"{n}: HTTP {c}" for n, c in results) + f"; stored rows={stored}", "synthetic-signed", ev1["id"], a)

    # 5 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s5(self):
        stranger, before = "acct_stranger" + secrets.token_hex(4), self.obs.snapshot()
        ev = make_event("payment_intent.succeeded", {"id": "pi_ev_stranger", "amount_received": 100, "currency": "usd"}, stranger)
        code, _ = self.send_signed(ev)
        row = self.obs.wait_terminal(ev["id"])
        unchanged = self.obs.snapshot()["payments"] == before["payments"]
        self.event5 = ev["id"]
        ok = code == 200 and row and row[0] == "quarantined" and row[1] is None and unchanged
        self.record(5, "PASS" if ok else "FAIL", f"HTTP {code}; status={row[0] if row else None}; tenant={'none' if not row or row[1] is None else 'set'}; payments unchanged={unchanged}", "synthetic-signed", ev["id"], stranger)

    # 6 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s6(self):
        self.record(6, "MANUAL", "A person links the account, then replays the quarantined row from Super Admin > Webhook inbox with a current "
                    "authenticator code (an MFA code cannot be scripted). Check the replay appears in the audit log.", "manual", self.event5, None)

    # 7, 8 ───────────────────────────────────────────────────────────────────────────────────────────────────────
    def _synthetic_inbox_scenario(self, n, kind, obj, check):
        a, before = self.a.linked_account, self.obs.snapshot()
        ev = make_event(kind, obj, a)
        code, _ = self.send_signed(ev)
        row = self.obs.wait_terminal(ev["id"])
        after = self.obs.snapshot()
        ok, text = check(code, row, before, after)
        self.record(n, "PASS" if ok else "FAIL", text, "synthetic-signed", ev["id"], a)

    def _cli_inbox_scenario(self, n, kind, note):
        eid, status = self.cli_trigger(n, kind)
        if eid:
            self.record(n, "PASS" if status == "processed" else "FAIL", f"status={status}. {note}", "stripe-cli", eid, self.a.linked_account)

    def s7(self):
        if self.cli:
            return self._cli_inbox_scenario(7, "checkout.session.async_payment_failed", "The CLI's own test objects match no local payment, so only the inbox outcome is checked; check the invoice stays outstanding in the app.")
        pi = self.a.payment_intent_a or "pi_none"
        self._synthetic_inbox_scenario(7, "checkout.session.async_payment_failed", {"id": "cs_ev" + secrets.token_hex(5), "payment_intent": pi},
                                       lambda c, r, b, a: (c == 200 and r and r[0] == "processed" and a["allocations"] == b["allocations"],
                                                           f"HTTP {c}; status={r[0] if r else None}; allocations {b['allocations']}->{a['allocations']} (nothing cleared)"))

    def s8(self):
        if self.cli:
            return self._cli_inbox_scenario(8, "payment_intent.payment_failed", "Only the inbox outcome is checked here; check in the app that nothing was cleared.")
        pi = self.a.payment_intent_a or "pi_none"
        self._synthetic_inbox_scenario(8, "payment_intent.payment_failed", {"id": pi, "last_payment_error": {"code": "card_declined"}},
                                       lambda c, r, b, a: (c == 200 and r and r[0] == "processed" and a["allocations"] == b["allocations"] and a["payments"] == b["payments"],
                                                           f"HTTP {c}; status={r[0] if r else None}; payments {b['payments']}->{a['payments']}; nothing cleared"))

    # 9 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s9(self):
        a = self.a.linked_account
        if self.cli or not self.a.charge_a:
            return self.record(9, "MANUAL", "Create a partial refund on a test charge of the connected account: `stripe refunds create --charge <ch_...> "
                               "--amount <part> --stripe-account <acct>`; then check one refund row for the partial amount and the credit note unchanged.", "manual", None, a)
        refund = {"id": "re_ev" + secrets.token_hex(4), "object": "refund", "status": "succeeded", "amount": 2000, "currency": "usd",
                  "payment_intent": self.a.payment_intent_a, "charge": self.a.charge_a}
        charge = {"id": self.a.charge_a, "payment_intent": self.a.payment_intent_a, "amount": 5000, "currency": "usd",
                  "amount_refunded": 2000, "refunds": {"data": [refund]}}
        before = self.obs.snapshot()
        ev = make_event("charge.refunded", charge, a)
        self.send_signed(ev)
        row = self.obs.wait_terminal(ev["id"])
        second = make_event("charge.refunded", charge, a)                  # a second event naming the same refund
        self.send_signed(second)
        self.obs.wait_terminal(second["id"])
        after = self.obs.snapshot()
        ok = row and row[0] == "processed" and after["refunds"] == before["refunds"] + 1
        self.record(9, "PASS" if ok else "FAIL", f"status={row[0] if row else None}; refunds {before['refunds']}->{after['refunds']} (booked once for the partial amount, not twice)", "synthetic-signed", ev["id"], a)

    # 10 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s10(self):
        a = self.a.linked_account
        if self.cli:
            eid, status = self.cli_trigger(10, "charge.dispute.created")
            if eid:
                self.record(10, "PASS" if status == "processed" else "FAIL", f"created: status={status}. Closing it needs a person: close the dispute in the dashboard "
                            "(or `stripe trigger charge.dispute.closed`) and check the dispute row is closed.", "stripe-cli", eid, a)
            return
        if not self.a.charge_a:
            return self.record(10, "SKIPPED", "No seeded charge (--charge-a).", "-", None, a)
        before, did = self.obs.snapshot(), "dp_ev" + secrets.token_hex(4)
        base = {"id": did, "charge": self.a.charge_a, "amount": 5000, "currency": "usd", "reason": "fraudulent", "evidence_details": {}}
        e1 = make_event("charge.dispute.created", {**base, "status": "needs_response"}, a)
        self.send_signed(e1)
        self.obs.wait_terminal(e1["id"])
        e2 = make_event("charge.dispute.closed", {**base, "status": "won"}, a)
        self.send_signed(e2)
        self.obs.wait_terminal(e2["id"])
        final = self.obs.scalar("select status from disputes where gateway_dispute_id = :d", d=did)
        after = self.obs.snapshot()
        ok = after["disputes"] == before["disputes"] + 1 and after["refunds"] == before["refunds"] and str(final).lower().endswith("won")
        self.record(10, "PASS" if ok else "FAIL", f"disputes {before['disputes']}->{after['disputes']} (one row, created then closed; final status={final}); refunds unchanged", "synthetic-signed", e2["id"], a)

    # 11 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s11(self):
        a = self.a.linked_account
        if self.cli:
            return self.record(11, "MANUAL", "In the Stripe test dashboard deauthorize the test connected account from the platform, then check: the connection shows "
                               "disconnected, history and credit notes stay readable, a new card charge is refused.", "manual", None, a)
        before = self.obs.snapshot()
        ev = make_event("account.application.deauthorized", {"id": "ca_ev"}, a)
        self.send_signed(ev)
        row = self.obs.wait_terminal(ev["id"])
        state = self.obs.scalar("select status from stripe_connected_accounts where connected_account_id = :a", a=a)
        after = self.obs.snapshot()
        ok = row and row[0] == "processed" and str(state).lower().endswith("disconnected") and after["payments"] == before["payments"]
        self.record(11, "PASS" if ok else "FAIL", f"event status={row[0] if row else None}; connection={state}; payments {before['payments']}->{after['payments']} (history kept)", "synthetic-signed", ev["id"], a)

    # 12 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s12(self):
        a = self.a.linked_account
        if not self.a.charge_b:
            return self.record(12, "MANUAL", "Needs a second tenant: with tenant A's connected account, check in the app that tenant B sees none of A's data, and send "
                               "an A-account dispute naming B's charge (give --charge-b, a charge of another tenant's local payment, to automate it).", "manual", None, a)
        before, did = self.obs.snapshot(), "dp_evx" + secrets.token_hex(4)
        ev = make_event("charge.dispute.created", {"id": did, "charge": self.a.charge_b, "amount": 8000, "currency": "usd", "status": "lost", "evidence_details": {}}, a)
        self.send_signed(ev)
        row = self.obs.wait_terminal(ev["id"])
        after = self.obs.snapshot()
        ok = bool(row) and row[0] == "processed" and after["disputes"] == before["disputes"] and after["refunds"] == before["refunds"]   # it must have been received, not just absent
        self.record(12, "PASS" if ok else "FAIL", f"event status={row[0] if row else None}; disputes {before['disputes']}->{after['disputes']}; another tenant's charge was not attributed to this account",
                    "synthetic-signed", ev["id"], a)

    # 13 ────────────────────────────────────────────────────────────────────────────────────────────────────────
    def s13(self):
        self.record(13, "MANUAL", "Needs a real payout: complete a test payment, a partial refund and a test dispute on the connected account, wait for a real test payout, "
                    "then run payout reconciliation (account-link reconcile with a created_gte range). Record the real fee, the refund and dispute adjustments and the "
                    "days from charge to payout.", "manual", None, self.a.linked_account)

    def run(self) -> list:
        # 11 (deauthorize) runs after 12 so the account is still linked for the others
        for step in (self.s1, self.s2, self.s3, self.s4, self.s5, self.s6, self.s7, self.s8, self.s9, self.s10, self.s12, self.s11, self.s13):
            try:
                step()
            except Exception as exc:                                        # one scenario's error never hides the others
                self.record(int(step.__name__[1:]), "ERROR", f"{type(exc).__name__}: {exc}", "-", None, None)
        return [self.rows[n] for n in sorted(self.rows)]


TITLES = {1: "Connected-account payment succeeds", 2: "Same event delivered twice", 3: "Connect event signed by the platform destination",
          4: "Altered body, wrong secret, old timestamp", 5: "Account not linked to any tenant", 6: "Replay a quarantined row (person, MFA)",
          7: "Delayed method fails", 8: "Payment failed", 9: "Partial refund", 10: "Dispute opened and closed", 11: "Account disconnected",
          12: "Cross-tenant check", 13: "Payout reconciliation (real payout)"}
EXPECTED = {1: "stored once, processed, tenant resolved", 2: "second delivery acknowledged as duplicate, nothing booked twice", 3: "rejected, nothing stored",
            4: "HTTP 400, nothing stored", 5: "quarantined, no tenant, no payment", 6: "row processed, replay audited", 7: "payment failed, invoice outstanding",
            8: "failure recorded, nothing cleared", 9: "refund booked once for the partial amount", 10: "dispute recorded and closed", 11: "history kept, new card charges blocked",
            12: "no data of A visible to B, no cross attribution", 13: "payout matches gross, fee and net"}


def render(rows: list, args, started: datetime) -> str:
    synthetic = args.mode == "synthetic"
    banner = ("**NOT Stripe evidence.** This is a local dry run: events were built and signed by the script with throwaway test secrets against a "
              "throwaway database. It shows that the backend's controls and the script work. A person must run `--mode stripe-cli` on staging for real evidence.") if synthetic else (
        "Stripe TEST mode through the Stripe CLI. Rows marked `synthetic-signed` were signed locally (Stripe cannot be asked to send a bad signature); "
        "rows marked `manual` need a person.")
    counts = {k: sum(1 for r in rows if r["result"] == k) for k in ("PASS", "FAIL", "MANUAL", "SKIPPED", "ERROR")}
    lines = [f"# Stripe evidence run, {started:%Y-%m-%d} ({args.mode})", "", banner, "",
             f"Run at {started:%Y-%m-%d %H:%M} UTC against `{urlparse(args.base_url).hostname}`. Run by: {args.run_by}. "
             f"Summary: {counts['PASS']} PASS, {counts['FAIL']} FAIL, {counts['MANUAL']} MANUAL, {counts['SKIPPED']} SKIPPED, {counts['ERROR']} ERROR.", "",
             "Ids are redacted: accounts to the last 4 characters, events to the first 8. No key, signing secret or body is stored here.", "",
             "| # | Scenario | Expected | Date (UTC) | Run by | Account (last 4) | Event id (first 8) | Result | Source | Detail |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        lines.append(f"| {r['n']} | {TITLES[r['n']]} | {EXPECTED[r['n']]} | {started:%Y-%m-%d} | {args.run_by} | {r['account']} | {r['event']} | {r['result']} | {r['source']} | "
                     f"{r['detail'].replace('|', '/')} |")
    lines += ["", "Nothing in this file is an approval. A completed table moves P10 to evidence-collected; approval is a human decision.", ""]
    text = "\n".join(lines)
    assert not SECRET_PATTERN.search(text), "a secret-shaped string reached the evidence file"
    return text


def build_parser(environ: dict) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Stripe test-mode evidence runner (see the module docstring)")
    p.add_argument("--mode", choices=["synthetic", "stripe-cli"], default="synthetic")
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--webhook-path", default=WEBHOOK_PATH, help="the backend route Stripe delivers to")
    p.add_argument("--allow-remote", action="store_true", help="allow a non-local base URL (staging only, never production)")
    p.add_argument("--database-url", default=environ.get("BILLING_DATABASE_URL", ""))
    p.add_argument("--linked-account", required=True, help="the test connected account linked to a tenant (acct_...)")
    p.add_argument("--invoice-id", type=int, default=0, help="an open invoice of the linked tenant (scenario 1 books a payment against it)")
    p.add_argument("--payment-intent-a", default="", help="a payment intent of the linked tenant's local payment (scenarios 7, 8, 9)")
    p.add_argument("--charge-a", default="", help="a charge of the linked tenant's local payment (scenarios 9, 10)")
    p.add_argument("--charge-b", default="", help="a charge of ANOTHER tenant's local payment (scenario 12)")
    p.add_argument("--run-by", default="script", help="who ran it; the script never invents a name")
    p.add_argument("--stripe-bin", default="stripe")
    p.add_argument("--out", default="", help="evidence file (default: docs/tax-implementation/evidence/STRIPE_EVIDENCE_<mode>_<date>.md)")
    return p


def main(argv=None, environ=None) -> int:
    environ = dict(os.environ if environ is None else environ)
    argv = list(sys.argv[1:] if argv is None else argv)
    args = build_parser(environ).parse_args(argv)

    refuse_live(argv, environ)
    check_base_url(args.base_url, args.allow_remote)
    if not args.database_url:
        raise Refused("Give --database-url (or BILLING_DATABASE_URL): outcomes are read from the backend's database.")
    if args.mode == "stripe-cli":
        check_cli_key(environ)
        if not shutil.which(args.stripe_bin):
            raise Refused("The Stripe CLI was not found (--stripe-bin). Install it from the Stripe documentation.")
    for name in ("STRIPE_WEBHOOK_SECRET", "STRIPE_WEBHOOK_CONNECT_SECRET"):
        if not environ.get(name):
            raise Refused(f"{name} is not set in the environment (the same value the backend runs with).")

    runner = Runner(args, environ)
    rows = runner.run()
    out = Path(args.out) if args.out else EVIDENCE_DIR / f"STRIPE_EVIDENCE_{args.mode.replace('-', '_')}_{runner.started:%Y-%m-%d}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(rows, args, runner.started), encoding="utf-8")
    print(f"wrote {out}")
    for r in rows:
        print(f"{r['n']:>2} {r['result']:<7} {TITLES[r['n']]}")
    return 1 if any(r["result"] in ("FAIL", "ERROR") for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
