// Plain-English presentation for the Platform Overview's "Recent activity"
// and "Background jobs" panels. Kept free of React so it can be unit-tested.

// ── Recent activity ───────────────────────────────────────────────────────────

// What a Super Admin would call each audit action. Anything not listed falls
// back to a sentence-cased version of the raw action.
const ACTION_LABELS = {
  invoice_created: "Invoice created",
  invoice_finalized: "Invoice issued",
  invoice_voided: "Invoice voided",
  invoice_sent: "Invoice sent",
  payment_recorded: "Payment received",
  payment_allocated: "Payment applied to invoice",
  payment_deallocated: "Payment unapplied",
  credit_note_created: "Credit note created",
  credit_note_approved: "Credit note approved",
  credit_note_issued: "Credit note issued",
  credit_note_voided: "Credit note voided",
  refund_created: "Refund requested",
  refund_approved: "Refund approved",
  refund_completed: "Refund completed",
  refund_rejected: "Refund rejected",
  quote_created: "Quote created",
  quote_sent: "Quote sent",
  quote_accepted: "Quote accepted",
  quote_rejected: "Quote rejected",
  quote_expired: "Quote expired",
  quote_converted: "Quote converted",
  subscription_trial_converted: "Upgraded from trial to a paid plan",
  subscription_plan_change_applied: "Plan changed",
  subscription_plan_change_scheduled: "Plan change scheduled",
  subscription_plan_change_blocked: "Plan change blocked",
  subscription_plan_change_reversed: "Plan change reversed",
  entitlement_override_submitted: "Feature override requested",
  entitlement_override_approved: "Feature override approved",
  entitlement_override_rejected: "Feature override rejected",
  entitlement_override_revoked: "Feature override revoked",
  entitlement_blocked: "Feature limit reached",
  entitlement_soft_limit_breached: "Feature soft limit exceeded",
  lifecycle_transition: "Account status changed",
  attention_opened: "Alert raised",
  attention_reopened: "Alert reopened",
  attention_acknowledged: "Alert acknowledged",
  attention_assigned: "Alert assigned",
  attention_transitioned: "Alert status updated",
  attention_resolved: "Alert resolved",
  attention_suppressed: "Alert snoozed",
  attention_escalated: "Alert escalated",
  privileged_access_requested: "Support access requested",
  privileged_access_granted: "Support access granted",
  privileged_access_approved: "Support access approved",
  privileged_access_denied: "Support access denied",
  privileged_access_revoked: "Support access revoked",
  privileged_access_expired: "Support access expired",
  privileged_access_exited: "Support session ended",
  break_glass_opened: "Emergency access opened",
  break_glass_reviewed: "Emergency access reviewed",
  mfa_enrolled: "Two-factor sign-in set up",
  mfa_enabled: "Two-factor sign-in turned on",
  mfa_disabled: "Two-factor sign-in turned off",
  mfa_admin_reset: "Two-factor sign-in reset by an admin",
  webhook_replayed: "Webhook replayed",
  audit_chain_verified: "Audit trail verified",
  create: "Created",
  update: "Updated",
  delete: "Deleted",
  submit: "Submitted for approval",
  publish: "Published",
  reject: "Rejected",
};

// Purely mechanical steps that always accompany a more meaningful event in
// the same burst (an invoice is created, then issued; a payment is recorded,
// then applied). Lower rank = more meaningful, so it becomes the headline.
const HEADLINE_RANK = {
  subscription_trial_converted: 1,
  subscription_plan_change_applied: 2,
  subscription_plan_change_scheduled: 3,
  refund_completed: 4,
  payment_recorded: 5,
  invoice_finalized: 6,
  credit_note_issued: 7,
  quote_accepted: 8,
  invoice_created: 20,
  payment_allocated: 21,
};

// Events from the same organization (or, without one, the same actor) that
// land within this window of each other are one business action.
export const ACTIVITY_GROUP_WINDOW_MS = 5 * 60 * 1000;

const toUtcMs = (value) => {
  if (!value) return 0;
  const s = String(value);
  const iso = s.includes("T") && !/([zZ]|[+-]\d{2}:?\d{2})$/.test(s) ? `${s}Z` : s;
  const t = new Date(iso).getTime();
  return Number.isNaN(t) ? 0 : t;
};

const sentenceCase = (raw) => {
  const text = String(raw || "").toLowerCase().replace(/_/g, " ").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : "Activity";
};

export const actionLabel = (action) => ACTION_LABELS[String(action || "").toLowerCase()] || sentenceCase(action);

const rankOf = (action) => HEADLINE_RANK[String(action || "").toLowerCase()] ?? 10;

/**
 * Collapse an audit feed (newest first) into readable events: the several
 * rows one customer action writes (invoice created + issued + payment
 * recorded + applied + trial converted + plan changed) become one entry whose
 * headline is the most meaningful step. Exact duplicates are dropped.
 */
