import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

vi.mock("../api/client", () => ({
  getAccessToken: () => "fake-token",
  getStoredUser: vi.fn(),
}));

import { getStoredUser } from "../api/client";
import ProtectedRoute from "./ProtectedRoute";

// A super_admin token has no organization_id — the Organization Admin
// surface (/organization-admin/*) assumes exactly one, and its endpoints
// reject super_admin callers server-side with "Super Admin must use
// get_super_admin_organization_id() to explicitly select an organization."
// /billing/* is org-scoped the same way and crashes with a 404 (see
// ProtectedRoute.jsx's comment). This guards the fix: super_admin must
// never be routed onto either surface.
describe("ProtectedRoute — super_admin cannot reach org-scoped surfaces", () => {
  it("redirects away from /organization-admin/users to the super admin's default page", () => {
    getStoredUser.mockReturnValue({ role: "super_admin", email: "sa@zoiko.com" });

    render(
      <MemoryRouter initialEntries={["/organization-admin/users"]}>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/organization-admin/users" element={<div>ORG ADMIN USERS PAGE</div>} />
          </Route>
          <Route path="/dashboard" element={<div>SUPER ADMIN DASHBOARD</div>} />
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText("SUPER ADMIN DASHBOARD")).toBeInTheDocument();
    expect(screen.queryByText("ORG ADMIN USERS PAGE")).not.toBeInTheDocument();
  });

  it("redirects away from /billing/* (org-scoped and confirmed to crash for a super_admin token) to the super admin's default page", () => {
    getStoredUser.mockReturnValue({ role: "super_admin", email: "sa@zoiko.com" });

    render(
      <MemoryRouter initialEntries={["/billing/customers"]}>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/billing/customers" element={<div>BILLING CUSTOMERS PAGE</div>} />
          </Route>
          <Route path="/dashboard" element={<div>SUPER ADMIN DASHBOARD</div>} />
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText("SUPER ADMIN DASHBOARD")).toBeInTheDocument();
    expect(screen.queryByText("BILLING CUSTOMERS PAGE")).not.toBeInTheDocument();
  });

  it("still allows super_admin into its own Administrators & Users page", () => {
    getStoredUser.mockReturnValue({ role: "super_admin", email: "sa@zoiko.com" });

    render(
      <MemoryRouter initialEntries={["/super-admin/users"]}>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/super-admin/users" element={<div>SUPER ADMIN USERS PAGE</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText("SUPER ADMIN USERS PAGE")).toBeInTheDocument();
  });

  it("still allows an org_admin into their own Organization Admin surface", () => {
    getStoredUser.mockReturnValue({ role: "org_admin", email: "oa@acme.com" });

    render(
      <MemoryRouter initialEntries={["/organization-admin/users"]}>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/organization-admin/users" element={<div>ORG ADMIN USERS PAGE</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    expect(screen.getByText("ORG ADMIN USERS PAGE")).toBeInTheDocument();
  });
});


describe("ProtectedRoute — Finance Approver (15 Dec 2026)", () => {
  const visit = (path) => {
    getStoredUser.mockReturnValue({ role: "finance_approver", email: "fa@x.test" });
    render(
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<ProtectedRoute />}>
            <Route path="/organization-admin/accounting-export" element={<div>EXPORT PAGE</div>} />
            <Route path="/organization-admin/payout-reconciliation" element={<div>RECON PAGE</div>} />
            <Route path="/organization-admin/stripe-onboarding" element={<div>STRIPE PAGE</div>} />
          </Route>
          <Route path="/billing" element={<div>BILLING HOME</div>} />
          <Route path="/billing/approvals" element={<div>BILLING HOME</div>} />
        </Routes>
      </MemoryRouter>
    );
  };

  it("reaches accounting export and payout reconciliation", () => {
    visit("/organization-admin/accounting-export");
    expect(screen.getByText("EXPORT PAGE")).toBeInTheDocument();
  });
  it("reaches payout reconciliation", () => {
    visit("/organization-admin/payout-reconciliation");
    expect(screen.getByText("RECON PAGE")).toBeInTheDocument();
  });
  it("still cannot reach Stripe", () => {
    visit("/organization-admin/stripe-onboarding");
    expect(screen.queryByText("STRIPE PAGE")).not.toBeInTheDocument();
    expect(screen.getByText("BILLING HOME")).toBeInTheDocument();
  });
});
