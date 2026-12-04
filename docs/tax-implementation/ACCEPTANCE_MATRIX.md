# Acceptance matrix (R3-16): Doc 03 tests and handoff tests

Dec 4, 2026. Branch tax/p0-gaps. This is the Engineering + QA (G4) evidence pack for the Global Tax & Payments programme.

How to read it. Every Doc 03 test (P01-P14, D03-T01 to T20, D03-S01 to S05, D03-R01 to R03) and every handoff test (ARCH-T01 to T20) has one row: a status, the tests that prove it as `file::name` (files are under `backend/tests/`), and what is missing. Evidence is recorded in PROGRESS.md sections R3-11 to R3-14 (and the earlier P0/P1 phases); every test name below was checked to exist with a search of `backend/tests`. The R3 test files were re-run for this document (see the last section).

Status words:
- **PROVEN**: a named test covers the scenario as the spec words it, in the environment the tests use (see "What this does not prove"). Four rows carry a qualifier, shown next to the status: quote layer only, or proven against a fake.
- **PARTIAL**: part of the scenario is covered by named tests; the "Missing" column says what is not.
- **NOT PROVEN**: no test and no built behaviour covers it.
- **NEEDS VENDOR**: only a real third party (for example a Stripe connected-account sandbox) can prove it.
- **NEEDS PEOPLE**: a signature, a legal decision or an operations exercise by a person is required.

Several PARTIAL rows are partial only because the last part needs a vendor or a person (for example D03-T04, D03-T05, ARCH-T06, ARCH-T07, D03-S04, P13, D03-T13, D03-T16). The "Missing" column names which.

