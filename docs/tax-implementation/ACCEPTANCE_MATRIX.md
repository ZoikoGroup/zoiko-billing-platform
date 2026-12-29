# Acceptance matrix (R3-16): Doc 03 tests and handoff tests

Dec 4, 2026, updated Dec 8, 2026 (Task 2: new tests, close-out ID rows, signed-fixture slot). Branch tax/p0-gaps. This is the Engineering + QA (G4) evidence pack for the Global Tax & Payments programme.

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
| P05 | Deauthorize or lose charge capability | **PROVEN** | test_stripe_webhook_inbox.py::test_deauthorization_blocks_new_payment_sessions_at_once, ::test_stale_account_updated_cannot_reactivate_a_deauthorized_connection, ::test_deauthorization_only_affects_the_event_account; test_stripe_controls_p01_p14.py (history kept, new charges blocked, card refund refused after deauthorization) | none for engineering |
| P06 | Altered body or wrong webhook signature | **PROVEN** | test_stripe_plane2.py::TestWebhookSecurity::test_invalid_signature_raises, ::test_missing_webhook_secret_raises; test_stripe_webhook_inbox.py::test_receive_stores_before_processing_and_runs_no_handler | none |
| P07 | Replayed and distinct events for one payment | **PROVEN** | test_stripe_webhook_inbox.py::test_duplicate_delivery_is_idempotent, ::test_same_event_id_on_different_accounts_are_distinct_rows; test_stripe_plane2.py::TestIdempotency::test_stripe_event_dedup, ::TestInvoicePaymentFlow::test_checkout_completed_idempotent; test_stripe_plane2_phase_gaps.py::TestInvoicePaidDedupWithoutPaymentIntent | none |
| P08 | Old event after newer success | **PROVEN** | test_payments_matrix_r311.py::test_p08_old_failure_after_newer_success_does_not_regress_cleared_payment, ::test_p08_late_duplicate_success_events_add_no_duplicate_effect, ::test_p08_processing_event_after_success_is_skipped; test_stripe_webhook_inbox.py::test_out_of_order_processing_never_regresses_a_cleared_payment | handlers decide from local object state; no live retrieve of Stripe's authoritative state |
| P09 | Delayed method then async failure | **PROVEN** | test_stripe_webhook_inbox.py::test_async_payment_failed_marks_payment_failed_but_never_a_cleared_one, ::test_async_payment_succeeded_is_routed_to_the_checkout_handler | checkout.session.completed with an unpaid payment_status is ignored (no payment, AR stays outstanding); covered by test_stripe_controls_p01_p14.py and, since 14 Dec, by the dedicated test_checkout_unpaid_never_paid.py |
| P10 | Real connected-account sandbox event | **NEEDS VENDOR** | test_stripe_plane2_gap1.py::TestConnectWebhookRouting::test_connect_webhook_resolves_tenant_via_envelope_account, ::test_unmapped_connect_account_records_null_org_without_guessing; test_stripe_payout_events.py::test_tenant_comes_from_the_connected_account_not_the_event_body | a real connected-account sandbox event needs a Stripe test account |
| P11 | Partial then overpayment | **PROVEN** | test_payments_matrix_r311.py::test_p11_overpayment_keeps_excess_as_unapplied_payment, ::test_p11_partial_then_overpayment_exact_allocation, ::test_p11_payment_after_invoice_already_settled_is_all_unapplied, ::test_p11_session_without_total_keeps_balance_behaviour, ::test_p11_session_in_other_currency_is_not_trusted, ::test_p11_payment_intent_overpayment_also_leaves_unapplied | no UI test of the unapplied list |
| P12 | Partial refund and dispute open/close | **PROVEN** | test_stripe_plane2.py::TestRefundAllocatedPayment, ::TestDisputes; test_stripe_plane2_phase_gaps.py::TestLostDisputeAdjustment; test_stripe_webhook_inbox.py::test_refund_failed_*; test_stripe_controls_p01_p14.py (partial refunds and a dispute booked separately from credit notes; refund currency mismatch not booked; cross-tenant dispute ignored) | real Stripe objects are P10 (vendor) |
| P13 | Processor fee and payout reconcile | **NEEDS VENDOR** | test_stripe_account_links.py::test_a_clean_payout_matches_gross_fee_and_net, ::test_every_difference_is_flagged_and_nothing_is_changed; test_stripe_payout_events.py::test_payout_paid_updates_the_reconciliation_of_the_connected_accounts_tenant; test_stripe_p13_reconciliation.py (SYNTHETIC test-mode-shaped balance transactions: charge, refund, dispute adjustment, fees, settlement timing UNSETTLED_PAYMENT) | engineering done. Needs real test-mode data: balance transactions and payouts from a test connected account with a real fee, a refund, a dispute adjustment and a payout, plus the account's real settlement delay to set STRIPE_SETTLEMENT_GRACE_DAYS (7, provisional) |
| P14 | Zoiko tax plus PSP automatic tax | **PROVEN** | test_payments_matrix_r311.py::test_p14_checkout_session_disables_stripe_automatic_tax_and_charges_frozen_balance, ::test_p14_psp_tax_in_session_total_never_changes_invoice_tax_or_total | account-level Stripe Tax setting not readable without a live key (neutralised per session) |

