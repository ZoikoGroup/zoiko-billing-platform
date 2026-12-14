import { describe, it, expect, vi, beforeEach } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

const ORGS = [
  {
    id: 7,
    organization_name: "Acme Inc.",
    organization_code: "ACME-7",
    account_status: "active",
    total_users: 4,
    active_users: 4,
    created_at: "2026-01-01T00:00:00Z",
  },
  {
    id: 1,
    organization_name: "Zoiko Platform",
    organization_code: "ZOIKO_PLATFORM",
    account_status: "active",
    created_at: "2026-01-01T00:00:00Z",
  },
];

vi.mock("../../service/commercialService", () => ({
  listOrganizations: vi.fn(() => Promise.resolve({ organizations: ORGS, total: 2, status_counts: { active: 2 } })),
  createOrganization: vi.fn(),
  getCountryDefaults: vi.fn(() => Promise.resolve({ countries: [] })),
  purgeOrganization: vi.fn(),
  getOrganizationPurgePreview: vi.fn(),
}));

import { getOrganizationPurgePreview, listOrganizations, purgeOrganization } from "../../service/commercialService";
import OrganizationsPage from "./OrganizationsPage";

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/super-admin/organizations"]}>
      <Routes>
        <Route path="/super-admin/organizations" element={<OrganizationsPage />} />
        <Route path="/super-admin/organizations/:id" element={<div>ORG DETAIL</div>} />
      </Routes>
    </MemoryRouter>
  );
}

async function openDeleteDialog() {
  renderPage();
  fireEvent.click(await screen.findByRole("button", { name: "Delete organization Acme Inc." }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).queryByText(/Checking what this organization holds/)).not.toBeInTheDocument());
  return dialog;
}

function fillForm(dialog, { reason = "Demo tenant cleanup", code = "ACME-7" } = {}) {
  fireEvent.change(within(dialog).getByLabelText(/reason/i), { target: { value: reason } });
  fireEvent.change(within(dialog).getByLabelText(/type ACME-7 to confirm/i), { target: { value: code } });
}

const CLEAN_PREVIEW = {
  organization_id: 7, organization_code: "ACME-7", organization_name: "Acme Inc.", users: 4,
  invoices: 0, payments: 0, platform_invoices: 0, platform_payments: 0,
  has_financial_records: false, financial_summary: "", deletable: true, blocked_reason: null,
};

describe("Organizations list — delete organization", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    getOrganizationPurgePreview.mockResolvedValue(CLEAN_PREVIEW);
  });

  it("offers a delete action per row but never for the platform organization", async () => {
    renderPage();
    expect(await screen.findByRole("button", { name: "Delete organization Acme Inc." })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete organization Zoiko Platform" })).not.toBeInTheDocument();
  });

  it("opens the confirmation dialog without navigating to the organization", async () => {
    const dialog = await openDeleteDialog();
    expect(screen.queryByText("ORG DETAIL")).not.toBeInTheDocument();
    expect(within(dialog).getByText("Delete organization permanently")).toBeInTheDocument();
    expect(within(dialog).getByTestId("delete-org-name")).toHaveTextContent("Acme Inc.");
    expect(within(dialog).getAllByText("ACME-7").length).toBeGreaterThan(0);
    expect(within(dialog).getByText(/invoices, payments, credit notes/i)).toBeInTheDocument();
  });

  it("keeps Delete permanently disabled until the exact code and a reason are entered", async () => {
    const dialog = await openDeleteDialog();
    const submit = within(dialog).getByRole("button", { name: /delete permanently/i });
    expect(submit).toBeDisabled();

    fillForm(dialog, { code: "acme-7" });
    expect(submit).toBeDisabled();

    fillForm(dialog, { reason: "x", code: "ACME-7" });
    expect(submit).toBeDisabled();

    fillForm(dialog);
    expect(submit).toBeEnabled();
  });

  it("deletes, shows the backend's message and refreshes the list", async () => {
    let resolve;
    purgeOrganization.mockImplementation(() => new Promise((r) => { resolve = r; }));
    const dialog = await openDeleteDialog();
    fillForm(dialog);
    const callsBefore = listOrganizations.mock.calls.length;

    fireEvent.click(within(dialog).getByRole("button", { name: /delete permanently/i }));
    expect(purgeOrganization).toHaveBeenCalledWith(7, { reason: "Demo tenant cleanup", confirmation: "ACME-7", deleteFinancialRecords: false });
    // Loading state while the purge runs.
    expect(await within(dialog).findByRole("button", { name: /deleting/i })).toBeDisabled();
    expect(within(dialog).getByRole("button", { name: /cancel/i })).toBeDisabled();

    resolve({ message: 'Organization "Acme Inc." (ACME-7) and all of its data were permanently deleted.' });

    expect(await screen.findByText(/and all of its data were permanently deleted/i)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(listOrganizations.mock.calls.length).toBeGreaterThan(callsBefore));
  });

  it("surfaces the backend refusal inside the dialog and keeps it open", async () => {
    purgeOrganization.mockRejectedValue(
      new Error("You cannot delete the organization your own account belongs to.")
    );
    const dialog = await openDeleteDialog();
    fillForm(dialog);
    fireEvent.click(within(dialog).getByRole("button", { name: /delete permanently/i }));

    const alert = await within(dialog).findByRole("alert");
    expect(alert).toHaveTextContent(/was not deleted/i);
    expect(alert).toHaveTextContent(/your own account belongs to/i);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    // The user can retry once the request settles.
    expect(within(dialog).getByRole("button", { name: /delete permanently/i })).toBeEnabled();
  });

  it("requires an explicit data-erasure confirmation when the organization has billing history", async () => {
    getOrganizationPurgePreview.mockResolvedValue({
      ...CLEAN_PREVIEW, invoices: 12, payments: 4, has_financial_records: true,
      financial_summary: "12 invoices and 4 payments",
    });
    purgeOrganization.mockResolvedValue({ message: "deleted" });
    const dialog = await openDeleteDialog();
    expect(within(dialog).getByTestId("delete-org-billing")).toHaveTextContent("This organization has 12 invoices and 4 payments.");
    fillForm(dialog);
    const submit = within(dialog).getByRole("button", { name: /delete permanently/i });
    expect(submit).toBeDisabled();

    fireEvent.click(within(dialog).getByRole("checkbox", { name: /data-erasure request/i }));
    expect(submit).toBeEnabled();
    fireEvent.click(submit);
    expect(purgeOrganization).toHaveBeenCalledWith(7, { reason: "Demo tenant cleanup", confirmation: "ACME-7", deleteFinancialRecords: true });
  });

  it("explains why an organization cannot be deleted and keeps the button off", async () => {
    getOrganizationPurgePreview.mockResolvedValue({
      ...CLEAN_PREVIEW, deletable: false, blocked_reason: "You cannot delete the organization your own account belongs to.",
    });
    const dialog = await openDeleteDialog();
    expect(within(dialog).getByRole("alert")).toHaveTextContent(/your own account belongs to/);
    fillForm(dialog);
    expect(within(dialog).getByRole("button", { name: /delete permanently/i })).toBeDisabled();
  });
});