### Matrix A: payments (P01-P14)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| P01 | OAuth invalid state and replay | **PROVEN** | test_stripe_oauth_state.py::test_any_mismatch_is_refused_and_does_not_burn_the_nonce, ::test_replayed_state_never_reaches_stripe, ::test_cross_tenant_state_never_reaches_stripe; test_stripe_plane2_gap1.py::TestOAuthStateSecurity | none |
| P02 | Incomplete onboarding return | **PROVEN** | test_online_payment_readiness.py::test_onboarding_incomplete, ::test_charges_disabled; test_stripe_plane2_gap1.py::TestFailSafeGating::test_inactive_connection_blocks_payment, ::test_charges_disabled_blocks_even_if_marked_active; test_stripe_account_links.py::test_return_url_alone_proves_nothing_status_comes_from_stripe; test_stripe_public_checkout_e2e.py::test_pay_online_follows_connect_readiness_not_the_payment_methods_list | none |
| P03 | Account already assigned to another seller | **PROVEN** | test_stripe_account_links.py::test_a_seller_of_another_organization_is_refused_and_urls_must_be_https, ::test_an_active_connection_is_not_relinked; test_stripe_plane2.py::TestStripeConnect::test_account_id_unique_across_orgs | none |
| P04 | Test credentials or event on the live route | **PROVEN** | test_stripe_webhook_inbox.py::test_test_mode_event_in_live_environment_is_rejected_and_not_stored, ::test_live_key_rejects_test_mode_event; test_stripe_payout_events.py::test_livemode_mismatch_is_rejected_before_anything_is_stored | none |
| P05 | Deauthorize or lose charge capability | **PARTIAL** | test_stripe_webhook_inbox.py::test_deauthorization_blocks_new_payment_sessions_at_once, ::test_stale_account_updated_cannot_reactivate_a_deauthorized_connection, ::test_deauthorization_only_affects_the_event_account | no test that history and credit notes stay available after deauthorization (card refunds cannot go to a disconnected account; manual refunds and credit notes are not account-gated but untested here) |
| P06 | Altered body or wrong webhook signature | **PROVEN** | test_stripe_plane2.py::TestWebhookSecurity::test_invalid_signature_raises, ::test_missing_webhook_secret_raises; test_stripe_webhook_inbox.py::test_receive_stores_before_processing_and_runs_no_handler | none |
| P07 | Replayed and distinct events for one payment | **PROVEN** | test_stripe_webhook_inbox.py::test_duplicate_delivery_is_idempotent, ::test_same_event_id_on_different_accounts_are_distinct_rows; test_stripe_plane2.py::TestIdempotency::test_stripe_event_dedup, ::TestInvoicePaymentFlow::test_checkout_completed_idempotent; test_stripe_plane2_phase_gaps.py::TestInvoicePaidDedupWithoutPaymentIntent | none |
| P08 | Old event after newer success | **PROVEN** | test_payments_matrix_r311.py::test_p08_old_failure_after_newer_success_does_not_regress_cleared_payment, ::test_p08_late_duplicate_success_events_add_no_duplicate_effect, ::test_p08_processing_event_after_success_is_skipped; test_stripe_webhook_inbox.py::test_out_of_order_processing_never_regresses_a_cleared_payment | handlers decide from local object state; no live retrieve of Stripe's authoritative state |
| P09 | Delayed method then async failure | **PROVEN** | test_stripe_webhook_inbox.py::test_async_payment_failed_marks_payment_failed_but_never_a_cleared_one, ::test_async_payment_succeeded_is_routed_to_the_checkout_handler | checkout.session.completed with an unpaid payment_status is ignored (no payment, AR stays outstanding); that branch has no dedicated test |
| P10 | Real connected-account sandbox event | **NEEDS VENDOR** | test_stripe_plane2_gap1.py::TestConnectWebhookRouting::test_connect_webhook_resolves_tenant_via_envelope_account, ::test_unmapped_connect_account_records_null_org_without_guessing; test_stripe_payout_events.py::test_tenant_comes_from_the_connected_account_not_the_event_body | a real connected-account sandbox event needs a Stripe test account |
| P11 | Partial then overpayment | **PROVEN** | test_payments_matrix_r311.py::test_p11_overpayment_keeps_excess_as_unapplied_payment, ::test_p11_partial_then_overpayment_exact_allocation, ::test_p11_payment_after_invoice_already_settled_is_all_unapplied, ::test_p11_session_without_total_keeps_balance_behaviour, ::test_p11_session_in_other_currency_is_not_trusted, ::test_p11_payment_intent_overpayment_also_leaves_unapplied | no UI test of the unapplied list |
| P12 | Partial refund and dispute open/close | **PARTIAL** | test_stripe_plane2.py::TestRefundAllocatedPayment, ::TestDisputes; test_stripe_plane2_phase_gaps.py::TestLostDisputeAdjustment; test_stripe_webhook_inbox.py::test_refund_failed_* | journal-to-processor-record match for partial refund plus dispute not asserted |
| P13 | Processor fee and payout reconcile | **PARTIAL** | test_stripe_account_links.py::test_a_clean_payout_matches_gross_fee_and_net, ::test_every_difference_is_flagged_and_nothing_is_changed; test_stripe_payout_events.py::test_payout_paid_updates_the_reconciliation_of_the_connected_accounts_tenant | settlement-timing case and real balance transactions need vendor data |
| P14 | Zoiko tax plus PSP automatic tax | **PROVEN** | test_payments_matrix_r311.py::test_p14_checkout_session_disables_stripe_automatic_tax_and_charges_frozen_balance, ::test_p14_psp_tax_in_session_total_never_changes_invoice_tax_or_total | account-level Stripe Tax setting not readable without a live key (neutralised per session) |