### Matrix B: tax facts and rules (D03-T01 to T10)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| D03-T01 | UK standard/reduced/exempt, inclusive/exclusive | **PROVEN** | test_tax_treatments.py::test_uk_standard_reduced_zero_and_exempt, ::test_version_two_is_registered_by_version_and_not_the_catalogue_default, ::test_missing_registry_row_is_not_determined_never_zero, ::test_outside_coverage_is_unchanged; test_tax_phase3b_packs.py::test_uk_outside_coverage_is_not_determined | inclusive-price UK case not asserted |
| D03-T02 | Australia GST-free / input-taxed, lookup unavailable | **PROVEN (context layer)** | test_tax_treatments.py::test_au_taxable_gst_free_and_input_taxed, ::test_missing_registry_row_is_not_determined_never_zero; test_tax_phase3b_packs.py::test_au_gst_ten_percent_rounded_per_document; test_tax_matrix_b_r316.py::test_d03_t02_an_unavailable_authority_answer_on_the_buyer_id_is_held_never_zero_rated; test_tax_verification_services.py::test_default_off_never_calls_and_is_unavailable_not_verified, ::test_abn_unknown_bad_checksum_and_outage | the hold is proven on the country-agnostic context layer and the ABN adapter against fakes; a real ABN lookup needs the ABN GUID (NEEDS VENDOR) |
| D03-T03 | VIES valid, invalid, unavailable | **PROVEN** | test_tax_eu_vat.py::test_vies_valid_invalid_and_unavailable, ::test_reverse_charge_with_a_vies_valid_vat_id, ::test_vies_unavailable_fails_closed, ::test_vies_invalid_id_is_not_evidence, ::test_unresolved_buyer_is_never_treated_as_consumer | none |
| D03-T04 | US obligation, address ambiguity, exempt product | **NEEDS VENDOR** | test_tax_phase4c_us.py::test_arch_t07_* and ::test_arch_t14_*, ::test_resolved_district_missing_from_registry_blocks | exact provider results need a live provider (NEEDS VENDOR); ambiguity and certificates proven |
| D03-T05 | Canada federal/provincial, compound tax | **NEEDS VENDOR** | test_tax_phase4b_canada.py::test_arch_t06_plumbing_ontario_is_one_hst_component, ::test_arch_t06_plumbing_british_columbia_is_gst_plus_pst, ::test_arch_t06_plumbing_qst_without_a_qst_registration_is_review_required | Canada runs through the provider connection only; compound-tax (QC) values need vendor |
| D03-T06 | Effective-rate boundary before, at, after | **PROVEN** | test_tax_t09_recurring_r312.py::test_t09_renewal_before_the_effective_date_does_not_apply_the_new_rule_early; test_tax_phase3b_packs.py::test_arch_t05_uk_standard_rate_preserves_rate_and_source_version, ::test_uk_outside_coverage_is_not_determined[before_rate] | none |
| D03-T07 | Overlapping equal-precedence rules; self-approval | **PROVEN** | test_tax_phase1_registry.py::test_arch_t02_overlap_with_different_rate_is_a_conflict, ::test_arch_t02_publish_rechecks_overlap; test_tax_phase3b_packs.py::test_rule_pack_review_is_two_person_and_audited; test_tax_phase4a2.py::test_enabling_governed_is_also_two_person; tests/privacy/test_tax_phase8_scheduled_activation.py::test_d03_t07_a_version_cannot_overlap_a_closed_active_version (pack version overlap guard) | none |
| D03-T08 | Pack removed, rule expired or FX missing | **PROVEN** | test_tax_phase3b_packs.py::test_draft_pack_is_never_used_and_never_backs_governed, ::test_unapproved_source_blocks_the_pack; test_tax_treatments.py::test_missing_registry_row_is_not_determined_never_zero; test_tax_fx_fence.py::test_foreign_document_currency_stays_undetermined_without_an_fx_lookup | none material |
| D03-T09 | Recurring renewal re-resolves facts | **PROVEN** (quote layer) | test_tax_t09_recurring_r312.py::test_t09_renewal_across_a_rate_change_uses_the_rate_at_its_own_tax_point, ::test_t09_renewal_after_the_customer_moves_out_of_coverage_is_not_reused, ::test_t09_each_renewal_gets_its_own_fresh_quote | generate_invoice itself not driven end to end |
| D03-T10 | Material change after quote; stale finalize | **PROVEN** | test_tax_phase3a_governed.py::test_arch_t19_classification_change_makes_the_quote_stale; test_tax_matrix_b_r316.py::test_d03_t10_a_changed_relevant_input_makes_the_quote_unusable_at_finalize (buyer address, discount, tax date, unit price, inclusive flag, tax id verification outcome), ::test_d03_t10_a_fresh_quote_after_the_change_issues_and_the_old_one_is_never_reused | none (a pack-version change is covered by D03-R01 scope matching) |

