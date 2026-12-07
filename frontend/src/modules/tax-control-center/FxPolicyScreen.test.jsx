import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, cleanup } from "@testing-library/react";

const { svc, current } = vi.hoisted(() => ({
  current: { role: "tax_publisher" },
  svc: Object.fromEntries(["listFxPolicies", "getFxStatus", "listFxRates", "approveFxPolicy", "retireFxPolicy"].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => ({ platform_role: current.role }) }));
vi.mock("./taxComplianceService", () => Object.fromEntries(Object.keys(svc).map((k) => [k, (...a) => svc[k](...a)])));

import FxPolicyScreen from "./FxPolicyScreen";

const POLICY = { id: 1, country_code: "CA", from_currency: "USD", to_currency: "CAD", source_name: "Fixture feed", date_rule: "TAX_POINT_DATE", fallback_days: 0, status: "DRAFT" };

beforeEach(() => {
  cleanup();
  Object.values(svc).forEach((f) => f.mockReset());
  svc.listFxPolicies.mockResolvedValue({ items: [POLICY] });
  svc.getFxStatus.mockResolvedValue({ items: [] });
  svc.listFxRates.mockResolvedValue({ items: [] });
});

describe("Statutory FX policy tab", () => {
  it("shows policies and lets the publisher approve a draft", async () => {
    render(<FxPolicyScreen />);
    expect(await screen.findByText("USD to CAD")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Approve" })).toBeTruthy();
  });
  it("hides approve from the reviewer", async () => {
    current.role = "tax_reviewer";
    render(<FxPolicyScreen />);
    await waitFor(() => expect(screen.getByText("USD to CAD")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
    current.role = "tax_publisher";
  });
});
