# Stripe evidence run, 2026-12-22 (synthetic)

**NOT Stripe evidence.** This is a local dry run: events were built and signed by the script with throwaway test secrets against a throwaway database. It shows that the backend's controls and the script work. A person must run `--mode stripe-cli` on staging for real evidence.

Run at 2026-12-22 04:49 UTC against `127.0.0.1`. Run by: script. Summary: 11 PASS, 0 FAIL, 2 MANUAL, 0 SKIPPED, 0 ERROR.

Ids are redacted: accounts to the last 4 characters, events to the first 8. No key, signing secret or body is stored here.

| # | Scenario | Expected | Date (UTC) | Run by | Account (last 4) | Event id (first 8) | Result | Source | Detail |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Connected-account payment succeeds | stored once, processed, tenant resolved | 2026-12-22 | script | …ce_a | evt_ev54… | PASS | synthetic-signed | HTTP 200; status=processed; tenant resolved=True; payments 2->3 |
| 2 | Same event delivered twice | second delivery acknowledged as duplicate, nothing booked twice | 2026-12-22 | script | …ce_a | evt_ev54… | PASS | synthetic-signed | HTTP 200; duplicate=True; rows=1; payments 3->3 |
| 3 | Connect event signed by the platform destination | rejected, nothing stored | 2026-12-22 | script | …ce_a | evt_evc1… | PASS | synthetic-signed | HTTP 400; stored rows=0 |
| 4 | Altered body, wrong secret, old timestamp | HTTP 400, nothing stored | 2026-12-22 | script | …ce_a | evt_ev56… | PASS | synthetic-signed | altered body: HTTP 400; wrong secret: HTTP 400; old timestamp: HTTP 400; stored rows=0 |
| 5 | Account not linked to any tenant | quarantined, no tenant, no payment | 2026-12-22 | script | …6525 | evt_evcb… | PASS | synthetic-signed | HTTP 200; status=quarantined; tenant=none; payments unchanged=True |
| 6 | Replay a quarantined row (person, MFA) | row processed, replay audited | 2026-12-22 | script | - | evt_evcb… | MANUAL | manual | A person links the account, then replays the quarantined row from Super Admin > Webhook inbox with a current authenticator code (an MFA code cannot be scripted). Check the replay appears in the audit log. |
| 7 | Delayed method fails | payment failed, invoice outstanding | 2026-12-22 | script | …ce_a | evt_ev9d… | PASS | synthetic-signed | HTTP 200; status=processed; allocations 1->1 (nothing cleared) |
| 8 | Payment failed | failure recorded, nothing cleared | 2026-12-22 | script | …ce_a | evt_ev1a… | PASS | synthetic-signed | HTTP 200; status=processed; payments 3->3; nothing cleared |
| 9 | Partial refund | refund booked once for the partial amount | 2026-12-22 | script | …ce_a | evt_ev3c… | PASS | synthetic-signed | status=processed; refunds 0->1 (booked once for the partial amount, not twice) |
| 10 | Dispute opened and closed | dispute recorded and closed | 2026-12-22 | script | …ce_a | evt_ev21… | PASS | synthetic-signed | disputes 0->1 (one row, created then closed; final status=WON); refunds unchanged |
| 11 | Account disconnected | history kept, new card charges blocked | 2026-12-22 | script | …ce_a | evt_eva7… | PASS | synthetic-signed | event status=processed; connection=DISCONNECTED; payments 3->3 (history kept) |
| 12 | Cross-tenant check | no data of A visible to B, no cross attribution | 2026-12-22 | script | …ce_a | evt_ev18… | PASS | synthetic-signed | event status=processed; disputes 1->1; another tenant's charge was not attributed to this account |
| 13 | Payout reconciliation (real payout) | payout matches gross, fee and net | 2026-12-22 | script | …ce_a | - | MANUAL | manual | Needs a real payout: complete a test payment, a partial refund and a test dispute on the connected account, wait for a real test payout, then run payout reconciliation (account-link reconcile with a created_gte range). Record the real fee, the refund and dispute adjustments and the days from charge to payout. |

Nothing in this file is an approval. A completed table moves P10 to evidence-collected; approval is a human decision.