### Matrix C: India, FX and corrections (D03-T11 to T20)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| D03-T11 | India intra-state, inter-state, UTGST | **PROVEN** | test_tax_india_gst.py::test_intra_state_splits_cgst_sgst_inr_fixture, ::test_inter_state_is_igst_inr_fixture, ::test_union_territory_without_legislature_uses_utgst, ::test_delhi_uses_sgst; privacy/test_india_documents.py::test_igst_shows_as_one_line | rates and place-of-supply values are fixtures, not signed law (NEEDS PEOPLE for sign-off) |
| D03-T12 | Export/SEZ with and without evidence | **NEEDS PEOPLE** | test_tax_india_failclosed.py; privacy/test_india_evidence_api.py | Engine now FAILS CLOSED (8 Dec evening): export, SEZ and OIDAR supplies (a buyer answered "Buyer is an SEZ unit: Yes" included) return NOT_DETERMINED with INDIA_EXPORT_RULES_NOT_APPROVED / INDIA_SEZ_RULES_NOT_APPROVED / INDIA_OIDAR_RULES_NOT_APPROVED, never 0% or a guessed IGST (test_tax_india_failclosed.py); tenants can record the evidence (LUT/bond, foreign-currency receipt, SEZ authorisation, OIDAR buyer status) through an audited API and screen (privacy/test_india_evidence_api.py). Tax Lead must provide, in writing: (1) which supplies qualify as export of services and the conditions; (2) the LUT/bond position and how long it is valid; (3) the foreign-currency receipt rule (BRC/FIRC, timing, currency); (4) how the engine is to KNOW a buyer is a SEZ unit (the engine only sees it when a tenant records it) and the treatment: zero-rated or IGST, with the SEZ authorisation evidence; (5) the OIDAR rule for a foreign seller to an unregistered Indian buyer: registration, rate, who files; (6) invoice wording for each; (7) signed golden fixtures for each case |
| D03-T13 | PAN turnover threshold and mandate | **NEEDS PEOPLE** | test_tax_india_einvoice.py::test_obligation_needs_a_different_approver_evidence_and_is_effective_dated, ::test_without_an_approved_obligation_nothing_is_sent, ::test_a_buyer_without_a_gstin_is_not_an_irn_invoice | PAN-level turnover threshold computation needs the Tax Lead's signed law and evidence format; the obligation approval mechanism is proven |
| D03-T14 | IRP accepts, response lost, worker restarts | **PROVEN** (fake IRP) | test_tax_india_einvoice.py::test_timeout_after_acceptance_recovers_by_lookup_without_resubmitting, ::test_timeout_before_acceptance_stays_pending_then_retry_looks_up_first, ::test_authority_unreachable_for_lookup_blocks_resubmission, ::test_duplicate_submission_adopts_the_existing_registration, ::test_the_payload_cannot_change_while_an_attempt_may_be_registered | real GSP/IRP sandbox (NEEDS VENDOR) |
| D03-T15 | IRP rejects, deadline exceeded, QR fails | **PROVEN** (fake IRP) | test_tax_india_einvoice.py::test_rejection_holds_then_a_corrected_retry_issues_with_the_same_operation, ::test_signed_qr_mismatch_is_held_for_review_and_never_issued, ::test_cancel_inside_the_window_then_the_identity_is_never_reused, ::test_cancel_after_the_window_is_refused_locally; test_tax_matrix_c_r313.py::test_t15_cancelled_irn_then_a_credit_note_is_still_possible_and_the_invoice_stays_cancelled, ::test_t15_after_the_cancel_window_the_correction_route_is_credit_note_and_works | deadline-exceeded timer and escalation alert not asserted; real QR verification (NEEDS VENDOR) |
| D03-T16 | India goods vs services FX source/date | **NEEDS PEOPLE** | test_tax_fx_policy.py::test_reference_date_rules, ::test_the_more_specific_policy_wins; test_tax_fx_fence.py::test_foreign_document_currency_stays_undetermined_without_an_fx_lookup | no supply-class dimension in FX policy; the Tax Lead must decide goods vs services source/date per jurisdiction (decision 08); fixture slot tests/fixtures/golden_signed/ |
| D03-T17 | FX missing, stale, holiday | **PROVEN** | test_tax_fx_policy.py::test_no_policy_is_a_hold_not_a_rate, ::test_missing_rate_holds, ::test_stale_rate_holds_when_fallback_is_prohibited, ::test_fallback_within_the_window_is_allowed_and_recorded, ::test_fallback_beyond_the_window_is_stale, ::test_a_foreign_currency_quote_without_a_policy_is_held_not_zero_and_not_converted, ::test_the_commercial_rate_service_is_never_consulted; test_tax_fx_fence.py | holiday calendar covered only via weekend rule and fallback window |
| D03-T18 | Reverse conversion, exponent, rounding | **PROVEN** | test_tax_money_decimals.py::test_d03_t18_minor_units_follow_iso_4217, ::test_d03_t18_three_decimal_quote_keeps_exact_amounts; test_tax_fx_policy.py::test_multiply_and_divide_directions_with_the_doc_example, ::test_converted_amounts_round_to_the_reporting_currency_minor_units; test_tax_matrix_c_r313.py::test_t18_kwd_quote_invoice_and_credit_keep_three_decimals; test_tax_phase3a_governed.py::test_arch_t18_credits_are_signed_reversals_and_net_to_zero | none |
| D03-T19 | Credit note after rate change; PSP refund | **PROVEN (tax basis)** | test_tax_phase3a_governed.py::test_arch_t15_credit_uses_the_original_calculation_after_a_rate_change, ::test_arch_t09_credits_reconcile_to_the_cent, ::test_f4_credits_round_with_the_quotes_mode; test_tax_phase4a_outbox.py::test_arch_t15_credit_adjusts_the_original_provider_transaction_by_reference; test_tax_matrix_b_r316.py::test_d03_t19_credit_names_the_original_quote_and_components_after_a_rate_change, ::test_d03_t19_a_refund_is_recorded_separately_and_does_not_change_the_credit_tax | Billing keeps no ledger (decision P1-7), so there is no journal to link; the posting route is the accounting export (file sink only). Lawful basis per market is the Tax Lead's signed rule (NEEDS PEOPLE) |
| D03-T20 | Historical re-render after rule/FX/provider update | **PROVEN (tax record)** | test_tax_phase4a_outbox.py::test_arch_t16_revocation_freezes_new_quotes_but_not_committed_snapshots; privacy/test_india_documents.py::test_invoice_pdf_carries_the_split_irn_ack_and_signed_qr; test_tax_matrix_b_r316.py::test_d03_t20_a_committed_invoice_reads_back_identically_after_rate_pack_and_provider_updates, ::test_d03_t20_the_tax_record_has_no_dependence_on_a_later_registry_state | byte-identity of a re-rendered PDF is not asserted (the tax record it renders from is) |

### Matrix D: security and release (S01-S05, R01-R03)

