import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./wouldHaveBlockedService", () => ({ getWouldHaveBlocked: vi.fn() }));

import { getWouldHaveBlocked } from "./wouldHaveBlockedService";
import WouldHaveBlockedPage from "./WouldHaveBlockedPage";

const wrap = () => render(<MemoryRouter><WouldHaveBlockedPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  getWouldHaveBlocked.mockResolvedValue({
    total: 3, truncated: false,
    items: [{ flag: "TAX_NATIVE", day: "2026-12-07", would_have_blocked: 3,
      by_reason: [{ reason_code: "CERT_NO_SCOPE", count: 3 }], tenants: [{ tenant: "Acme Ltd", count: 3 }] }],
  });
});

describe("Would have blocked", () => {
  it("shows per flag per day counts with reason and tenant name", async () => {
    current.user = { platform_role: "auditor" };
    wrap();
    expect(await screen.findByText("TAX_NATIVE")).toBeInTheDocument();
    expect(screen.getByText("CERT_NO_SCOPE (3)")).toBeInTheDocument();
    expect(screen.getByText("Acme Ltd (3)")).toBeInTheDocument();
  });

  it("is closed to roles that may not read certification and never calls the API", () => {
    current.user = { platform_role: "finance_readonly" };
    wrap();
    expect(screen.getByText(/release signatories, the Tax Publisher and the Auditor/)).toBeInTheDocument();
    expect(getWouldHaveBlocked).not.toHaveBeenCalled();
  });
});
