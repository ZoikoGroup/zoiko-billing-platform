import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { current, gov } = vi.hoisted(() => ({ current: { user: null, saved: null }, gov: { startMfa: vi.fn(), verifyMfa: vi.fn() } }));
vi.mock("../api/client", async (importOriginal) => ({
  ...(await importOriginal()), getStoredUser: () => current.user, getAccessToken: () => "token", setStoredUser: (u) => { current.saved = u; }, clearSession: vi.fn(),
}));
vi.mock("../modules/tax-governance/governanceService", () => gov);

import MfaRequiredPage from "./MfaRequiredPage";
import ProtectedRoute from "../components/ProtectedRoute";

const page = () => render(
  <MemoryRouter initialEntries={["/auth/mfa-required"]}>
    <Routes><Route path="/auth/mfa-required" element={<MfaRequiredPage />} /><Route path="/dashboard" element={<p>dashboard</p>} /></Routes>
  </MemoryRouter>);

describe("first sign-in MFA for invited Zoiko staff", () => {
  beforeEach(() => { vi.clearAllMocks(); current.saved = null; current.user = { id: 5, role: "super_admin", is_verified: false, mfa_enrolment_required: true }; });
  afterEach(cleanup);

  it("enrols, shows the recovery codes once, then continues as verified", async () => {
    gov.startMfa.mockResolvedValue({ secret: "ABCDEF" });
    gov.verifyMfa.mockResolvedValue({ recovery_codes: ["aaaa-1111", "bbbb-2222"] });
    page();
    fireEvent.click(screen.getByRole("button", { name: "Start setup" }));
    expect(await screen.findByText("ABCDEF")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Code from the app"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("aaaa-1111")).toBeInTheDocument();
    expect(gov.verifyMfa).toHaveBeenCalledWith("123456");
    fireEvent.click(screen.getByRole("button", { name: /saved them/ }));
    await waitFor(() => expect(screen.getByText("dashboard")).toBeInTheDocument());
    expect(current.saved.is_verified).toBe(true);
  });

  it("a wrong code shows the error and does not continue", async () => {
    gov.startMfa.mockResolvedValue({ secret: "ABCDEF" });
    gov.verifyMfa.mockRejectedValue({ message: "Incorrect verification code." });
    page();
    fireEvent.click(screen.getByRole("button", { name: "Start setup" }));
    await screen.findByText("ABCDEF");
    fireEvent.change(screen.getByLabelText("Code from the app"), { target: { value: "000000" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect verification code.");
    expect(current.saved).toBeNull();
  });

  it("the route guard sends an unverified staff member to this page from anywhere else", () => {
    render(
      <MemoryRouter initialEntries={["/super-admin/users"]}>
        <Routes>
          <Route element={<ProtectedRoute />}><Route path="/super-admin/users" element={<p>users page</p>} /></Route>
          <Route path="/auth/mfa-required" element={<p>mfa page</p>} />
        </Routes>
      </MemoryRouter>);
    expect(screen.queryByText("users page")).toBeNull();
    expect(screen.getByText("mfa page")).toBeInTheDocument();
  });

  it("an existing super admin without MFA (not invited) is not redirected: prompted, never locked out", () => {
    current.user = { id: 1, role: "super_admin", is_verified: false, mfa_enrolment_required: false };
    render(
      <MemoryRouter initialEntries={["/super-admin/users"]}>
        <Routes>
          <Route element={<ProtectedRoute />}><Route path="/super-admin/users" element={<p>users page</p>} /></Route>
          <Route path="/auth/mfa-required" element={<p>mfa page</p>} />
        </Routes>
      </MemoryRouter>);
    expect(screen.getByText("users page")).toBeInTheDocument();
  });

  it("an existing super admin without MFA can still open the MFA setup page", () => {
    current.user = { id: 1, role: "super_admin", is_verified: false, mfa_enrolment_required: false };
    page();
    expect(screen.getByRole("button", { name: "Start setup" })).toBeInTheDocument();
  });

  it("a verified staff member is not redirected", () => {
    current.user = { id: 5, role: "super_admin", is_verified: true };
    render(
      <MemoryRouter initialEntries={["/super-admin/users"]}>
        <Routes>
          <Route element={<ProtectedRoute />}><Route path="/super-admin/users" element={<p>users page</p>} /></Route>
          <Route path="/auth/mfa-required" element={<p>mfa page</p>} />
        </Routes>
      </MemoryRouter>);
    expect(screen.getByText("users page")).toBeInTheDocument();
  });
});