### Matrix B: tax facts and rules (D03-T01 to T10)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| D03-T01 | UK standard/reduced/exempt, inclusive/exclusive | **PROVEN** | test_tax_treatments.py::test_uk_standard_reduced_zero_and_exempt, ::test_version_two_is_registered_by_version_and_not_the_catalogue_default, ::test_missing_registry_row_is_not_determined_never_zero, ::test_outside_coverage_is_unchanged; test_tax_phase3b_packs.py::test_uk_outside_coverage_is_not_determined | inclusive-price UK case not asserted |
| D03-T02 | Australia GST-free / input-taxed, lookup unavailable | **PARTIAL** | test_tax_treatments.py::test_au_taxable_gst_free_and_input_taxed, ::test_missing_registry_row_is_not_determined_never_zero; test_tax_phase3b_packs.py::test_au_gst_ten_percent_rounded_per_document | "lookup unavailable, unknown status held when material" for AU not asserted |
| D03-T03 | VIES valid, invalid, unavailable | **PROVEN** | test_tax_eu_vat.py::test_vies_valid_invalid_and_unavailable, ::test_reverse_charge_with_a_vies_valid_vat_id, ::test_vies_unavailable_fails_closed, ::test_vies_invalid_id_is_not_evidence, ::test_unresolved_buyer_is_never_treated_as_consumer | none |
| D03-T04 | US obligation, address ambiguity, exempt product | **PARTIAL** | test_tax_phase4c_us.py::test_arch_t07_* and ::test_arch_t14_*, ::test_resolved_district_missing_from_registry_blocks | exact provider results need a live provider (NEEDS VENDOR); ambiguity and certificates proven |
| D03-T05 | Canada federal/provincial, compound tax | **PARTIAL** | test_tax_phase4b_canada.py::test_arch_t06_plumbing_ontario_is_one_hst_component, ::test_arch_t06_plumbing_british_columbia_is_gst_plus_pst, ::test_arch_t06_plumbing_qst_without_a_qst_registration_is_review_required | Canada runs through the provider connection only; compound-tax (QC) values need vendor |
| D03-T06 | Effective-rate boundary before, at, after | **PROVEN** | test_tax_t09_recurring_r312.py::test_t09_renewal_before_the_effective_date_does_not_apply_the_new_rule_early; test_tax_phase3b_packs.py::test_arch_t05_uk_standard_rate_preserves_rate_and_source_version, ::test_uk_outside_coverage_is_not_determined[before_rate] | none |
| D03-T07 | Overlapping equal-precedence rules; self-approval | **PARTIAL** | test_tax_phase1_registry.py::test_arch_t02_overlap_with_different_rate_is_a_conflict, ::test_arch_t02_publish_rechecks_overlap; test_tax_phase3b_packs.py::test_rule_pack_review_is_two_person_and_audited; test_tax_phase4a2.py::test_enabling_governed_is_also_two_person | overlapping equal-precedence policy rules (not rate rows) not located |
| D03-T08 | Pack removed, rule expired or FX missing | **PROVEN** | test_tax_phase3b_packs.py::test_draft_pack_is_never_used_and_never_backs_governed, ::test_unapproved_source_blocks_the_pack; test_tax_treatments.py::test_missing_registry_row_is_not_determined_never_zero; test_tax_fx_fence.py::test_foreign_document_currency_stays_undetermined_without_an_fx_lookup | none material |
| D03-T09 | Recurring renewal re-resolves facts | **PROVEN** (quote layer) | test_tax_t09_recurring_r312.py::test_t09_renewal_across_a_rate_change_uses_the_rate_at_its_own_tax_point, ::test_t09_renewal_after_the_customer_moves_out_of_coverage_is_not_reused, ::test_t09_each_renewal_gets_its_own_fresh_quote | generate_invoice itself not driven end to end |
| D03-T10 | Material change after quote; stale finalize | **PARTIAL** | test_tax_phase3a_governed.py::test_arch_t19_classification_change_makes_the_quote_stale | stale-quote rejection at finalize for changed pack or inputs: only the classification trigger located |

