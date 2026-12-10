import { describe, expect, it } from "vitest";
import { actionLabel, groupActivity, jobDisplayName, jobStatus, sortJobs } from "./dashboardActivity";

const at = (min) => new Date(Date.UTC(2026, 11, 10, 12, 0) - min * 60000).toISOString().replace("Z", "");

describe("groupActivity", () => {
  it("folds the rows one trial upgrade writes into one readable event", () => {
    const orgUpgrade = [
      { id: 6, action: "subscription_plan_change_applied", entity_type: "CommercialSubscription", organization_id: 7, organization_name: "Acme", actor_email: "a@acme.test", created_at: at(37) },
      { id: 5, action: "subscription_trial_converted", entity_type: "commercial_subscription", organization_id: 7, organization_name: "Acme", actor_email: "a@acme.test", created_at: at(37) },
      { id: 4, action: "payment_allocated", entity_type: "platform_payment", organization_id: 7, created_at: at(37) },
      { id: 3, action: "payment_recorded", entity_type: "platform_payment", organization_id: 7, created_at: at(39) },
      { id: 2, action: "invoice_finalized", entity_type: "platform_invoice", organization_id: 7, actor_email: "a@acme.test", created_at: at(39) },
      { id: 1, action: "invoice_created", entity_type: "platform_invoice", organization_id: 7, actor_email: "a@acme.test", created_at: at(39) },
    ];
    const events = groupActivity(orgUpgrade);
    expect(events).toHaveLength(1);
    expect(events[0].title).toBe("Upgraded from trial to a paid plan");
    expect(events[0].organizationName).toBe("Acme");
    expect(events[0].organizationId).toBe(7);
    expect(events[0].actor).toBe("a@acme.test");
    expect(events[0].steps).toEqual(["Plan changed", "Payment applied to invoice", "Payment received", "Invoice issued", "Invoice created"]);
  });

  it("keeps different organizations and distant events apart, and drops exact duplicates", () => {
    const events = groupActivity([
      { id: 4, action: "invoice_finalized", entity_type: "platform_invoice", entity_id: 9, organization_id: 1, created_at: at(1) },
      { id: 3, action: "invoice_finalized", entity_type: "platform_invoice", entity_id: 9, organization_id: 1, created_at: at(1) },
      { id: 2, action: "invoice_finalized", entity_type: "platform_invoice", entity_id: 8, organization_id: 2, created_at: at(2) },
      { id: 1, action: "invoice_finalized", entity_type: "platform_invoice", entity_id: 7, organization_id: 2, created_at: at(90) },
    ]);
    expect(events).toHaveLength(3);
    expect(events[0].count).toBe(1);
    expect(events[0].steps).toEqual([]);
  });

  it("labels unknown actions in sentence case", () => {
    expect(actionLabel("some_new_thing")).toBe("Some new thing");
    expect(actionLabel("PAYMENT_RECORDED")).toBe("Payment received");
  });
});

describe("background job helpers", () => {
  it("strips internal prefixes and spec codes from job names", () => {
    expect(jobDisplayName({ display_name: "Commercial (Plane-1) Free-Trial Expiry Sweep" })).toBe("Free-Trial Expiry Sweep");
    expect(jobDisplayName({ display_name: "Email Outbox Crash-Recovery Sweep (B1)" })).toBe("Email Outbox Crash-Recovery Sweep");
    expect(jobDisplayName({ display_name: "Ledger Reconciliation (REC-01)" })).toBe("Ledger Reconciliation");
    expect(jobDisplayName({ display_name: "Stripe Webhook Inbox Worker (retries and dead-letter)" })).toBe("Stripe Webhook Inbox Worker");
  });

  it("describes status in plain words and sorts problems first", () => {
    const healthy = { job_name: "a", display_name: "A", freshness: "fresh", last_status: "success" };
    const stale = { job_name: "b", display_name: "B", freshness: "stale", last_status: "success" };
    const failing = { job_name: "c", display_name: "C", freshness: "fresh", last_status: "failed" };
    expect(jobStatus(healthy).label).toBe("Running normally");
    expect(jobStatus(stale).label).toBe("Not running on schedule");
    expect(jobStatus(failing).label).toBe("Last run failed");
    expect(sortJobs([healthy, stale, failing]).map((j) => j.job_name)).toEqual(["c", "b", "a"]);
  });
});
