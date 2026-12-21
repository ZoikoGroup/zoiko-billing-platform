import { describe, it, expect, vi, beforeEach } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import { renderWithRouter } from "../test/renderWithRouter";

// BUG-3: "Inactive 1" while the Inactive tab listed nobody. Inactive was
// "total minus active", so the one suspended customer was counted twice.
vi.mock("../../../service/billingService", () => ({
  customerApi: {
    list: vi.fn(), getKPI: vi.fn(), create: vi.fn(), update: vi.fn(),
    activate: vi.fn(), deactivate: vi.fn(), suspend: vi.fn(), bulkDelete: vi.fn(), exportData: vi.fn(),
  },
  settingsApi: { getConfig: vi.fn(() => Promise.resolve({ base_currency: "USD" })) },
}));

import CustomerListPage from "./customer-list";
import { customerApi } from "../../../service/billingService";

beforeEach(() => {
  vi.clearAllMocks();
  customerApi.list.mockResolvedValue({ items: [], total: 0 });
  customerApi.getKPI.mockResolvedValue({
    total_customers: 26, active_customers: 25, inactive_customers: 1,
    customers_by_status: { active: 25, suspended: 1 },
  });
});

const tab = (text) => screen.getAllByRole("button").find((b) => b.textContent.replace(/\s+/g, "") === text);

describe("customer status counts", () => {
  it("count each status exactly as its tab lists it", async () => {
    renderWithRouter(<CustomerListPage />);
    await waitFor(() => expect(tab("Suspended1")).toBeTruthy());
    expect(tab("All26")).toBeTruthy();
    expect(tab("Active25")).toBeTruthy();
    expect(tab("Inactive0")).toBeTruthy();        // the suspended customer is not also "inactive"
  });
});