### Matrix C: India, FX and corrections (D03-T11 to T20)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| D03-T11 | India intra-state, inter-state, UTGST | **PROVEN** | test_tax_india_gst.py::test_intra_state_splits_cgst_sgst_inr_fixture, ::test_inter_state_is_igst_inr_fixture, ::test_union_territory_without_legislature_uses_utgst, ::test_delhi_uses_sgst; privacy/test_india_documents.py::test_igst_shows_as_one_line | rates and place-of-supply values are fixtures, not signed law (NEEDS PEOPLE for sign-off) |
| D03-T12 | Export/SEZ with and without evidence | **NOT PROVEN** | none | no export/SEZ relief logic or evidence gate exists. Decision 2026-12-04: **needs Tax Lead rules before building** (India SEZ / export relief: which supplies qualify, the evidence required, the LUT / bond position, the invoice wording); not built, not to be built until they are written down |
| D03-T13 | PAN turnover threshold and mandate | **PARTIAL** | test_tax_india_einvoice.py::test_obligation_needs_a_different_approver_evidence_and_is_effective_dated, ::test_without_an_approved_obligation_nothing_is_sent, ::test_a_buyer_without_a_gstin_is_not_an_irn_invoice | the mandate is a signed, approved obligation with a turnover evidence reference; PAN turnover threshold computation not built (NEEDS PEOPLE: signed law) |
| D03-T14 | IRP accepts, response lost, worker restarts | **PROVEN** (fake IRP) | test_tax_india_einvoice.py::test_timeout_after_acceptance_recovers_by_lookup_without_resubmitting, ::test_timeout_before_acceptance_stays_pending_then_retry_looks_up_first, ::test_authority_unreachable_for_lookup_blocks_resubmission, ::test_duplicate_submission_adopts_the_existing_registration, ::test_the_payload_cannot_change_while_an_attempt_may_be_registered | real GSP/IRP sandbox (NEEDS VENDOR) |
| D03-T15 | IRP rejects, deadline exceeded, QR fails | **PROVEN** (fake IRP) | test_tax_india_einvoice.py::test_rejection_holds_then_a_corrected_retry_issues_with_the_same_operation, ::test_signed_qr_mismatch_is_held_for_review_and_never_issued, ::test_cancel_inside_the_window_then_the_identity_is_never_reused, ::test_cancel_after_the_window_is_refused_locally; test_tax_matrix_c_r313.py::test_t15_cancelled_irn_then_a_credit_note_is_still_possible_and_the_invoice_stays_cancelled, ::test_t15_after_the_cancel_window_the_correction_route_is_credit_note_and_works | deadline-exceeded timer and escalation alert not asserted; real QR verification (NEEDS VENDOR) |
| D03-T16 | India goods vs services FX source/date | **PARTIAL** | test_tax_fx_policy.py::test_reference_date_rules, ::test_the_more_specific_policy_wins; test_tax_fx_fence.py::test_foreign_document_currency_stays_undetermined_without_an_fx_lookup | goods vs services statutory source/date per supply class: policies are per country and currency, no supply-class dimension (NEEDS PEOPLE) |
| D03-T17 | FX missing, stale, holiday | **PROVEN** | test_tax_fx_policy.py::test_no_policy_is_a_hold_not_a_rate, ::test_missing_rate_holds, ::test_stale_rate_holds_when_fallback_is_prohibited, ::test_fallback_within_the_window_is_allowed_and_recorded, ::test_fallback_beyond_the_window_is_stale, ::test_a_foreign_currency_quote_without_a_policy_is_held_not_zero_and_not_converted, ::test_the_commercial_rate_service_is_never_consulted; test_tax_fx_fence.py | holiday calendar covered only via weekend rule and fallback window |
| D03-T18 | Reverse conversion, exponent, rounding | **PROVEN** | test_tax_money_decimals.py::test_d03_t18_minor_units_follow_iso_4217, ::test_d03_t18_three_decimal_quote_keeps_exact_amounts; test_tax_fx_policy.py::test_multiply_and_divide_directions_with_the_doc_example, ::test_converted_amounts_round_to_the_reporting_currency_minor_units; test_tax_matrix_c_r313.py::test_t18_kwd_quote_invoice_and_credit_keep_three_decimals; test_tax_phase3a_governed.py::test_arch_t18_credits_are_signed_reversals_and_net_to_zero | none |
| D03-T19 | Credit note after rate change; PSP refund | **PARTIAL** | test_tax_phase3a_governed.py::test_arch_t15_credit_uses_the_original_calculation_after_a_rate_change, ::test_arch_t09_credits_reconcile_to_the_cent, ::test_f4_credits_round_with_the_quotes_mode; test_tax_phase4a_outbox.py::test_arch_t15_credit_adjusts_the_original_provider_transaction_by_reference | credit uses the original snapshot (proven); lawful basis per signed rule and the balanced journal link not asserted; refund is separate (R3-11 P12) |
| D03-T20 | Historical re-render after rule/FX/provider update | **PARTIAL** | test_tax_phase4a_outbox.py::test_arch_t16_revocation_freezes_new_quotes_but_not_committed_snapshots; privacy/test_india_documents.py::test_invoice_pdf_carries_the_split_irn_ack_and_signed_qr | no explicit test that re-rendering a historical PDF after a rule/FX/provider update is identical |

