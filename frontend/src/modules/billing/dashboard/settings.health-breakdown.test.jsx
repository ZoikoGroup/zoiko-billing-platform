import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, within, waitFor, cleanup } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

// System Health: Healthy / Warning / Failed, and the readiness score explained
// section by section with actionable findings that jump to the field to fix.

const m = vi.hoisted(() => ({ health: vi.fn() }));
vi.mock("../../../service/billingService", () => ({
  settingsApi: {
    getConfig: () => Promise.resolve({ company_name: "Acme" }), updateConfig: () => Promise.resolve({}),
    get: () => Promise.resolve({}), update: () => Promise.resolve({}),
    getExchangeRates: () => Promise.resolve(null), refreshExchangeRates: () => Promise.resolve(null),
    validateConfig: () => Promise.resolve({}), getHealth: (...a) => m.health(...a),
    listEmailTemplates: () => Promise.resolve([]), getNumberingDiagnostics: () => Promise.resolve([]),
    getTaxDiagnostics: () => Promise.resolve([]), getExchangeRateDiagnostics: () => Promise.resolve({}),
    testSmtp: () => Promise.resolve({}), previewEmailTemplate: () => Promise.resolve({}), validateFull: () => Promise.resolve({}),
  },
}));
vi.mock("../../../components/HRPage", () => ({ default: ({ title, children }) => <div><h1>{title}</h1>{children}</div> }));
vi.mock("../utils/TerminologyContext", () => ({ useTerminology: () => ({ singular: "Customer", plural: "Customers" }) }));
if (typeof HTMLElement !== "undefined") {
  HTMLElement.prototype.scrollIntoView = HTMLElement.prototype.scrollIntoView || function noop() {};
  HTMLElement.prototype.scrollTo = HTMLElement.prototype.scrollTo || function noop() {};
}

import BillingSettingsPage from "./settings";

const HEALTH = {
  overall_status: "degraded", readiness_score: 87, checked_at: "2026-12-01T10:00:00Z",
  components: [
    { name: "database", status: "healthy", message: "Database reachable" },
    { name: "smtp_configuration", status: "degraded", message: "SMTP incomplete: host not configured" },
    { name: "configuration_readiness", status: "healthy", message: "Readiness score: 87/100. To improve: GSTIN is required for Indian businesses.",
      details: {
        score: 87, thresholds: "Healthy 80-100, Warning 40-79, Failed below 40",
        breakdown: {
          base_score: 90, final_score: 87,
          error_penalty: { count: 0, points: 0 }, warning_penalty: { count: 3, points: 3 },
          sections: [
            { section: "company_profile", label: "Company profile", weight: 20, score: 100, points: 20, points_lost: 0, status: "healthy" },
            { section: "registration", label: "Tax registration", weight: 10, score: 0, points: 0, points_lost: 10, status: "down" },
          ],
        },
        issues: [{ field: "gst_number", code: "MISSING_GSTIN", message: "GSTIN is required for Indian businesses.", fix: "Enter your 15-character GSTIN on the General tab.", tab: "general" }],
      } },
  ],
};

beforeEach(() => { vi.clearAllMocks(); m.health.mockResolvedValue(HEALTH); });
afterEach(() => cleanup());

const openHealth = async () => {
  render(<MemoryRouter><BillingSettingsPage /></MemoryRouter>);
  fireEvent.click(await screen.findByRole("tab", { name: /administration/i }));
  fireEvent.click((await screen.findAllByRole("button", { name: /refresh/i }))[0]);
  return screen.findByTestId("readiness-breakdown");
};

describe("System Health breakdown", () => {
  it("itemises the score: each section's weight, score, points and points lost, and the arithmetic", async () => {
    const panel = await openHealth();
    const reg = within(panel).getByTestId("readiness-section-registration");
    expect(within(reg).getByText("Tax registration")).toBeInTheDocument();
    expect(within(reg).getByText("-10")).toBeInTheDocument();                       // the points this section costs
    expect(within(panel).getByText("Company profile")).toBeInTheDocument();
    expect(panel).toHaveTextContent("Base 90 − errors 0 (0) − warnings 3 (3) = 87");
    expect(panel).toHaveTextContent("Healthy 80-100, Warning 40-79, Failed below 40");
  });

  it("uses Healthy / Warning / Failed labels", async () => {
    const panel = await openHealth();
    expect(within(panel.closest("[data-settings-card]")).getAllByText("Healthy").length).toBeGreaterThan(0);
    expect(within(panel.closest("[data-settings-card]")).getAllByText("Warning").length).toBeGreaterThan(0);
    expect(within(panel).getByText("Failed")).toBeInTheDocument();                  // the 0-scored section
    expect(screen.queryByText("Critical")).toBeNull();
  });

  it("lists actionable findings; Fix jumps to the field's tab", async () => {
    const panel = await openHealth();
    const list = within(panel).getByTestId("readiness-issues");
    expect(within(list).getByText("GSTIN is required for Indian businesses.")).toBeInTheDocument();
    expect(within(list).getByText(/Enter your 15-character GSTIN/)).toBeInTheDocument();
    fireEvent.click(within(list).getByRole("button", { name: "Fix gst_number" }));
    await waitFor(() => expect(screen.getByRole("tab", { name: /general/i })).toHaveAttribute("aria-selected", "true"));
  });
});
