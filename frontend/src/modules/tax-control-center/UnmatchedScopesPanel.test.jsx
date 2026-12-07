import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./taxComplianceService", () => ({
  getEnforcementModes: vi.fn(),
  setEnforcementMode: vi.fn(),
  listUnmatchedCertificationScopes: vi.fn(),
  backfillCertificationIdentity: vi.fn(),
}));

import * as svc from "./taxComplianceService";
import { CertificationModesPage } from "./CertificationModesScreen";

const STEP_UP = Object.assign(new Error("MFA step-up is required"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED", status: 400 });
const modes = { modes: ["off", "audit", "enforce"], scopes_without_seller: 2, items: [{ flag: "PAYMENTS", mode: "audit", source: "db", default: "audit" }] };
const scope = (over = {}) => ({
  id: 7, title: "UK card payments", state: "LIVE", seller_ref: "••••9999", registration_ref: null,
  jurisdiction_code: "GB", scenario: "payment_collection", pack_version: "none", missing: ["seller_entity_id"], ...over,
});
const listing = (items) => ({
  items, count: items.length,
  without_seller: items.filter((i) => i.missing.includes("seller_entity_id")).length,
  without_registration: items.filter((i) => i.missing.includes("registration_entity_id")).length,
});
const wrap = () => render(<MemoryRouter><CertificationModesPage /></MemoryRouter>);

beforeEach(() => {
  vi.clearAllMocks();
  current.user = { id: 1, platform_role: "platform_administrator" };
  svc.getEnforcementModes.mockResolvedValue(modes);
});

describe("Unmatched certification scopes panel (R3-1)", () => {
  it("lists counts and masked references and nothing else", async () => {
    svc.listUnmatchedCertificationScopes.mockResolvedValue(listing([scope(), scope({ id: 8, missing: ["registration_entity_id"], registration_ref: "••••TURE" })]));
    wrap();
    expect(await screen.findByText(/2 unmatched scope\(s\): 1 without a seller, 1 without a registration/)).toBeInTheDocument();
    expect(screen.getByText(/Scope 7: UK card payments/)).toBeInTheDocument();
    expect(screen.getByText(/registration reference ••••TURE/)).toBeInTheDocument();
    // the row only asks for what is missing
    const rows = screen.getAllByRole("listitem").filter((li) => li.textContent.startsWith("Scope "));
    expect(within(rows[0]).getByLabelText("Seller legal entity ID")).toBeInTheDocument();
    expect(within(rows[0]).queryByLabelText("Tax registration ID")).not.toBeInTheDocument();
    expect(within(rows[1]).getByLabelText("Tax registration ID")).toBeInTheDocument();
    expect(within(rows[1]).queryByLabelText("Seller legal entity ID")).not.toBeInTheDocument();
  });

  it("says so when every scope is complete", async () => {
    svc.listUnmatchedCertificationScopes.mockResolvedValue(listing([]));
    wrap();
    expect(await screen.findByText("Every scope has its seller and registration.")).toBeInTheDocument();
  });

  it("is not shown to any other role and loads nothing", () => {
    for (const role of ["release_signatory", "tax_publisher", "auditor", "tenant_tax_approver", null]) {
      current.user = { id: 2, platform_role: role };
      const { unmount } = wrap();
      expect(screen.getByRole("alert")).toHaveTextContent(/No access/);
      expect(screen.queryByText(/Unmatched certification scopes/)).not.toBeInTheDocument();
      unmount();
    }
    expect(svc.listUnmatchedCertificationScopes).not.toHaveBeenCalled();
  });

  it("needs the organization, the seller and a reason of 10 characters before it can be sent", async () => {
    svc.listUnmatchedCertificationScopes.mockResolvedValue(listing([scope()]));
    wrap();
    const user = userEvent.setup();
    const button = await screen.findByRole("button", { name: "Set seller and registration" });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText("Organization ID"), "3");
    await user.type(screen.getByLabelText("Seller legal entity ID"), "12");
    await user.type(screen.getByLabelText(/at least 10 characters/), "too short");
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText(/at least 10 characters/), "!!");
    expect(button).toBeEnabled();
    await user.clear(screen.getByLabelText("Seller legal entity ID"));
    await user.type(screen.getByLabelText("Seller legal entity ID"), "x1");
    expect(button).toBeDisabled();                                                  // not a valid id
  });

  it("asks for the MFA code on the step-up error, then sends the mapping with the code and reloads", async () => {
    svc.listUnmatchedCertificationScopes.mockResolvedValueOnce(listing([scope()])).mockResolvedValue(listing([]));
    svc.backfillCertificationIdentity.mockRejectedValueOnce(STEP_UP).mockResolvedValue({ updated: [7], remaining_unmatched: 0 });
    wrap();
    const user = userEvent.setup();
    await screen.findByRole("button", { name: "Set seller and registration" });
    await user.type(screen.getByLabelText("Organization ID"), "3");
    await user.type(screen.getByLabelText("Seller legal entity ID"), "12");
    await user.type(screen.getByLabelText(/at least 10 characters/), "mapped from the legacy file CR-31");
    await user.click(screen.getByRole("button", { name: "Set seller and registration" }));
    await user.type(await screen.findByLabelText(/Authenticator code/), "123456");
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(svc.backfillCertificationIdentity).toHaveBeenCalledTimes(2));
    expect(svc.backfillCertificationIdentity).toHaveBeenLastCalledWith({
      mappings: [{ scope_id: 7, organization_id: 3, seller_entity_id: 12 }], reason: "mapped from the legacy file CR-31", code: "123456",
    });
    expect(await screen.findByText("Every scope has its seller and registration.")).toBeInTheDocument();
  });

  it("shows the cross-organization refusal as the server words it and keeps the row", async () => {
    svc.listUnmatchedCertificationScopes.mockResolvedValue(listing([scope()]));
    svc.backfillCertificationIdentity.mockRejectedValue(new Error("Scope 7: the seller legal entity does not belong to organization 3; a scope is never linked across organizations."));
    wrap();
    const user = userEvent.setup();
    await screen.findByRole("button", { name: "Set seller and registration" });
    await user.type(screen.getByLabelText("Organization ID"), "3");
    await user.type(screen.getByLabelText("Seller legal entity ID"), "12");
    await user.type(screen.getByLabelText(/at least 10 characters/), "mapped from the legacy file CR-31");
    await user.click(screen.getByRole("button", { name: "Set seller and registration" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/never linked across organizations/);
    expect(screen.getByText(/Scope 7: UK card payments/)).toBeInTheDocument();
  });
});