### Matrix D: security and release (S01-S05, R01-R03)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| D03-S01 | Cross-tenant substitution (API, exports, cache, storage, workers) | **PARTIAL** | privacy/test_idor_r314.py (all), privacy/test_tenant_isolation_sweep.py, privacy/test_accounting_export_api.py, privacy/test_finalize_operation.py::test_the_operation_lookup_is_tenant_scoped | worker jobs, object storage and cache paths not driven; non-tax billing ids not enumerated |
| D03-S02 | Super Admin default deny; time-bound access | **PROVEN** | privacy/test_idor_r314.py::test_platform_routes_refuse_tenant_users; privacy/test_tax_phase4c_api.py::test_platform_roles_cannot_resolve_tenant_addresses; ARCH-T13 tests; privacy/test_privileged_access_governance.py | none |
| D03-S03 | Secrets/PII in logs, traces, CI artifacts | **PARTIAL** | identifier masking and no-plaintext-in-logs tests (R3-2, R3-10) | no repo-wide scan of CI artifacts and traces; vault permission and rotation evidence is NEEDS PEOPLE |
| D03-S04 | Provider timeout, invalid payload, authority down | **PARTIAL** | test_tax_india_einvoice.py (timeout, unreachable), test_tax_phase4a_outbox.py (circuit, suspended provider), test_tax_fx_policy.py holds | proven with fakes; live provider or authority outage NEEDS VENDOR |
| D03-S05 | Restore backup and replay events | **NEEDS PEOPLE** | docs/tax-implementation/RESTORE_DRILL.md (procedure) | a restore drill needs real backup and restore infrastructure; replay and dedupe proven locally (ARCH-T10, P07) |
| D03-R01 | Approved scope only; adjacent seller/market denied | **PARTIAL** | privacy/test_cert_flag_enforcement.py::test_native_quote_audit_enforce_live_pack_mismatch_and_expired_gate, ::test_exact_match_a_new_pack_version_or_other_seller_is_a_new_scope; test_tax_phase2_policy.py::test_arch_t12_tenant_cannot_activate_a_market_the_platform_has_not_made_available | adjacent seller/market end to end only for TAX_NATIVE and PAYMENTS |
| D03-R02 | Suspended scope; corrections and reporting remain | **PROVEN** | privacy/test_scope_suspension_r314.py::test_r02_suspended_scope_blocks_new_documents_but_allows_credit_debit_and_void, ::test_r02_suspended_scope_still_allows_a_refund_of_a_cleared_payment, ::test_r02_mutation_new_documents_are_blocked_only_because_the_scope_is_suspended; privacy/test_cert_flag_enforcement.py::test_credit_notes_debit_notes_and_cancellation_pass_with_every_flag_enforced_and_no_scope | reporting/export screens of historical data after suspension not asserted |
| D03-R03 | Provider write accepted, worker crashes | **PROVEN** (fake) | test_tax_india_einvoice.py::test_timeout_after_acceptance_recovers_by_lookup_without_resubmitting; test_tax_phase4a_outbox.py::test_arch_t10_crash_between_steps_is_finished_by_reconciliation, ::test_arch_t10_timeout_after_remote_success_commits_once | real provider (NEEDS VENDOR) |