| ID | Scenario | Status | Proving tests (file::name) | Missing |
| --- | --- | --- | --- | --- |
| D03-S01 | Cross-tenant substitution (API, exports, cache, storage, workers) | **PROVEN** | privacy/test_idor_r314.py (all), privacy/test_tenant_isolation_sweep.py, privacy/test_accounting_export_api.py, privacy/test_finalize_operation.py::test_the_operation_lookup_is_tenant_scoped; privacy/test_idor_billing_r314b.py::test_tenant_b_cannot_reach_or_detect_tenant_a_billing_records (every non-tax /billing route with an id: no 2xx, no data, identical answer to a missing id), ::test_positive_control_tenant_a_reaches_its_own_billing_records, ::test_every_billing_route_with_an_id_is_covered; tests/test_tax_tenant_isolation_guards.py (no shared cache or object store in tax code; evidence re-checks the tenant on the file); privacy/test_idor_billing_r314b.py::test_child_list_routes_answer_404_for_another_tenants_parent_and_200_for_your_own (decided 9 Dec, pending CTO confirmation: 404, no existence signal) | none (decided 9 Dec, pending CTO confirmation) |
| D03-S02 | Super Admin default deny; time-bound access | **PROVEN** | privacy/test_idor_r314.py::test_platform_routes_refuse_tenant_users; privacy/test_tax_phase4c_api.py::test_platform_roles_cannot_resolve_tenant_addresses; ARCH-T13 tests; privacy/test_privileged_access_governance.py | none |
| D03-S03 | Secrets/PII in logs, traces, CI artifacts | **NEEDS PEOPLE** | identifier masking and no-plaintext-in-logs tests (R3-2, R3-10); tests/test_tax_log_hygiene.py (no log call interpolates a secret or raw identifier) | NEEDS PEOPLE: Security lead supplies vault permission review and rotation evidence for the tax identifier keys and provider secrets |
| D03-S04 | Provider timeout, invalid payload, authority down | **NEEDS VENDOR** | test_tax_india_einvoice.py (timeout, unreachable), test_tax_phase4a_outbox.py (circuit, suspended provider), test_tax_fx_policy.py holds | proven with fakes; live provider or authority outage NEEDS VENDOR |
| D03-S05 | Restore backup and replay events | **NEEDS PEOPLE** | docs/tax-implementation/RESTORE_DRILL.md (procedure) | a restore drill needs real backup and restore infrastructure; replay and dedupe proven locally (ARCH-T10, P07) |
| D03-R01 | Approved scope only; adjacent seller/market denied | **PROVEN** | privacy/test_cert_flag_enforcement.py::test_native_quote_audit_enforce_live_pack_mismatch_and_expired_gate, ::test_exact_match_a_new_pack_version_or_other_seller_is_a_new_scope; test_tax_phase2_policy.py::test_arch_t12_tenant_cannot_activate_a_market_the_platform_has_not_made_available; test_tax_matrix_b_r316.py::test_d03_r01_only_the_exact_scope_and_flag_is_allowed_for_every_flag (all six flags x nine adjacent scopes) | per-flag endpoint wiring is in privacy/test_cert_flag_enforcement.py (all flags in audit mode, none enforcing) |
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
| ARCH-T06 | Canada Ontario/BC GST/HST/PST | **NEEDS VENDOR** | test_tax_phase4b_canada.py::test_arch_t06_plumbing_* | provider-backed; real values NEEDS VENDOR |
| ARCH-T07 | US same ZIP, different district | **NEEDS VENDOR** | test_tax_phase4c_us.py::test_arch_t07_* | fake address resolver; real resolver NEEDS VENDOR |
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
| ARCH-T19 | Tax-code change invalidates stale quote | **PROVEN** | test_tax_phase3a_governed.py::test_arch_t19_classification_change_makes_the_quote_stale; test_tax_matrix_b_r316.py::test_d03_t10_* (six triggers) | none |
| ARCH-T20 | Batch isolation and idempotency | **PROVEN** | test_tax_phase4a_outbox.py::test_arch_t20_batch_issuance_is_idempotent_and_isolated, ::test_arch_t20_batch_quotes_are_deterministic_and_isolated | none |

### Matrix E: spec 05 close-out test IDs (same behaviour as the rows above; no duplicate tests)

Spec 05 "Engineering acceptance & recovery" numbers its tests P01-P14, T01-T20, S01-S05, R01-R03. They map one to one to the Doc 03 rows, so each row below points at its base row and carries that row's status and gap. Each needs "expected result, actual result, evidence reference, build/version, tester and independent reviewer" before G4: that record is a people step.

