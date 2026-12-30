import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const current = { user: null };
vi.mock("../../api/client", () => ({ getStoredUser: () => current.user }));
vi.mock("./pilotService", () => ({ getReadiness: vi.fn(), getPilotTenants: vi.fn(), getPilotReconciliations: vi.fn(), getFilingPreview: vi.fn(), tickTenantTest: vi.fn(),
  listPilotOrganizations: vi.fn(), addPilot: vi.fn(), signPilot: vi.fn(), removePilot: vi.fn() }));

import { addPilot, getPilotReconciliations, getPilotTenants, getReadiness, listPilotOrganizations, removePilot, signPilot } from "./pilotService";
import PilotReadinessPage from "./PilotReadinessPage";

const wrap = (at = "/super-admin/pilot-readiness") => render(<MemoryRouter initialEntries={[at]}><PilotReadinessPage /></MemoryRouter>);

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
    expect(screen.getByRole("alert")).toHaveTextContent("No access to Pilot readiness");
    expect(getReadiness).not.toHaveBeenCalled();
  });
  it("UK Part D: shows the country launch list, each row with status, owner and link, and approves nothing", async () => {
    current.user = { platform_role: "tax_publisher" };
    getReadiness.mockResolvedValue({ items: [], launch: { country: "GB", name: "United Kingdom", notice: "Information only. This list approves nothing and switches nothing on.",
      rows: [
        { key: "rule_pack", label: "Rule pack GB-VAT-DOMESTIC-SERVICES version 3 active", done: false, owner: "Tax Publisher", link: "/super-admin/tax/rule-packs" },
        { key: "stripe_connect", label: "Stripe Connect configured", done: true, owner: "Operations", link: "/super-admin/launch-readiness", detail: "yes" },
      ],
      pilots: [{ organization_id: 4, organization: "Pilot Org", status: "ACTIVE", progress: { companies: 1, governed: 0, approved_sale_types: 2 } }] } });
    wrap();
    const box = await screen.findByTestId("country-launch");
    expect(box).toHaveTextContent("Country launch: United Kingdom");
    expect(box).toHaveTextContent("Country tax setup: 1 of 2");
    expect(screen.getByRole("link", { name: "Open the screen" })).toHaveAttribute("href", "/super-admin/tax/rule-packs");
    expect(screen.getByText("Not done")).toBeInTheDocument();
    expect(screen.getByText(/approves nothing and switches nothing on/)).toBeInTheDocument();
    expect(screen.getByText(/Pilot Org: ACTIVE, 1 UK company, 0 on governed tax, 2 sale type/)).toBeInTheDocument();
  });
});

describe("Pilot organizations (item 229)", () => {
  const pilot = (over = {}) => ({ id: 5, scope_id: 1, organization_id: 7, organization_name: "Pilot Ltd", scope_title: "UK VAT", country: "UK", status: "AWAITING_SIGNATURE",
    reason: "First pilot company", created_by_label: "Rel Signatory", created_at: "2026-12-29T10:00:00Z", publisher_signed: false, signatory_signed: false, publisher_signed_by: null, signatory_signed_by: null, ...over });

  it("a release signatory names a company with a reason, and removes one with a reason", async () => {
    current.user = { id: 3, platform_role: "release_signatory" };
    getPilotTenants.mockResolvedValue({ items: [pilot(), pilot({ id: 6, country: "AU", organization_name: "Other Pty Ltd" })] });
    listPilotOrganizations.mockResolvedValue({ items: [{ id: 7, name: "Pilot Ltd", code: "PIL" }, { id: 8, name: "Second Ltd", code: "SEC" }] });
    addPilot.mockResolvedValue({ id: 9 }); removePilot.mockResolvedValue({ id: 5 });
    wrap();
    const box = await screen.findByRole("region", { name: "Pilot organizations" });
    expect(await within(box).findByText("Pilot Ltd")).toBeInTheDocument();
    expect(within(box).queryByText("Other Pty Ltd")).toBeNull();                              // one country at a time
    expect(box).toHaveTextContent("Waiting for: a Tax Publisher and a release signatory holding G8.");
    fireEvent.click(within(box).getByRole("button", { name: "Name a pilot company" }));
    await within(box).findByRole("option", { name: "Second Ltd (SEC)" });
    const save = within(box).getByRole("button", { name: "Name the company" });
    expect(save).toHaveAccessibleDescription("Choose an organization.");
    fireEvent.change(within(box).getByLabelText(/Organization/), { target: { value: "8" } });
    fireEvent.change(within(box).getByLabelText(/Reason/), { target: { value: "Ready for the pilot" } });
    fireEvent.click(save);
    await waitFor(() => expect(addPilot).toHaveBeenCalledWith("1", { organization_id: 8, reason: "Ready for the pilot" }));
    fireEvent.click(await within(box).findByRole("button", { name: /Remove.*Pilot Ltd/ }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.change(within(dialog).getByLabelText(/Reason/), { target: { value: "Pilot is over" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(removePilot).toHaveBeenCalledWith(5, "Pilot is over"));
  });

  it("the link in My actions opens the entry; a Tax Publisher signs their half and can't do the other or remove it", async () => {
    current.user = { id: 4, platform_role: "tax_publisher" };
    getPilotTenants.mockResolvedValue({ items: [pilot({ country: "AU" })] });
    signPilot.mockResolvedValue({ id: 5 });
    wrap("/super-admin/pilot-readiness?country=AU&pilot=5");
    const row = await screen.findByTestId("pilot-5");
    await waitFor(() => expect(row).toHaveFocus());
    expect(within(row).getAllByRole("button")).toHaveLength(1);
    fireEvent.click(within(row).getByRole("button", { name: /Sign as Tax Publisher/ }));
    await waitFor(() => expect(signPilot).toHaveBeenCalledWith(5, "publisher", {}));
  });

  it("someone who signed already gets no second signature", async () => {
    current.user = { id: 4, platform_role: "release_signatory" };
    getPilotTenants.mockResolvedValue({ items: [pilot({ publisher_signed: true, publisher_signed_by: 4, publisher_label: "Both Roles" })] });
    wrap();
    const row = await screen.findByTestId("pilot-5");
    expect(row).toHaveTextContent("another person than you");
    expect(within(row).queryByRole("button", { name: /Sign/ })).toBeNull();
  });
});
