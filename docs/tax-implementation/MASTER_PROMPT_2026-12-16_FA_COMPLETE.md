# Master prompt: 16 December 2026 (afternoon) — Finance Approver: rules, UI, UX and working end to end

Saved from the pasted prompt (the follow-up list in Part 0 was also sent on its own). Rules: all Rules from MASTER_PROMPT_2026-12-08.md and the UX prompt; tax/p0-gaps only, never main, no PR, localhost + SYNTHETIC data only, never read backend/.env, no secrets, targeted tests only, PROGRESS.md after each part. Flags stay default OFF in code; switch ON only in the local test environment (env/fixture), never in a migration or seed. Fixes must not change tax results.

## Part 0: Sync and follow-ups
1. Closed period: governed invoices refused with "This month is closed. Re-quote with a date in an open period."; redirected legacy invoices / notes show the original date on the document and in the audit trail.
2. Chatbot / AI-assistant action routes: same permission checks as the equivalent screen/API (role, tenant, maker != checker); the assistant never approves, issues, finalizes, posts or releases money for anyone. List every action route and its check.
3. Approvals inbox: "Other tax approvals -> Tax governance (n)" link.
4. Edit-user role picker shows only roles the current user may assign.
5. Register note: export mapping/schedule approvals to be gated when those entities exist.
Tests for each. Push.

## Part 1: Rule matrix (docs/ux/FINANCE_APPROVER_RULES.md + test_fa_rules_matrix.py)
Every row in three set-ups: (a) no FA, (b) one FA, (c) two FAs, in each relevant flag mode. Rows: registrations and legal bases; activations; credit notes; refunds; write-offs; debit notes; tax adjustments; export binding and redrive; period close, reopen, discrepancy override; approval limits; role changes (invite FA, demote/remove, last-admin guard); self-approval for every type; creator edits after submission; approver leaves while items pending; concurrent approve + reject; another tenant's items (404). Fix every failing rule. Commit `test(fa): full Finance Approver rules matrix`.

## Part 2: End-to-end journeys J1-J8 (local, flags ON), screenshots at desktop and 390px, docs/ux/FA_JOURNEYS.md.
J1 invite FA; J2 registration reject/resubmit/approve/activate; J3 credit note + debit note; J4 refund rejected; J5 period close with discrepancy override, closed-month behaviour, reopen; J6 approval limit; J7 FA forbidden URLs and chatbot; J8 last Org Admin demotion refused.

## Part 3: UI/UX review of every FA surface -> docs/ux/FA_UX_REPORT.md (P0/P1/P2), fix P0/P1 needing no rule change. Push after Part 3.

## Part 4: Guides and help with screenshots (synthetic only), FAQ, Super Admin one-page note on moving flags off -> audit -> enforce.

## Part 5: Register rows, PROGRESS.md, npm run build, push tax/p0-gaps, no PR. Final report: rules matrix (passing / fixed / failing), journeys result, UX issues by severity, chatbot route review, decisions needed, recommended order to switch the FA flags on. Remind to check CI.
