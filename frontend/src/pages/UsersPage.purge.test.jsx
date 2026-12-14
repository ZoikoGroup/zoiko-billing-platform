import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { apiFetch } = vi.hoisted(() => ({ apiFetch: vi.fn() }));
vi.mock("../api/client", () => ({ apiFetch }));

const svc = vi.hoisted(() => ({ getOrganizationPurgePreview: vi.fn(), purgeOrganization: vi.fn() }));
vi.mock("../service/commercialService", () => svc);

import UsersPage from "./UsersPage";

const ORG_ADMIN_ROW = {
  id: 11,
  first_name: "Jane",
  last_name: "Doe",
  email: "jane@acme.com",
  role: "org_admin",
  organization_id: 5,
  organization_name: "Acme Inc.",
  organization_code: "ACME01",
  derived_status: "active",
  is_active: true,
  last_login_at: null,
  created_at: "2026-01-01T00:00:00Z",
};

const PREVIEW = {
  organization_id: 5, organization_code: "ACME01", organization_name: "Acme Inc.", users: 1,
  invoices: 0, payments: 0, platform_invoices: 0, platform_payments: 0,
  has_financial_records: false, financial_summary: "", deletable: true, blocked_reason: null,
};

async function openPurgeModal() {
  render(<UsersPage />);
  await waitFor(() => expect(screen.getByText("Acme Inc.")).toBeInTheDocument());
  fireEvent.click(screen.getByRole("button", { name: /Delete organization "Acme Inc\." permanently/i }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).queryByText(/Checking what this organization holds/)).not.toBeInTheDocument());
  return dialog;
}

describe("UsersPage organization hard-delete (shared dialog)", () => {
  beforeEach(() => {
    apiFetch.mockReset();
    apiFetch.mockImplementation((path) => {
      if (path === "/api/auth/me") return Promise.resolve({ id: 1 });
      if (path === "/api/super-admin/users") return Promise.resolve({ users: [ORG_ADMIN_ROW], total: 1 });
      return Promise.resolve({});
    });
    svc.getOrganizationPurgePreview.mockReset().mockResolvedValue(PREVIEW);
    svc.purgeOrganization.mockReset().mockResolvedValue({
      message: 'Organization "Acme Inc." (ACME01) and all of its data were permanently deleted.',
    });
  });

  it("requires the exact organization code before enabling the delete", async () => {
    const dialog = await openPurgeModal();
    expect(svc.getOrganizationPurgePreview).toHaveBeenCalledWith(5);
    fireEvent.change(within(dialog).getByLabelText(/^Reason/i), { target: { value: "Removing a demo tenant" } });
    fireEvent.change(within(dialog).getByLabelText(/Type ACME01 to confirm/i), { target: { value: "wrong-code" } });
    expect(within(dialog).getByRole("button", { name: /delete permanently/i })).toBeDisabled();

    fireEvent.change(within(dialog).getByLabelText(/Type ACME01 to confirm/i), { target: { value: "ACME01" } });
    expect(within(dialog).getByRole("button", { name: /delete permanently/i })).toBeEnabled();
  });

  it("deletes the admin row's organization and shows the result", async () => {
    const dialog = await openPurgeModal();
    fireEvent.change(within(dialog).getByLabelText(/^Reason/i), { target: { value: "Removing a demo tenant" } });
    fireEvent.change(within(dialog).getByLabelText(/Type ACME01 to confirm/i), { target: { value: "ACME01" } });
    fireEvent.click(within(dialog).getByRole("button", { name: /delete permanently/i }));

    await waitFor(() =>
      expect(svc.purgeOrganization).toHaveBeenCalledWith(5, {
        reason: "Removing a demo tenant", confirmation: "ACME01", deleteFinancialRecords: false,
      })
    );
    await waitFor(() => expect(screen.getByText(/permanently deleted/i)).toBeInTheDocument());
  });
});
