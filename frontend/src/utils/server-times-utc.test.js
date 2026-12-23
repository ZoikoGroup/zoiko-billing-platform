import { describe, it, expect } from "vitest";
import { parseInstant } from "./billing-helpers";
import { formatDateTime as superAdminDateTime } from "../modules/super-admin/constants";
import { formatDateTime as taxDateTime } from "../modules/tax-control-center/shared";
import { formatLastUpdated } from "../components/billing-shared";
import { ageText, fullDate } from "../modules/approvals/approvalsUi";
import { formatChatTimestamp } from "../modules/ai-assistant/AssistantPanel";
import { isExpired } from "../modules/ai-assistant/PreviewCard";
import { formatDiagDate, freshnessNote } from "../modules/billing/dashboard/settings";
import { formatUpdatedAgo } from "../modules/billing/dashboard/dashboard";
import { timeLabel } from "../modules/organization-admin/DashboardPage";
import { shortTime } from "../modules/super-admin/lenses/TriageLens";
import { formatExpiry } from "../modules/super-admin/OverridesPage";
import { formatPlainDate } from "../modules/super-admin/PlanEntitlementsPage";
import { formatTrialRemaining } from "../modules/super-admin/constants";
import { resolutionState } from "../modules/tax-governance/EvidenceScreens";
import { goLiveProblem } from "../modules/tax-governance/ProviderScreens";
import { parseServerDateTime } from "../modules/super-admin/Plane1BillingPage";

// The server sends instants as naive UTC ("2026-12-23T06:54:00"). Every page must read them as UTC (BUG-4, extended 23 Dec 2026):
// the output for the zone-less string equals the output for the same instant written with "Z", in whatever zone the browser is.
const NAIVE = "2026-12-23T06:54:00", ZULU = "2026-12-23T06:54:00Z";

describe("one shared reader of server times", () => {
  it("parseInstant reads a zone-less date-time as UTC and leaves other forms alone", () => {
    expect(parseInstant(NAIVE).toISOString()).toBe("2026-12-23T06:54:00.000Z");
    expect(parseInstant("2026-12-23 06:54:00.123456").toISOString()).toBe("2026-12-23T06:54:00.123Z");
    expect(parseInstant("2026-12-23T12:24:00+05:30").toISOString()).toBe("2026-12-23T06:54:00.000Z");
    expect(parseInstant("")).toBeNull();
    expect(parseInstant("not a date")).toBeNull();
  });

  it("Super Admin pages (audit logs, notifications lists, etc.) use it", () => {
    expect(superAdminDateTime(NAIVE)).toBe(superAdminDateTime(ZULU));
    expect(superAdminDateTime("")).toBe("—");
    expect(superAdminDateTime("junk")).toBe("—");
  });

  it("Tax Control Center and tax screens use it", () => {
    expect(taxDateTime(NAIVE)).toBe(taxDateTime(ZULU));
    expect(taxDateTime("junk")).toBe("junk");
  });

  it("'Last updated' times use it", () => {
    expect(formatLastUpdated(NAIVE)).toBe(formatLastUpdated(ZULU));
  });

  it("Approvals use it (age and full date)", () => {
    expect(fullDate(NAIVE)).toBe(fullDate(ZULU));
    expect(ageText(NAIVE, Date.parse("2026-12-23T08:54:00Z"))).toBe("2h ago");
  });

  it("AI assistant panel and preview card use it", () => {
    expect(formatChatTimestamp(NAIVE).toISOString()).toBe("2026-12-23T06:54:00.000Z");
    expect(formatChatTimestamp("junk")).toBeNull();
    const past = "2000-01-01T00:00:00", future = "2999-01-01T00:00:00";
    expect(isExpired(past)).toBe(true);
    expect(isExpired(future)).toBe(false);
    expect(isExpired("")).toBe(false);
  });

  it("dashboard settings diagnostics use it", () => {
    expect(formatDiagDate(NAIVE)).toBe(formatDiagDate(ZULU));
    expect(formatDiagDate("junk")).toBe("—");
    const now = Date.parse("2026-12-23T07:04:00Z");
    expect(freshnessNote({ checked_at: NAIVE }, now)).toBe("checked 10 min ago");   // not shifted by the viewer's offset
    expect(freshnessNote({ checked_at: ZULU }, now)).toBe("checked 10 min ago");
  });

  it("billing dashboard 'Updated ... ago' uses it", () => {
    expect(formatUpdatedAgo(NAIVE)).toBe(formatUpdatedAgo(ZULU));
    expect(formatUpdatedAgo(new Date(Date.now() - 5 * 60000).toISOString().replace("Z", ""))).toBe("Updated 5 minutes ago");
  });

  it("org-admin dashboard timeLabel uses it", () => {
    expect(timeLabel(NAIVE)).toBe(timeLabel(ZULU));
    expect(timeLabel(null)).toBe("");
  });

  it("Super Admin triage, Overrides, Plan entitlements and Plane 1 billing use it", () => {
    expect(shortTime(NAIVE)).toBe(shortTime(ZULU));
    expect(shortTime("")).toBe("—");
    expect(formatExpiry(NAIVE)).toBe(formatExpiry(ZULU));
    expect(formatExpiry("junk")).toBe("—");
    expect(formatPlainDate(NAIVE)).toBe(formatPlainDate(ZULU));
    expect(formatPlainDate("2026-01-01")).toMatch(/Jan 1, 2026/);          // a plain date stays a calendar date
    expect(parseServerDateTime(NAIVE).toISOString()).toBe("2026-12-23T06:54:00.000Z");
    expect(parseServerDateTime(" 2026-12-23 06:54:00").toISOString()).toBe("2026-12-23T06:54:00.000Z");
    expect(parseServerDateTime("junk")).toBeNull();
  });

  it("trial countdown, tax evidence staleness and provider go-live read server times as UTC", () => {
    const naive = (ms) => new Date(Date.now() + ms).toISOString().replace("Z", "");     // what the API sends: UTC, no zone
    expect(formatTrialRemaining(naive(3 * 86400000 + 3600000), "trialing").label).toMatch(/^3d \d+h left$/);   // not shifted by the viewer's offset
    expect(formatTrialRemaining(naive(-60000), "trialing").label).toBe("Trial expired");
    expect(formatTrialRemaining("junk", "trialing").label).toBe("Trial active");
    const now = new Date();
    expect(resolutionState({ status: "RESOLVED", valid_until: naive(-60000) }, now)).toBe("STALE");
    expect(resolutionState({ status: "RESOLVED", valid_until: naive(3600000) }, now)).toBe("RESOLVED");
    const conn = (checked, rotated) => ({ status: "APPROVED", credentials: { present: true, last_rotated_at: rotated }, health: { ok: true, checked_at: checked } });
    expect(goLiveProblem(conn("2026-12-23T07:00:00", "2026-12-23T06:00:00"))).toBeNull();      // tested after the rotation
    expect(goLiveProblem(conn("2026-12-23T05:00:00", "2026-12-23T06:00:00"))).toMatch(/Test connection/);
  });
});