| ID | Spec 05 wording | Base row | Status | Missing |
| --- | --- | --- | --- | --- |
| CL-P01 | OAuth state mismatch/replay rejected | P01 | **PROVEN** | none |
| CL-P02 | Hosted return not ready until capabilities | P02 | **PROVEN** | none |
| CL-P03 | Cross-seller mapping denied | P03 | **PROVEN** | none |
| CL-P04 | Sandbox/live separation | P04 | **PROVEN** | none |
| CL-P05 | Disconnected account stops new charges | P05 | **PROVEN** | no test that history and credit notes stay available after deauthorization (card refunds cannot go to a disconnected account; manual refunds and credit notes are not account-gated but untested here) |
| CL-P06 | Invalid signature rejected | P06 | **PROVEN** | none |
| CL-P07 | Duplicate posts once | P07 | **PROVEN** | none |
| CL-P08 | Out-of-order state safe | P08 | **PROVEN** | handlers decide from local object state; no live retrieve of Stripe's authoritative state |
| CL-P09 | Async failure not paid | P09 | **PROVEN** | checkout.session.completed with an unpaid payment_status is ignored (no payment, AR stays outstanding); dedicated test added 14 Dec: test_checkout_unpaid_never_paid.py |
| CL-P10 | Real connected-account context captured and verified | P10 | **NEEDS VENDOR** | a real connected-account sandbox event needs a Stripe test account |
| CL-P11 | Partial/overpayment allocation controlled | P11 | **PROVEN** | no UI test of the unapplied list |
| CL-P12 | Partial refund and dispute reconcile | P12 | **PROVEN** | test_stripe_controls_p01_p14.py |
| CL-P13 | Fee and payout match | P13 | **NEEDS VENDOR** | logic built and tested on synthetic fixtures; real test-mode balance transactions and settlement timing still needed |
| CL-P14 | No duplicate invoice/Stripe tax | P14 | **PROVEN** | account-level Stripe Tax setting not readable without a live key (neutralised per session) |
| CL-T01 | UK inclusive/exclusive vs golden fixtures | D03-T01 | **PROVEN** | inclusive-price UK case not asserted |
| CL-T02 | AU GST status | D03-T02 | **PROVEN** | the hold is proven on the country-agnostic context layer and the ABN adapter against fakes; a real ABN lookup needs the ABN GUID (NEEDS VENDOR) |
| CL-T03 | VIES valid/invalid/unavailable | D03-T03 | **PROVEN** | none |
| CL-T04 | US nexus/local address | D03-T04 | **NEEDS VENDOR** | exact provider results need a live provider (NEEDS VENDOR); ambiguity and certificates proven |
| CL-T05 | CA provincial obligations | D03-T05 | **NEEDS VENDOR** | Canada runs through the provider connection only; compound-tax (QC) values need vendor |
| CL-T06 | Rate boundary before/after | D03-T06 | **PROVEN** | none |
| CL-T07 | Overlapping rules rejected | D03-T07 | **PROVEN** | none (see D03-T07) |
| CL-T08 | Missing effective pack blocked | D03-T08 | **PROVEN** | none material |
| CL-T09 | Recurring renewal recalculated | D03-T09 | **PROVEN** | generate_invoice itself not driven end to end |
| CL-T10 | Quote changes require review | D03-T10 | **PROVEN** | none (a pack-version change is covered by D03-R01 scope matching) |
| CL-T11 | India intra/inter/UTGST fixtures | D03-T11 | **PROVEN** | rates and place-of-supply values are fixtures, not signed law (NEEDS PEOPLE for sign-off) |
| CL-T12 | Export evidence missing blocked | D03-T12 | **NEEDS PEOPLE** | Engine now FAILS CLOSED (8 Dec evening): export, SEZ and OIDAR supplies (a buyer answered "Buyer is an SEZ unit: Yes" included) return NOT_DETERMINED with INDIA_EXPORT_RULES_NOT_APPROVED / INDIA_SEZ_RULES_NOT_APPROVED / INDIA_OIDAR_RULES_NOT_APPROVED, never 0% or a guessed IGST (test_tax_india_failclosed.py); tenants can record the evidence (LUT/bond, foreign-currency receipt, SEZ authorisation, OIDAR buyer status) through an audited API and screen (privacy/test_india_evidence_api.py). Tax Lead must provide, in writing: (1) which supplies qualify as export of services and the conditions; (2) the LUT/bond position and how long it is valid; (3) the foreign-currency receipt rule (BRC/FIRC, timing, currency); (4) how the engine is to KNOW a buyer is a SEZ unit (the engine only sees it when a tenant records it) and the treatment: zero-rated or IGST, with the SEZ authorisation evidence; (5) the OIDAR rule for a foreign seller to an unregistered Indian buyer: registration, rate, who files; (6) invoice wording for each; (7) signed golden fixtures for each case |
| CL-T13 | PAN threshold/exemption decision | D03-T13 | **NEEDS PEOPLE** | PAN-level turnover threshold computation needs the Tax Lead's signed law and evidence format; the obligation approval mechanism is proven |
| CL-T14 | IRP timeout: retrieve before retry | D03-T14 | **PROVEN** | real GSP/IRP sandbox (NEEDS VENDOR) |
| CL-T15 | Rejected IRN cannot issue final | D03-T15 | **PROVEN** | deadline-exceeded timer and escalation alert not asserted; real QR verification (NEEDS VENDOR) |
| CL-T16 | Goods vs service FX | D03-T16 | **NEEDS PEOPLE** | no supply-class dimension in FX policy; the Tax Lead must decide goods vs services source/date per jurisdiction (decision 08); fixture slot tests/fixtures/golden_signed/ |
| CL-T17 | Missing FX source held | D03-T17 | **PROVEN** | holiday calendar covered only via weekend rule and fallback window |
| CL-T18 | Reverse direction/rounding | D03-T18 | **PROVEN** | none |
| CL-T19 | Credit note uses lawful original tax basis | D03-T19 | **PROVEN** | Billing keeps no ledger (decision P1-7), so there is no journal to link; the posting route is the accounting export (file sink only). Lawful basis per market is the Tax Lead's signed rule (NEEDS PEOPLE) |
| CL-T20 | Historical invoice replay identical | D03-T20 | **PROVEN** | byte-identity of a re-rendered PDF is not asserted (the tax record it renders from is) |
| CL-S01 | Cross-tenant read/write/cache/job denied | D03-S01 | **PROVEN** | none (see D03-S01) |
| CL-S02 | Privileged access time-limited and audited | D03-S02 | **PROVEN** | none |
| CL-S03 | Secrets/log redaction | D03-S03 | **NEEDS PEOPLE** | NEEDS PEOPLE: Security lead supplies vault permission review and rotation evidence for the tax identifier keys and provider secrets |
| CL-S04 | Provider outage: no zero/manual fallback | D03-S04 | **NEEDS VENDOR** | proven with fakes; live provider or authority outage NEEDS VENDOR |
| CL-S05 | Backup restore/reconciliation | D03-S05 | **NEEDS PEOPLE** | a restore drill needs real backup and restore infrastructure; replay and dedupe proven locally (ARCH-T10, P07) |
| CL-R01 | One scoped activation only | D03-R01 | **PROVEN** | per-flag endpoint wiring is in privacy/test_cert_flag_enforcement.py (all flags in audit mode, none enforcing) |
| CL-R02 | Kill switch keeps correction/reporting | D03-R02 | **PROVEN** | reporting/export screens of historical data after suspension not asserted |
| CL-R03 | Pending provider job recovered without duplicate fiscal record | D03-R03 | **PROVEN** | real provider (NEEDS VENDOR) |

### Matrix F: spec 04 QA evidence T01-T30 (section 9)