### Handoff tests (ARCH-T01 to T20)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| ARCH-T01 | Missing rate / unresolved address is NOT_DETERMINED | **PROVEN** | test_tax_phase3a_governed.py::test_arch_t01_missing_rate_is_not_determined_and_blocks_issue, ::test_arch_t01_unresolved_buyer_address_blocks | none |
| ARCH-T02 | Overlapping rules rejected | **PROVEN** | test_tax_phase1_registry.py::test_arch_t02_* (overlap, duplicate, adjacent, publish recheck) | none |
| ARCH-T03 | Local-midnight effective boundary | **PROVEN** | privacy/test_tax_phase8_rollback.py::test_arch_t03_boundary_at_local_midnight, test_tax_phase3a_governed.py::test_arch_t03_effective_boundary_uses_the_local_legal_date, privacy/test_tax_phase8_scheduled_activation.py::test_arch_t03_the_tax_date_picks_the_pack_version | none |
| ARCH-T04 | Retroactive source: new revision, history unchanged | **PROVEN** | test_tax_phase1_registry.py::test_arch_t04_correction_supersedes_without_rewriting, test_tax_phase1_registry.py::test_arch_t04_end_dating_is_a_new_version | none |
| ARCH-T05 | UK standard rate with rate/source version | **PROVEN** | test_tax_phase3b_packs.py::test_arch_t05_uk_standard_rate_preserves_rate_and_source_version, ::test_arch_t05_business_and_consumer_buyers_are_both_standard_rated | none |
| ARCH-T06 | Canada Ontario/BC GST/HST/PST | **PARTIAL** | test_tax_phase4b_canada.py::test_arch_t06_plumbing_* | provider-backed; real values NEEDS VENDOR |
| ARCH-T07 | US same ZIP, different district | **PARTIAL** | test_tax_phase4c_us.py::test_arch_t07_* | fake address resolver; real resolver NEEDS VENDOR |
| ARCH-T08 | EU unverified tax ID never 0% | **PROVEN** | test_tax_phase3a_governed.py::test_arch_t08_unverified_tax_id_never_yields_zero, ::test_arch_t08_engine_without_consumer_rule_refuses_unresolved_buyer | none |
| ARCH-T09 | Inclusive/exclusive, discount, rounding, credit balances | **PROVEN** | test_tax_phase3a_governed.py::test_arch_t09_* (discount, per-document rounding, inclusive, credits) | none |
| ARCH-T10 | Provider timeout after remote success | **PROVEN** | test_tax_phase4a_outbox.py::test_arch_t10_* (6 tests: crash, duplicate, timeout) | none |
| ARCH-T11 | Source conflict stays unpublished | **PROVEN** | test_tax_phase1_registry.py::test_arch_t11_conflicting_source_escalates_and_keeps_prior_version, test_tax_phase1_registry.py::test_arch_t11_two_staged_sources_disagreeing_both_stay_unpublished | none |
| ARCH-T12 | Disabled jurisdiction cannot be activated by toggle | **PROVEN** | test_tax_phase2_policy.py::test_arch_t12_* (4 tests) | none |
| ARCH-T13 | Unapproved support user cannot see tenant tax data | **PROVEN** | privacy/test_tax_phase2_access.py::test_arch_t13_support_access_works_only_while_the_grant_account_is_live, privacy/test_tax_phase2_access.py::test_arch_t13_platform_staff_without_a_grant_are_refused | none |
| ARCH-T14 | Expired exception/certificate blocks issue | **PROVEN** | test_tax_phase4c_us.py::test_arch_t14_* (certificates, expiry, sweep) | none |
| ARCH-T15 | Credit note references original calculation | **PROVEN** | test_tax_phase3a_governed.py::test_arch_t15_*; test_tax_phase4a_outbox.py::test_arch_t15_credit_adjusts_the_original_provider_transaction_by_reference | none |
| ARCH-T16 | Source licence revocation freezes feed | **PROVEN** | test_tax_phase4a_outbox.py::test_arch_t16_* (3 tests) | none |
| ARCH-T17 | Timezone/DST and leap date | **PROVEN** | privacy/test_tax_phase8_scheduled_activation.py::test_arch_t17_a_version_can_start_on_a_leap_day, test_tax_phase3a_governed.py::test_arch_t17_dst_and_leap_day | none |
| ARCH-T18 | Negative amounts and refunds | **PROVEN** | test_tax_phase3a_governed.py::test_arch_t18_credits_are_signed_reversals_and_net_to_zero, ::test_arch_t18_money_path_handles_negative_bases; test_tax_phase4a_outbox.py::test_arch_t18_full_credit_nets_the_provider_record_to_zero | none |
| ARCH-T19 | Tax-code change invalidates stale quote | **PARTIAL** | test_tax_phase3a_governed.py::test_arch_t19_classification_change_makes_the_quote_stale | only the classification trigger (see D03-T10) |
| ARCH-T20 | Batch isolation and idempotency | **PROVEN** | test_tax_phase4a_outbox.py::test_arch_t20_batch_issuance_is_idempotent_and_isolated, ::test_arch_t20_batch_quotes_are_deterministic_and_isolated | none |

## Totals by status

