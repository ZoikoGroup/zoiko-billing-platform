import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./marketCapabilitiesService", () => ({ getMarketCapabilities: vi.fn() }));

import { getMarketCapabilities } from "./marketCapabilitiesService";
import MarketCapabilitiesPage from "./MarketCapabilitiesPage";

const CAPS = ["signup", "own_fee_billing", "tenant_manual_invoicing", "automated_tax", "e_invoicing", "return_export", "payments"];
const row = (country, over = {}) => ({
  country,
  capabilities: Object.fromEntries(CAPS.map((c) => [c, { state: "catalogued", suspended: false, ...(over[c] || {}) }])),
});
const wrap = () => render(<MemoryRouter><MarketCapabilitiesPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  getMarketCapabilities.mockResolvedValue({
    capabilities: CAPS,
    items: [row("GB", { automated_tax: { state: "live_approved" }, payments: { state: "suspended", suspended: true } }), row("FR"), row("IN")],
  });
});

describe("Market capabilities", () => {
  it("shows every country as catalogued unless the register says otherwise, and flags suspensions", async () => {
    current.user = { platform_role: "auditor" };
    wrap();
    expect(await screen.findByRole("rowheader", { name: "FR" })).toBeInTheDocument();
    expect(screen.getByText("Live approved")).toBeInTheDocument();
    expect(screen.getByText(/suspension in force/)).toBeInTheDocument();
    expect(screen.getAllByText("Catalogued").length).toBeGreaterThan(10);
  });

  it("filters by country and by 'above catalogued'", async () => {
    current.user = { platform_role: "tax_publisher" };
    wrap();
    await screen.findByRole("rowheader", { name: "FR" });
    fireEvent.click(screen.getByLabelText(/only countries with a state above catalogued/i));
    await waitFor(() => expect(screen.queryByRole("rowheader", { name: "FR" })).not.toBeInTheDocument());
    expect(screen.getByRole("rowheader", { name: "GB" })).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText(/only countries with a state above catalogued/i));
    fireEvent.change(screen.getByLabelText("Country code"), { target: { value: "in" } });
    await waitFor(() => expect(screen.queryByRole("rowheader", { name: "FR" })).not.toBeInTheDocument());
    expect(screen.getByRole("rowheader", { name: "IN" })).toBeInTheDocument();
  });

  it("is refused for roles that cannot read the register and never calls the API", () => {
    current.user = { platform_role: "support_operator" };
    wrap();
    expect(screen.getByText(/release signatories, the Tax Publisher and the Auditor/)).toBeInTheDocument();
    expect(getMarketCapabilities).not.toHaveBeenCalled();
  });
});