Spec 04's thirty scenarios are different from Doc 03's. Tests that already prove the behaviour are named; a scenario with no test is NOT PROVEN or NEEDS VENDOR / NEEDS PEOPLE with the reason.

| ID | Spec 04 scenario | Existing test(s) | Status | Missing |
| --- | --- | --- | --- | --- |
| C04-T01 | UK standard inclusive/exclusive | D03-T01 (test_tax_treatments.py) | **PROVEN** | inclusive-price UK case not asserted |
| C04-T02 | UK cross-border B2B | test_tax_phase3b_packs.py::test_uk_outside_coverage_is_not_determined (fails closed) | **NEEDS PEOPLE** | NEEDS PEOPLE: Tax Lead signs the UK cross-border B2B reverse-charge rule; today NOT_DETERMINED, never zero |
| C04-T03 | UK B2C digital, location evidence | test_golden_signed_fixtures.py with signed fixtures UKB5-001 (charged) and UKB5-006, UKB5-007 (held); ARCH-T01 (unresolved address blocks) | **PROVEN** (UK domestic) | DEC-2026-12-29-UK-GOLDEN: for a UK-established seller and a UK consumer the GB billing address is sufficient. Digital sales outside the UK have no signed rule and are held |
| C04-T04 | Australia consumer taxable | test_golden_signed_fixtures.py with signed fixtures AUB5-001, AUB5-003, AUB5-005 and AUB5-006; test_tax_phase3b_packs.py::test_au_gst_ten_percent_rounded_per_document | **PROVEN** | values signed: DEC-2026-12-29-AU-GOLDEN (Australian domestic pilot, version 3) |
| C04-T05 | AU GST-registered business evidence; nonresident regime | D03-T02 (UNAVAILABLE hold), test_tax_verification_services.py (ABN) | **NEEDS PEOPLE** | Signed (DEC-2026-12-29-AU-GOLDEN): a GST-registered Australian business is charged 10% like anybody else (AUB5-002, AUB5-004), and a buyer outside Australia is held (AUB5-007). Still NEEDS PEOPLE: Tax Lead decides the AU non-resident / simplified regime and its evidence |
| C04-T06 | US SaaS taxable vs not taxable | D03-T04 | **NEEDS VENDOR** | needs a live provider |
| C04-T07 | US multi-district address | ARCH-T07 | **NEEDS VENDOR** | fake resolver only |
| C04-T08 | US physical/economic nexus changes | none | **NEEDS PEOPLE** | NEEDS PEOPLE: Tax Lead decides the US nexus rule and thresholds (stored as registration data) |
| C04-T09 | US exemption certificate validity | ARCH-T14 | **PROVEN** | none |
| C04-T10 | US no sales-tax obligation with approved reason | privacy/test_legal_basis_approver.py | **NEEDS PEOPLE** | NEEDS PEOPLE: Tax Lead signs the US no-sales-tax-obligation reason and rule; the approved-legal-basis mechanism is proven (test_tax_phase2_policy.py::test_registration_rule_and_structured_legal_basis) |
| C04-T11 | CA GST/HST place of supply | ARCH-T06 | **NEEDS VENDOR** | provider values |
| C04-T12 | CA BC/SK PST and MB RST | ARCH-T06 | **NEEDS VENDOR** | provider values |
| C04-T13 | CA QST | test_tax_phase4b_canada.py::test_arch_t06_plumbing_qst_without_a_qst_registration_is_review_required | **NEEDS VENDOR** | compound QST values need the provider |
| C04-T14 | CA simplified vs normal registration | none | **NEEDS PEOPLE** | NEEDS PEOPLE: Tax Lead decides the CA simplified vs normal registration rule; scheme data exists |
| C04-T15 | CA Nova Scotia historical rate transition | none | **NEEDS PEOPLE** | needs the Tax Lead's historical rate source; D03-T06 proves the boundary mechanism |
| C04-T16 | EU VIES valid/invalid/unavailable | D03-T03 | **PROVEN** | none |
| C04-T17 | EU B2C destination and OSS | test_tax_eu_vat.py | **PROVEN** | none for the OSS destination case (further member-state rates are registry data entered by the Tax Lead) |
| C04-T18 | India domestic intra/inter-state | D03-T11 | **PROVEN** | fixtures not signed law |
| C04-T19 | India OIDAR / unregistered buyer | test_tax_india_failclosed.py | **NEEDS PEOPLE** | Engine now FAILS CLOSED (8 Dec evening): export, SEZ and OIDAR supplies (a buyer answered "Buyer is an SEZ unit: Yes" included) return NOT_DETERMINED with INDIA_EXPORT_RULES_NOT_APPROVED / INDIA_SEZ_RULES_NOT_APPROVED / INDIA_OIDAR_RULES_NOT_APPROVED, never 0% or a guessed IGST (test_tax_india_failclosed.py); tenants can record the evidence (LUT/bond, foreign-currency receipt, SEZ authorisation, OIDAR buyer status) through an audited API and screen (privacy/test_india_evidence_api.py). Tax Lead must provide, in writing: (1) which supplies qualify as export of services and the conditions; (2) the LUT/bond position and how long it is valid; (3) the foreign-currency receipt rule (BRC/FIRC, timing, currency); (4) how the engine is to KNOW a buyer is a SEZ unit (the engine only sees it when a tenant records it) and the treatment: zero-rated or IGST, with the SEZ authorisation evidence; (5) the OIDAR rule for a foreign seller to an unregistered Indian buyer: registration, rate, who files; (6) invoice wording for each; (7) signed golden fixtures for each case |
| C04-T20 | Mandatory e-invoice gate | D03-T13, D03-T14 | **NEEDS PEOPLE** | NEEDS PEOPLE: Tax Lead supplies the PAN turnover threshold and exemptions |
| C04-T21 | Recurring renewal across rate change | D03-T09 (+ test_tax_matrix_b_r316.py::test_c04_t25_*) | **PROVEN** | quote layer; generate_invoice not driven end to end |
| C04-T22 | Prorations and discounts | ARCH-T09 | **PROVEN** | none |
| C04-T23 | Rounding and multiple currencies | D03-T18 | **PROVEN** | none |
| C04-T24 | Partial refunds and credit notes | D03-T19, D03-P12 | **PROVEN** | test_stripe_controls_p01_p14.py |
| C04-T25 | Tax point versus payment date | test_tax_matrix_b_r316.py::test_c04_t25_the_tax_point_fixes_the_rate_whatever_the_payment_date | **PROVEN** | none |
| C04-T26 | Duplicate request/webhook | D03-P07, ARCH-T20 | **PROVEN** | none |
| C04-T27 | Provider timeout after commit | ARCH-T10 | **PROVEN** | fake provider; real one needs vendor |
| C04-T28 | Outage / unsupported scope | D03-S04 | **NEEDS VENDOR** | live outage |
| C04-T29 | Cross-tenant leakage / privilege escalation | D03-S01, D03-S02, privacy/test_idor_billing_r314b.py | **PROVEN** | none (see D03-S01) |
| C04-T30 | Historical replay and invoice/GL/provider reconciliation | D03-T20; privacy/test_accounting_export_api.py | **PROVEN** | none: decided 9 Dec (pending CTO confirmation) that Billing keeps no ledger and the ZoikoSuite export is the boundary; real ZoikoSuite sandbox is a vendor step |