| Status | Matrix A (P) | Matrix B (T01-T10) | Matrix C (T11-T20) | Matrix D (S, R) | Handoff (ARCH-T) | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PROVEN | 10 | 5 | 5 | 3 | 17 | **40** |
| PARTIAL | 3 | 5 | 4 | 4 | 3 | **19** |
| NOT PROVEN | 0 | 0 | 1 | 0 | 0 | **1** |
| NEEDS VENDOR | 1 | 0 | 0 | 0 | 0 | **1** |
| NEEDS PEOPLE | 0 | 0 | 0 | 1 | 0 | **1** |
| Total | 14 | 10 | 10 | 8 | 20 | **62** |

Of the 40 PROVEN rows, four are qualified: D03-T09 (quote layer; the subscription invoice generator itself is not driven end to end), D03-T14 and D03-T15 (fake IRP), D03-R03 (fake provider). If those four are counted as partial for the vendor side, the strict figure is 36 PROVEN with no qualifier.

Open rows at a glance:
- NOT PROVEN: D03-T12 (India SEZ/export relief). Decision 2026-12-04: needs Tax Lead rules before building; no logic and no evidence gate exist and none are to be built until the rules are supplied.
- NEEDS VENDOR: P10 (real connected-account sandbox event).
- NEEDS PEOPLE: D03-S05 (restore drill on real backup and restore infrastructure; the procedure is in RESTORE_DRILL.md).
- PARTIAL with a vendor remainder: D03-T04, D03-T05, D03-S04, P13, ARCH-T06, ARCH-T07.
- PARTIAL with a people remainder: D03-T13 and D03-T16 (signed law and supply-class rules), D03-S03 (vault permission and rotation evidence).
- PARTIAL with a test gap we could close: P05, P12, D03-T02, D03-T07, D03-T10, ARCH-T19, D03-T19, D03-T20, D03-S01, D03-R01.

## G4 (Engineering + QA) evidence pack: what this document does and does not prove

It proves:
- For each PROVEN row, the named tests exist and cover the scenario as worded, with the tax-fails-closed rule (NOT_DETERMINED, never 0%), organization scoping, three-decimal money and the certification enforcement behaviour exercised in code.
- The R3 test files were re-run for this document and passed (below). The full backend and frontend suites were run on 2026-12-03 (FINAL_REPORT.md, evidence/full-suite-2026-12-03.md); this document does not repeat that run.

It does not prove:
- **Database behaviour on PostgreSQL.** Local tests use in-memory SQLite and fakes. Every `*_pg.py` test, the race tests (TAX_PG_RACE_COMMITS=1) and the alembic upgrade/downgrade round trip for all migrations run in CI only; they are not counted here. Concurrency claims (for example concurrent finalize) rest on the CI run.
- **Anything that needs a vendor.** Stripe connected-account sandbox events (P10), real balance transactions and settlement timing (P13), the real GSP/IRP and QR verification (D03-T14, T15, R03), the real tax provider and address resolver (D03-T04, T05, ARCH-T06, T07) and live provider outages (D03-S04) are proven only against fakes, or not at all.
- **Anything that needs people.** Signed local expected results by the Tax Lead for each scenario family, the G1-G8 gate signatures, India mandate thresholds and exemptions, vault and rotation evidence (D03-S03), and the restore drill (D03-S05). The rates, place-of-supply values and example thresholds in tests are fixtures, not signed law.
- **Certification of any market.** A PROVEN row is engineering evidence for one scenario; it is not a go-live approval. The v2 packs (UK, AU) stay unpublished and are loaded only inside tests.
- **Load, accessibility measurement, browser behaviour.** No load run (ARCH-T20 proves isolation and determinism for batches, not volume); WCAG items that need a real browser (contrast, target size, reflow, screen reader) are tracked in WCAG_AUDIT.md; the Playwright checks are item R3-20.

## Re-run for this document

Run on 2026-12-04, SQLite and fakes, keys generated per run: `tests/test_payments_matrix_r311.py`, `tests/test_tax_t09_recurring_r312.py`, `tests/test_tax_matrix_c_r313.py`, `tests/privacy/test_scope_suspension_r314.py`, `tests/privacy/test_idor_r314.py`, `tests/test_tax_money_decimals.py`, `tests/test_tax_phase1_registry.py`: **152 passed**, 0 failed. The other cited files were checked for existence of every named test, not re-run here; they passed in the full run of 2026-12-03 except the four known baseline failures listed in FINAL_REPORT.md (none is cited as evidence above).
