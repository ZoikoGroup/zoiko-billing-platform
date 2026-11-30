import { describe, it, expect } from "vitest";
import { extractArray } from "./billing-helpers";

// Canonical aging payload from GET /collections/aging (backend
// services/metrics.py). The old helper only understood "0_30".."91_plus"
// keys, which had no Current bucket, so sent-but-not-yet-due invoices
// vanished from the Outstanding Aging chart.

const payload = {
  current: { count: 1, total: 2400 },
  "1_30": { count: 0, total: 0 },
  "31_60": { count: 1, total: 1770 },
  "61_90": { count: 0, total: 0 },
  "91_plus": { count: 0, total: 0 },
  total_outstanding: 4170,
  overdue_total: 1770,
  buckets: [
    { key: "current", bucket: "Current", name: "Current", count: 1, amount: 2400, total_amount: 2400 },
    { key: "1_30", bucket: "1-30 days", name: "1-30 days", count: 0, amount: 0, total_amount: 0 },
    { key: "31_60", bucket: "31-60 days", name: "31-60 days", count: 1, amount: 1770, total_amount: 1770 },
    { key: "61_90", bucket: "61-90 days", name: "61-90 days", count: 0, amount: 0, total_amount: 0 },
    { key: "91_plus", bucket: "91+ days", name: "91+ days", count: 0, amount: 0, total_amount: 0 },
  ],
};

describe("extractArray with the canonical aging payload", () => {
  it("returns the ordered buckets, Current first", () => {
    const rows = extractArray(payload);
    expect(rows.map((r) => r.key)).toEqual(["current", "1_30", "31_60", "61_90", "91_plus"]);
    expect(rows[0].amount).toBe(2400);
  });

  it("buckets sum to the outstanding total", () => {
    const rows = extractArray(payload);
    expect(rows.reduce((s, r) => s + r.amount, 0)).toBe(payload.total_outstanding);
  });
});
