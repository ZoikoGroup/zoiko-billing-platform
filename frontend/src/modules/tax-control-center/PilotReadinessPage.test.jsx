import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./pilotService", () => ({ getReadiness: vi.fn(), getPilotTenants: vi.fn(), getPilotReconciliations: vi.fn(), getFilingPreview: vi.fn() }));

import { getPilotReconciliations, getPilotTenants, getReadiness } from "./pilotService";
import PilotReadinessPage from "./PilotReadinessPage";

const wrap = () => render(<MemoryRouter><PilotReadinessPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  getReadiness.mockResolvedValue({ notice: "Information only. Readiness approves nothing.", items: [{ scope_id: 1, title: "UK VAT", state: "INVENTORY", met: 0, total: 1,
    preconditions: [{ key: "approved_pack", label: "Approved rule-pack version", status: "NOT_MET", owner_role: "Tax Lead", detail: "No approved pack" }] }] });
  getPilotTenants.mockResolvedValue({ items: [] });
  getPilotReconciliations.mockResolvedValue({ items: [] });
});

describe("Pilot readiness", () => {
  it("shows each precondition with status and owner, and says nothing is approved", async () => {
    current.user = { platform_role: "auditor" };
    wrap();
    expect(await screen.findByText("Approved rule-pack version")).toBeInTheDocument();
    expect(screen.getByText("Not met")).toBeInTheDocument();
    expect(screen.getByText("Tax Lead")).toBeInTheDocument();
    expect(screen.getByText(/Readiness approves nothing/)).toBeInTheDocument();
    expect(screen.getByText(/No pilot tenants are named/)).toBeInTheDocument();
  });
  it("is closed to other roles and never calls the API", () => {
    current.user = { platform_role: "finance_readonly" };
    wrap();
    expect(screen.getByText(/release signatories, the Tax Publisher and the Auditor/)).toBeInTheDocument();
    expect(getReadiness).not.toHaveBeenCalled();
  });
});
