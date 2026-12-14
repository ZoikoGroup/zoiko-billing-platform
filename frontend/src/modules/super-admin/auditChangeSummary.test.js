import { describe, it, expect } from "vitest";
import { summarizeAuditChange, humanizeField, metadataRows } from "./auditChangeSummary";

const base = { id: 1, action: "update", entity_type: "X", old_values: null, new_values: null, metadata: null, reason: null };

describe("summarizeAuditChange", () => {
  it("lists changed fields for a mutation, humanized and without id suffixes", () => {
    const s = summarizeAuditChange({
      ...base,
      entity_type: "CommercialSubscription",
      old_values: { status: "active", plan_id: 1, replaced_by_subscription_id: null, note: "x" },
      new_values: { status: "replaced", plan_id: 2, replaced_by_subscription_id: 9, note: "x" },
    });
    expect(s.kind).toBe("fields");
    expect(s.text).toBe("Status, Plan, Replaced by subscription");
  });

  it("summarises an acknowledged attention item that has no old/new values", () => {
    const s = summarizeAuditChange({ ...base, action: "attention_acknowledged", entity_type: "AttentionItem" });
    expect(s.text).toBe("Status: Open → Acknowledged");
  });

  it("summarises a transition from its metadata", () => {
    const s = summarizeAuditChange({
      ...base,
      action: "attention_transitioned",
      metadata: { to_status: "monitoring", resolution_code: null },
    });
    expect(s.text).toBe("Status → Monitoring");
  });

  it("reads from/to status pairs", () => {
    const s = summarizeAuditChange({
      ...base,
      action: "attention_transitioned",
      metadata: { from_status: "open", to_status: "acknowledged" },
    });
    expect(s.text).toBe("Status: Open → Acknowledged");
  });

  it("says an auto-resolve was auto-cleared, without repeating the status", () => {
    expect(
      summarizeAuditChange({ ...base, action: "attention_resolved", metadata: { resolution_code: "auto_cleared" } }).text
    ).toBe("Resolved (auto cleared)");
    expect(
      summarizeAuditChange({
        ...base,
        action: "attention_resolved",
        metadata: { to_status: "resolved", resolution_code: "fixed_upstream" },
      }).text
    ).toBe("Resolved (fixed upstream)");
  });

  it("names the assignee by email when it can be resolved, never by raw id", () => {
    const log = { ...base, action: "attention_assigned", metadata: { owner_user_id: 12 } };
    expect(summarizeAuditChange(log, { resolveUser: (id) => (id === 12 ? "ops@example.com" : null) }).text).toBe(
      "Assigned to ops@example.com"
    );
    const unresolved = summarizeAuditChange(log).text;
    expect(unresolved).toBe("Assigned to another operator");
    expect(unresolved).not.toMatch(/12/);
  });

  it("labels an escalation as a severity change and keeps the reason", () => {
    const s = summarizeAuditChange({
      ...base,
      action: "attention_escalated",
      metadata: { from: "P2", to: "P1" },
      reason: "customer impact",
    });
    expect(s.text).toBe("Severity: P2 → P1 · Reason: customer impact");
  });

  it("falls back to readable metadata and hides internal ids / hashes", () => {
    const s = summarizeAuditChange({
      ...base,
      action: "something_else",
      metadata: { approval_request_id: 5, bundle_sha256: "abc", plane: "TENANT", field: "invitation_resent", source: "org_admin" },
    });
    expect(s.text).toBe("Field: Invitation resent · Source: Org admin");
  });

  it("uses the reason alone when that is all there is", () => {
    expect(summarizeAuditChange({ ...base, action: "x", reason: "manual correction" }).text).toBe("Reason: manual correction");
  });

  it("returns null only when the record carries nothing", () => {
    expect(summarizeAuditChange({ ...base, action: "unknown_event" })).toBeNull();
    expect(summarizeAuditChange({ ...base, action: "unknown_event", old_values: { a: 1 }, new_values: { a: 1 } })).toBeNull();
  });
});

describe("humanizeField / metadataRows", () => {
  it("turns snake_case keys into sentence case", () => {
    expect(humanizeField("plan_name")).toBe("Plan name");
    expect(humanizeField("occurrence_count")).toBe("Occurrence count");
    expect(humanizeField("owner_user_id")).toBe("Owner");
  });

  it("builds readable drawer rows from metadata", () => {
    expect(metadataRows({ to_status: "monitoring", resolution_code: null, minutes: 30 })).toEqual([
      { key: "to_status", label: "New status", value: "Monitoring" },
      { key: "minutes", label: "Minutes", value: "30" },
    ]);
  });
});
