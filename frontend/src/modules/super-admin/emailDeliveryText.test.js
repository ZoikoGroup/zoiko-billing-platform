import { describe, expect, it } from "vitest";
import { describeEmail, explainFailure, parseServerDate } from "./emailDeliveryText";

describe("explainFailure", () => {
  it("turns a raw SMTP 535 into a login problem with a next step", () => {
    const ex = explainFailure({ status: "FAILED", error_message: "(535, b'5.7.8 Username and Password not accepted. authentication rejected')" });
    expect(ex.cause).toBe("Email server rejected our login");
    expect(ex.fix).toMatch(/SMTP settings/);
  });

  it("explains suppressions in words", () => {
    expect(explainFailure({ status: "SUPPRESSED", suppression_reason: "hard_bounce" }).cause).toBe("Address bounced before");
    expect(explainFailure({ status: "SUPPRESSED", suppression_reason: "weird_reason" }).cause).toBe("Blocked: weird reason");
  });

  it("tells a refused sender from a missing recipient (a 550 is not always the recipient)", () => {
    const sender = explainFailure({ status: "FAILED", error_message: "sender refused: SMTP 550 5.7.60 SMTP; Client does not have permissions to send as this sender" });
    expect(sender.key).toBe("sender_refused");
    const rcpt = explainFailure({ status: "FAILED", error_message: "recipient refused: SMTP 550 5.1.10 RESOLVER.ADR.RecipientNotFound; Recipient not found" });
    expect(rcpt.cause).toBe("Recipient address doesn't exist");
    const content = explainFailure({ status: "FAILED", error_message: "message refused: SMTP 550 5.7.1 Message rejected" });
    expect(content.key).toBe("smtp_refused");
    expect(explainFailure({ status: "FAILED", error_message: "SMTP 550" }).key).toBe("smtp_refused");
  });

  it("falls back without inventing a cause", () => {
    expect(explainFailure({ status: "FAILED", error_message: "kaboom" }).cause).toBe("Sending failed");
  });
});

describe("describeEmail", () => {
  it("prefers the registered template name over codes", () => {
    expect(describeEmail({ event_name: "email.zb-onb-001", template_id: "ZB-ONB-001", template_label: "Product welcome" })).toBe("Product welcome");
    expect(describeEmail({ event_name: "platform.smtp_test", template_id: "ZB-GEN-000", template_label: "Generic fallback notification template" })).toBe("SMTP test email");
    expect(describeEmail({ event_name: "reconciliation.run_completed", template_id: "ZB-PAY-022" })).toBe("Reconciliation run completed");
  });
});

describe("parseServerDate", () => {
  it("reads zone-less timestamps as UTC", () => {
    expect(parseServerDate("2026-12-09T09:49:00").toISOString()).toBe("2026-12-09T09:49:00.000Z");
  });
});
