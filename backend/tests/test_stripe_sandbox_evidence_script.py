"""T5 (22 Dec 2026): the Stripe evidence runner's safety rules and redaction. No network, no key, no Stripe."""
import importlib.util
import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location("stripe_sandbox_evidence", Path(__file__).resolve().parents[1] / "scripts" / "stripe_sandbox_evidence.py")
ev = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ev)

GOOD_ENV = {"STRIPE_WEBHOOK_SECRET": "whsec_aaaa", "STRIPE_WEBHOOK_CONNECT_SECRET": "whsec_bbbb"}
ARGS = ["--linked-account", "acct_1234", "--database-url", "sqlite://"]


def test_a_live_key_anywhere_is_refused_before_anything_runs():
    with pytest.raises(SystemExit, match="LIVE key"):
        ev.refuse_live([], {"STRIPE_API_KEY": "sk_live_" + "x" * 20})
    with pytest.raises(SystemExit, match="LIVE key"):
        ev.refuse_live(["--api-key", "rk_live_" + "y" * 20], {})
    with pytest.raises(SystemExit, match="LIVE key"):
        ev.main(ARGS, {**GOOD_ENV, "STRIPE_SECRET_KEY": "sk_live_" + "z" * 20})
    ev.refuse_live([], {"STRIPE_API_KEY": "sk_test_" + "x" * 20})             # a test key is fine


def test_only_localhost_unless_remote_is_allowed():
    for ok in ("http://localhost:8000", "http://127.0.0.1:8011", "http://[::1]:8000"):
        ev.check_base_url(ok, False)
    with pytest.raises(SystemExit, match="non-local"):
        ev.check_base_url("https://billing.example.com", False)
    ev.check_base_url("https://staging.example.com", True)


def test_cli_mode_needs_a_test_key():
    for bad in ({}, {"STRIPE_API_KEY": ""}, {"STRIPE_API_KEY": "pk_test_" + "a" * 10}, {"STRIPE_API_KEY": "whatever"}):
        with pytest.raises(SystemExit, match="TEST key"):
            ev.check_cli_key(bad)
    ev.check_cli_key({"STRIPE_API_KEY": "sk_test_" + "a" * 10})
    ev.check_cli_key({"STRIPE_API_KEY": "rk_test_" + "a" * 10})


def test_main_refuses_missing_inputs_and_never_echoes_a_secret(capsys):
    with pytest.raises(SystemExit, match="database"):
        ev.main(["--linked-account", "acct_1234"], GOOD_ENV)
    with pytest.raises(SystemExit, match="STRIPE_WEBHOOK_SECRET"):
        ev.main(ARGS, {})
    with pytest.raises(SystemExit, match="Stripe CLI was not found"):
        ev.main(ARGS + ["--mode", "stripe-cli", "--stripe-bin", "no-such-binary-xyz"], {**GOOD_ENV, "STRIPE_API_KEY": "sk_test_" + "k" * 12})
    with pytest.raises(SystemExit, match="TEST key"):
        ev.main(ARGS + ["--mode", "stripe-cli"], GOOD_ENV)
    with pytest.raises(SystemExit, match="non-local"):
        ev.main(ARGS + ["--base-url", "https://prod.example.com"], GOOD_ENV)
    seen = capsys.readouterr()
    assert "whsec_aaaa" not in seen.out + seen.err and "sk_test_kkkk" not in seen.out + seen.err


def test_signature_is_what_the_real_stripe_library_accepts():
    import stripe
    body = json.dumps({"id": "evt_1"}).encode()
    header = ev.sign(body, "whsec_secret")
    stripe.WebhookSignature.verify_header(body.decode(), header, "whsec_secret", 300)           # raises when wrong
    with pytest.raises(stripe.SignatureVerificationError):
        stripe.WebhookSignature.verify_header(body.decode(), header, "whsec_other", 300)


def test_events_are_always_test_mode_and_connect_events_carry_the_account():
    e = ev.make_event("payment_intent.succeeded", {"id": "pi_1"}, "acct_9")
    assert e["livemode"] is False and e["account"] == "acct_9" and "account" not in ev.make_event("x", {})


def test_ids_are_masked_and_secret_shaped_text_is_scrubbed():
    assert ev.mask_account("acct_1234567890") == "…7890" and ev.mask_event("evt_1234567890abcdef") == "evt_1234…"
    assert ev.mask_account(None) == "-" and ev.mask_event("") == "-"
    text = ev.scrub("key sk_test_abc123DEF and whsec_ZZZ999 and rk_live_qqq")
    assert "abc123" not in text and "ZZZ999" not in text and "qqq" not in text and text.count("[redacted]") == 3


def test_the_evidence_table_never_carries_a_secret_or_the_unmasked_id():
    class A:
        mode, base_url, run_by = "synthetic", "http://127.0.0.1:8011", "script"
    runner_rows = []
    for n in range(1, 14):
        r = {"n": n, "result": "PASS", "source": "synthetic-signed", "event": ev.mask_event("evt_ev0123456789"), "account": ev.mask_account("acct_evidence_a"),
             "detail": ev.scrub("detail with sk_test_abcdef0123 inside")}
        runner_rows.append(r)
    text = ev.render(runner_rows, A, datetime(2026, 12, 22, 4, 0, tzinfo=timezone.utc))
    assert "NOT Stripe evidence" in text and "sk_test_" not in text and "evt_ev0123456789" not in text and "acct_evidence_a" not in text
    assert text.count("\n| ") >= 14                                                # header, separator and 13 rows
    A.mode = "stripe-cli"
    assert "NOT Stripe evidence" not in ev.render(runner_rows, A, datetime(2026, 12, 22, tzinfo=timezone.utc))


def test_a_secret_shaped_string_in_the_table_stops_the_write():
    class A:
        mode, base_url, run_by = "synthetic", "http://127.0.0.1:8011", "whsec_leaked123"
    with pytest.raises(AssertionError, match="secret-shaped"):
        ev.render([{"n": 1, "result": "PASS", "source": "x", "event": "-", "account": "-", "detail": "d"}], A, datetime(2026, 12, 22, tzinfo=timezone.utc))


def test_the_runbook_scenarios_are_all_thirteen():
    assert sorted(ev.TITLES) == sorted(ev.EXPECTED) == list(range(1, 14))