export function groupActivity(logs, windowMs = ACTIVITY_GROUP_WINDOW_MS) {
  const groups = [];
  for (const log of logs || []) {
    if (!log) continue;
    const scope = log.organization_id != null ? `org:${log.organization_id}` : `actor:${log.actor_email || log.actor_id || "system"}`;
    const at = toUtcMs(log.created_at);
    const last = groups[groups.length - 1];
    if (last && last.scope === scope && Math.abs(last.oldestAt - at) <= windowMs) {
      last.logs.push(log);
      last.oldestAt = at;
      continue;
    }
    groups.push({ scope, logs: [log], newestAt: at, oldestAt: at });
  }

  return groups.map((g) => {
    const seen = new Set();
    const unique = g.logs.filter((l) => {
      const key = `${String(l.action).toLowerCase()}|${l.entity_type}|${l.entity_id ?? ""}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    const headline = [...unique].sort((a, b) => rankOf(a.action) - rankOf(b.action))[0];
    const headlineLabel = actionLabel(headline.action);
    const steps = [];
    for (const l of unique) {
      if (l === headline) continue;
      const label = actionLabel(l.action);
      if (label !== headlineLabel && !steps.includes(label)) steps.push(label);
    }
    const actor = unique.find((l) => l.actor_email)?.actor_email || null;
    return {
      id: `${g.scope}:${headline.id}`,
      title: headlineLabel,
      steps,
      organizationId: headline.organization_id ?? null,
      organizationName: unique.find((l) => l.organization_name)?.organization_name || null,
      actor,
      createdAt: unique[0].created_at,
      count: unique.length,
    };
  });
}

// ── Background jobs ──────────────────────────────────────────────────────────

// One line on what each scheduled job does, keyed by the scheduler's job id.
const JOB_DESCRIPTIONS = {
  webhook_inbox_job: "Processes payment updates sent by Stripe and retries any that failed.",
  recurring_billing_job: "Creates invoices for tenants' recurring customer subscriptions.",
  exchange_rate_refresh_job: "Keeps currency exchange rates up to date.",
  overdue_invoice_job: "Marks unpaid invoices as overdue once their due date passes.",
  quote_expiry_reminder_job: "Reminds customers before their quotes expire.",
  dunning_process_job: "Sends payment reminders for unpaid customer invoices.",
  escalation_to_collections_job: "Moves long-unpaid invoices into collections.",
  promise_to_pay_check_job: "Checks whether promised payments arrived on time.",
  commercial_dunning_job: "Retries failed Zoiko plan payments and notifies the organization.",
  commercial_recurring_invoice_job: "Bills organizations for their Zoiko plan each period.",
  commercial_renewal_reminder_job: "Sends plan renewal reminders and takes automatic payments.",
  commercial_trial_expiry_job: "Ends free trials that have reached their end date.",
  commercial_recovery_window_expiry_job: "Suspends accounts whose post-trial grace period ran out.",
  scheduled_plan_change_job: "Applies plan upgrades and downgrades scheduled for today.",
  financial_consistency_job: "Checks that invoices, payments and ledgers agree.",
  tax_source_monitor_job: "Watches official tax sources for rate changes.",
  tax_retro_analysis_job: "Assesses the impact of backdated tax changes.",
  tax_activation_job: "Switches on tax rules on their effective date.",
  tax_anomaly_job: "Flags unusual tax amounts on issued invoices.",
  tax_shadow_job: "Double-checks tax calculations against the new engine.",
  tax_monitoring_job: "Raises alerts when tax metrics look wrong.",
  reconciliation_job: "Matches recorded payments against Stripe.",
  invoice_reminder_job: "Reminds customers shortly before an invoice is due.",
  commercial_trial_warning_job: "Warns organizations that their trial ends soon.",
  email_queue_recovery_job: "Resends emails that were interrupted mid-send.",
  email_smtp_health_job: "Checks that the email server is accepting mail.",
  attention_maintenance_job: "Re-opens snoozed alerts and closes alerts that no longer apply.",
  support_access_expiry_job: "Ends support-access sessions when their time is up.",
  tax_review_sweep_job: "Flags tax evidence that is due for review.",
  security_detection_job: "Looks for suspicious sign-in and access patterns.",
  notification_retention_job: "Deletes old in-app notifications.",
};

/** "Commercial (Plane-1) Free-Trial Expiry Sweep" → "Free-Trial Expiry Sweep". */
export function jobDisplayName(stage) {
  const raw = stage?.display_name || stage?.job_name || "Background job";
  return raw
    .replace(/^Commercial \(Plane-1\)\s*/i, "")
    .replace(/\s*\((?:[A-Z]{1,4}-?\d+[^)]*|ZB-[^)]*|REC-\d+|AUD-[^)]*|B\d|A\d)\)\s*$/i, "")
    .replace(/\s+\(retries and dead-letter\)$/i, "")
    .trim();
}

export const jobDescription = (stage) => JOB_DESCRIPTIONS[stage?.job_name] || "Runs automatically on a schedule.";

/**
 * One status per job, in words a non-engineer understands.
 *  failing     — its most recent run, or a run in the last 24h, failed
 *  not_running — it hasn't run as often as it should (stale / never)
 *  healthy     — running on schedule with no failures
 */
export function jobStatus(stage) {
  const failures = stage?.failure_count_24h || 0;
  if (stage?.last_status === "failed") return { key: "failing", label: "Last run failed" };
  if (stage?.freshness === "stale" || stage?.freshness === "unknown") return { key: "not_running", label: "Not running on schedule" };
  if (failures > 0) return { key: "failing", label: `${failures} failed run${failures === 1 ? "" : "s"} today` };
  return { key: "healthy", label: "Running normally" };
}

const STATUS_ORDER = { failing: 0, not_running: 1, healthy: 2 };

/** Problems first, so the panel leads with what needs looking at. */
export function sortJobs(stages) {
  return [...(stages || [])].sort(
    (a, b) => STATUS_ORDER[jobStatus(a).key] - STATUS_ORDER[jobStatus(b).key] || jobDisplayName(a).localeCompare(jobDisplayName(b))
  );
}
