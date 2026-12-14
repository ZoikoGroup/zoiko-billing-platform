import { describe, it, expect } from "vitest";
import { describeError, entityLabel, incidentTitle, isPast, relativeTime, truncateWords } from "./incidentText";

// The exact (server-truncated) text QA saw on the Stripe webhook incident.
const QA_RAW =
  "(psycopg.errors.UndefinedColumn) column stripe_events.next_attempt_at does not exist LINE 3: ...e_events.status IN ($2::VARCHAR, $...";

describe("describeError", () => {
  it("turns the QA undefined-column exception into a plain sentence and keeps the raw text", () => {
    const { summary, details } = describeError(QA_RAW);
    expect(summary).toBe(
      "The database is missing a column this job needs (stripe_events.next_attempt_at). A database update (migration) has not been applied on this server."
    );
    expect(summary).not.toMatch(/psycopg|LINE 3|VARCHAR/);
    expect(details).toBe(QA_RAW);
  });

  it("handles quoted columns with a relation and the colon-prefixed form", () => {
    const { summary } = describeError(
      'psycopg2.errors.UndefinedColumn: column "next_attempt_at" of relation "stripe_events" does not exist'
    );
    expect(summary).toContain("(stripe_events.next_attempt_at)");
  });

  it("maps a missing table", () => {
    const { summary } = describeError('(psycopg.errors.UndefinedTable) relation "commercial_usage" does not exist\n[SQL: SELECT 1]');
    expect(summary).toBe(
      "The database is missing a table this job needs (commercial_usage). A database update (migration) has not been applied on this server."
    );
  });

  it("maps connection failures to the system involved", () => {
    expect(
      describeError('(psycopg.OperationalError) connection failed: connection to server at "10.0.0.1", port 5432 failed: Connection refused').summary
    ).toBe("Couldn't connect to the database. It may be down or unreachable from this server.");
    expect(describeError("ConnectionRefusedError: [Errno 111] Connection refused (smtp.example.com:587)").summary).toBe(
      "Couldn't connect to the email server. It may be down or unreachable from this server."
    );
  });

  it("maps timeouts and integrity errors", () => {
    expect(describeError("httpx.ReadTimeout: The read operation timed out calling Stripe").summary).toMatch(/^A request to Stripe took too long and timed out/);
    expect(describeError('(psycopg.errors.UniqueViolation) duplicate key value violates unique constraint "uq_x"').summary).toBe(
      "A record could not be saved because an identical one already exists."
    );
    expect(describeError("(sqlalchemy.exc.IntegrityError) something odd").summary).toMatch(/breaks one of the database's data rules/);
  });

  it("strips the class prefix and SQL noise from unknown errors", () => {
    const { summary, details } = describeError(
      "(psycopg.errors.SomethingNew) value out of range for type integer [SQL: UPDATE x SET y = 1] (Background on this error at: https://sqlalche.me/e/20/9h9h)"
    );
    expect(summary).toBe("Value out of range for type integer.");
    expect(details).toContain("[SQL:");
  });

  it("leaves a plain-language description alone, with no technical details", () => {
    expect(describeError("Queue depth rising")).toEqual({ summary: "Queue depth rising", details: null });
    expect(describeError(null)).toEqual({ summary: "", details: null });
  });

  it("never cuts a long message mid-word without an ellipsis", () => {
    const long = `RuntimeError: ${"reconciliation mismatch detected ".repeat(20)}`;
    const { summary, details } = describeError(long);
    expect(summary.length).toBeLessThanOrEqual(222);
    expect(summary.endsWith("…")).toBe(true);
    expect(summary).toMatch(/\b(reconciliation|mismatch|detected)…$/);
    expect(details).toBe(long.trim());
  });
});

describe("truncateWords", () => {
  it("keeps short text and cuts long text on a word boundary", () => {
    expect(truncateWords("short", 10)).toBe("short");
    expect(truncateWords("alpha beta gamma delta", 12)).toBe("alpha beta…");
  });
});

describe("incidentTitle", () => {
  it("removes implementation tags and reads as a sentence", () => {
    expect(incidentTitle("Stripe Webhook Inbox Worker (retries and dead-letter) failing")).toBe("Stripe Webhook Inbox Worker is failing");
    expect(incidentTitle("Commercial (Plane-1) Free-Trial Expiry Sweep (REC-04) failing")).toBe("Free-Trial Expiry Sweep is failing");
    expect(incidentTitle("Stripe webhook backlog")).toBe("Stripe webhook backlog");
  });
});

describe("entityLabel", () => {
  it("uses the names admins see elsewhere", () => {
    expect(entityLabel("CommercialSubscription", 32)).toBe("Subscription #32");
    expect(entityLabel("CommercialPlan", 1)).toBe("Plan #1");
    expect(entityLabel("CommercialOverride", 4)).toBe("Feature override #4");
    expect(entityLabel("CommercialEvaluationProgram", 2)).toBe("Trial program #2");
    expect(entityLabel("User", 9)).toBe("User #9");
    expect(entityLabel("CommercialTaxProfile", null)).toBe("Tax profile");
    expect(entityLabel("payment_method", 3)).toBe("Payment method #3");
  });
});

describe("relativeTime / isPast", () => {
  const now = Date.parse("2026-12-10T12:00:00Z");
  it("treats naive server timestamps as UTC", () => {
    expect(relativeTime("2026-12-10T11:55:00", now)).toBe("5 min ago");
    expect(relativeTime("2026-12-10T09:00:00Z", now)).toBe("3h ago");
    expect(relativeTime("2026-12-12T12:00:00Z", now)).toBe("in 2d");
    expect(relativeTime(null, now)).toBeNull();
    expect(isPast("2026-12-10T11:00:00", now)).toBe(true);
    expect(isPast("2026-12-10T13:00:00", now)).toBe(false);
  });
});
