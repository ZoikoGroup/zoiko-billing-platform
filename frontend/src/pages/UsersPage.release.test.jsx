import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";

// Item 293: Release email on a deactivated tenant account.
const { apiFetch } = vi.hoisted(() => ({ apiFetch: vi.fn() }));
vi.mock("../api/client", () => ({ apiFetch }));

import UsersPage from "./UsersPage";

const row = (id, first, over) => ({ id, first_name: first, last_name: "Doe", email: `${first.toLowerCase()}@example.com`, role: "org_admin", organization_id: 5,
  organization_name: "Acme Inc.", derived_status: "active", is_active: true, last_login_at: null, created_at: "2026-01-01T00:00:00Z", ...over });
const closed = { is_active: false, derived_status: "suspended" };

beforeEach(() => {
  apiFetch.mockReset().mockImplementation((path) => {
    if (path === "/api/auth/me") return Promise.resolve({ id: 1 });
    if (path === "/api/super-admin/users") return Promise.resolve({ total: 3, status_counts: { active: 1, invited: 0, suspended: 2 },
      users: [row(11, "Open"), row(12, "Old", closed), row(13, "Freed", { ...closed, email: "released+13@zoikobilling.invalid", email_released: true })] });
    return Promise.resolve({ message: "old@example.com is free. It can now be invited to any organization." });
  });
});

describe("Release email", () => {
  it("is only on a deactivated account that still holds its email, and needs a reason and a tick", async () => {
    render(<UsersPage />);
    const line = (name) => screen.getByText(name).closest("tr");
    await screen.findByText("Old Doe");
    for (const n of ["Open Doe", "Freed Doe"]) expect(within(line(n)).queryByRole("button", { name: "Release email" })).toBeNull();
    expect(line("Freed Doe")).toHaveTextContent("Email released");
    expect(within(line("Freed Doe")).getByRole("button", { name: "Activate account" })).toBeDisabled();
    fireEvent.click(within(line("Old Doe")).getByRole("button", { name: "Release email" }));
    const box = screen.getByRole("dialog");
    const go = within(box).getByRole("button", { name: "Release email" });
    fireEvent.change(within(box).getByLabelText(/Reason/), { target: { value: "Works elsewhere now" } });
    expect(go).toBeDisabled();
    fireEvent.click(within(box).getByRole("checkbox"));
    fireEvent.click(go);
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/super-admin/users/12/release-email",
      { method: "POST", body: { reason: "Works elsewhere now", confirm: true } }));
    expect(await screen.findByText(/old@example.com is free/)).toBeInTheDocument();
  });

  it("the Deactivated list can show every role", async () => {
    render(<UsersPage />);
    await screen.findByText("Old Doe");
    expect(screen.queryByLabelText(/Show every role/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Deactivated/ }));
    fireEvent.click(await screen.findByLabelText(/Show every role/));
    await waitFor(() => expect(apiFetch).toHaveBeenLastCalledWith("/api/super-admin/users",
      { params: expect.objectContaining({ tenant_only: true, role: undefined, derived_status: "suspended" }) }));
  });
});