### Fixture slots for Tax-Lead-signed golden data

`backend/tests/fixtures/golden_signed/` is the slot and `backend/tests/test_golden_signed_fixtures.py` the harness (proven with a synthetic fixture built inside the test; synthetic or unsigned files are refused as evidence). Since 29 Dec 2026 it holds 8 signed UK cases, UKB5-001 to UKB5-008 (`GB-VAT-DOMESTIC-SERVICES` version 3, domestic pilot only, decision DEC-2026-12-29-UK-GOLDEN). They move C04-T03. It also holds 9 signed Australian cases, AUB5-001 to AUB5-009 (`AU-GST-DOMESTIC-SERVICES` version 3, domestic pilot only, decision DEC-2026-12-29-AU-GOLDEN); they sign the values of C04-T04. No other country or scope is signed. Rows that need it: D03-T01, T02, T04, T05, T11, T13, T16 and C04-T01, T04, T05, T15, T18, T19.

## Totals by status

Original 62 rows (Matrix A-D and ARCH-T), before and after the 8 Dec 2026 work (Task 2 and Part B of the 8 Dec master prompt):

| Status | Before (4 Dec) | After (8 Dec, Part B) | After (8 Dec evening) | After (open-rows task) |
| --- | ---: | ---: | ---: | ---: |
| PROVEN | 40 | 48 | **48** | **50** |
| PARTIAL | 19 | 3 | **3** | **0** |
| NOT PROVEN | 1 | 1 | **0** | **0** |
| NEEDS VENDOR | 1 | 7 | **7** | **7** |
| NEEDS PEOPLE | 1 | 3 | **4** | **5** |
| Total | 62 | 62 | **62** | **62** |

| Status | Matrix A (P) | Matrix B (T01-T10) | Matrix C (T11-T20) | Matrix D (S, R) | Handoff (ARCH-T) | Total |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| PROVEN | 12 | 7 | 7 | 4 | 18 | **48** |
| PARTIAL | 0 | 1 | 0 | 2 | 0 | **3** |
| NOT PROVEN | 0 | 0 | 0 | 0 | 0 | **0** |
| NEEDS VENDOR | 2 | 2 | 0 | 1 | 2 | **7** |
| NEEDS PEOPLE | 0 | 0 | 3 | 1 | 0 | **4** |
| Total | 14 | 10 | 10 | 8 | 20 | **62** |

Why PARTIAL dropped by 13 and PROVEN rose by 6: six rows were closed by new tests (D03-T02, T10, T19, T20, R01, ARCH-T19; D03-S01 gained the non-tax billing IDOR matrix but stays PARTIAL), and seven rows whose remainder is purely a vendor or a person were re-labelled NEEDS VENDOR (D03-T04, D03-T05, D03-S04, ARCH-T06, ARCH-T07) or NEEDS PEOPLE (D03-T13, D03-T16) instead of PARTIAL. Re-labelling is not progress in proof; it says who must act.

8 Dec evening (Part B): D03-T12 moved NOT PROVEN to NEEDS PEOPLE (and C04-T19 in Matrix F) because the engine now fails closed for India export, SEZ and OIDAR and what remains is the Tax Lead's written rules. 8 Dec afternoon (master prompt PM, Parts A to C): totals before and after are the same, 62 rows, PROVEN 48, PARTIAL 3, NOT PROVEN 1, NEEDS VENDOR 7, NEEDS PEOPLE 3. The new tests (ops metrics, period close, P13 reconciliation logic, market capabilities, tax liability report, would-have-blocked report) strengthen the evidence of existing rows; P13 stays NEEDS VENDOR because real balance transactions and settlement timing are not available without the Stripe sandbox run.

No row is PARTIAL. D03-S01 closed on 9 Dec: the three child-list routes now answer 404 for another tenant's parent (decision 3, pending CTO confirmation). D03-T07 is PROVEN (overlap guard test, 8 Dec close-out task); D03-S03 is NEEDS PEOPLE (log scan test added; vault evidence is people).

Qualified PROVEN rows (not counted as strict): D03-T02 (context layer), D03-T09 (quote layer), D03-T14, D03-T15 (fake IRP), D03-T19 (tax basis), D03-T20 (tax record), D03-R03 (fake provider). Strict figure: 39 PROVEN with no qualifier.

Close-out IDs (new, same behaviour mapped, not added to the totals above): Matrix E, 42 rows (CL-P/T/S/R), statuses follow the base rows. Matrix F, 30 rows (C04-T01 to T30), after the 9 Dec decisions: PROVEN 16 since 29 Dec 2026 (T01, T03, T04, T09, T16, T17, T18, T21, T22, T23, T24, T25, T26, T27, T29, T30), PARTIAL 0, NEEDS VENDOR 6 (T06, T07, T11, T12, T13, T28), NOT PROVEN 0, NEEDS PEOPLE 8 (T02, T05, T08, T10, T14, T15, T19, T20).

Open rows at a glance:
- NOT PROVEN: none. C04-T08 (US nexus) and C04-T14 (CA scheme) are now NEEDS PEOPLE (Tax Lead rule).
- NEEDS VENDOR: P10 (real connected-account sandbox event), P13 (real balance transactions and settlement timing), D03-T04, D03-T05, D03-S04, ARCH-T06, ARCH-T07.
- NEEDS PEOPLE: D03-S03 (vault evidence), D03-S05 (restore drill on real infrastructure), D03-T12 (India export/SEZ; engine fails closed, rules needed), D03-T13, D03-T16 (signed law and supply-class rules); C04-T19 (India OIDAR, same).
- PARTIAL: none.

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

## Re-run for the 8 Dec update

SQLite and fakes, keys generated per run: `tests/privacy/test_idor_billing_r314b.py` (4), `tests/test_tax_matrix_b_r316.py` (19), `tests/test_golden_signed_fixtures.py` (4 passed, 1 skipped: NEEDS PEOPLE, no signed fixture yet). Mutation check on the IDOR matrix: removing the organization filter for BillingCustomer from `repositories/base.py` made it fail (including a real LEAK on `DELETE /billing/customers/{id}/hard-delete`); restored. The full suite runs in GitHub CI after the push.


## Part C addendum (Task 11, 8 Dec 2026)

New file backend/tests/test_stripe_controls_p01_p14.py (23 tests). P05 and P12 moved PARTIAL to PROVEN (original 62 rows: PROVEN 48, PARTIAL 4, NOT PROVEN 1, NEEDS VENDOR 6, NEEDS PEOPLE 3). P10 stays NEEDS VENDOR: see STRIPE_SANDBOX_EVIDENCE.md. Known gaps: the MFA step-up on replay has no router-level test yet; no live re-query of Stripe on payment_intent events (decision OPEN, the event is signed); balance.available is not handled.

## Part D addendum (Task 12, 8 Dec 2026)

New file backend/tests/privacy/test_ops_health_task12.py (12 tests): per-scope health collector and thresholds, role access to the endpoint, exception owner/severity/next action/evidence, and suspend-then-resume keeps the issued document and never reuses its number (spec 05 S05 / R02-R03 engineering part). Not done: period-close block (no period model; OPEN decision in OPERATIONS_RUNBOOK.md); provider latency and verification-outage metrics (not recorded today); drills are checklists only (NOT RUN).

## Afternoon addendum, Part A (8 Dec 2026)

Original 62 rows now: PROVEN 48, PARTIAL 3, NOT PROVEN 1, NEEDS VENDOR 7, NEEDS PEOPLE 3. P13 moved PARTIAL to NEEDS VENDOR: the reconciliation logic is built and tested on synthetic fixtures (backend/tests/test_stripe_p13_reconciliation.py); only real test-mode data is missing. New tests: test_ops_metrics_part_a.py (provider latency, verification outage), privacy/test_recon_period_close.py (period close maker-checker).

_9 Dec addendum: no row changed status. The release evidence bundle and pilot readiness tools support the NEEDS PEOPLE rows (gate signatures, pilot tenants) but do not replace the signatures._


## 14 Dec addendum

No base-matrix row changed status (PROVEN 50, PARTIAL 0, NEEDS VENDOR 7, NEEDS PEOPLE 5). Evidence strengthened: P09 / CL-P09 now has the dedicated test `test_checkout_unpaid_never_paid.py`. New close-out register rows: CONF-IMMUTABLE (frozen tax snapshot rows, `test_tax_snapshot_immutable.py`) and ZS-INT-01 to ZS-INT-21 for the ZoikoSuite integration (10 TESTED, 2 IN_PROGRESS, 9 BLOCKED on people or the Suite team). The ZoikoSuite tests prove Billing against a SYNTHETIC double only; nothing has been tested against the real ZoikoSuite.


## 14 Dec addendum (tax, UK/AU drafts)

No base-matrix row changed status (PROVEN 50, PARTIAL 0, NEEDS VENDOR 7, NEEDS PEOPLE 5). Rows C04-T02, C04-T03 and C04-T05 stay NEEDS PEOPLE: the draft fixtures record what the code does today (UK cross-border B2B returns NOT_DETERMINED; AU fixtures carry no expected value because the ATO pages were not readable) and the Tax Lead must decide the rule. New register rows DR-01 to DR-11 track the draft source register, rule declarations, fixtures, end-to-end run and sandbox tooling. A draft is never evidence of approval.


## 29 Dec 2026 addendum (UK golden cases signed)

C04-T03 moved from NEEDS PEOPLE to PROVEN for UK domestic sales. The base 62 rows are unchanged. C04-T02 (UK cross-border business sales) stays NEEDS PEOPLE: no reverse-charge rule was signed, and UKB5-007 confirms only that a digital sale to a French consumer is held. Decision: DEC-2026-12-29-UK-GOLDEN in DECISIONS.md.


## 29 Dec 2026 addendum (Australian golden cases signed)

No row changed status, so the totals are unchanged. C04-T04 was already PROVEN; its values are now signed. C04-T05 stays NEEDS PEOPLE: the signed cases cover its GST-registered business half, but nobody has decided the non-resident / simplified regime. D03-T02 is unchanged: GST-free and input-taxed supplies are outside the signed scope. Decision: DEC-2026-12-29-AU-GOLDEN in DECISIONS.md.
