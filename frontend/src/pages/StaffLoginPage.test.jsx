import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

vi.mock("../api/client", () => ({ apiFetch: vi.fn(), setSession: vi.fn() }));
const loginMock = vi.fn(() => Promise.resolve());
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ login: loginMock }) }));

import { apiFetch, setSession } from "../api/client";
import { clearStoredSession, setStoredUser } from "../service/sessionStorage";
import LoginPage from "./LoginPage";
import StaffLoginPage from "./StaffLoginPage";
import ForgotPasswordPage from "./ForgotPasswordPage";

const app = (start = "/super-admin/login", state) => render(
  <MemoryRouter initialEntries={[{ pathname: start, state }]}>
    <Routes>
      <Route path="/super-admin/login" element={<StaffLoginPage />} />
      <Route path="/super-admin/forgot-password" element={<ForgotPasswordPage staff />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/dashboard" element={<div>STAFF DASHBOARD</div>} />
    </Routes>
  </MemoryRouter>,
);

beforeEach(() => { vi.clearAllMocks(); clearStoredSession(); window.localStorage.clear(); });
afterEach(() => { cleanup(); clearStoredSession(); window.localStorage.clear(); });

describe("Zoiko staff sign-in page", () => {
  it("signs in through the STAFF endpoint only and lands on the staff dashboard", async () => {
    apiFetch.mockResolvedValue({ access_token: "a", refresh_token: "r", user: { role: "super_admin" } });
    app();
    fireEvent.change(screen.getByLabelText("Zoiko work email"), { target: { value: "me@zoikogroup.com" } });
    fireEvent.change(screen.getByLabelText("Staff password"), { target: { value: "pw-123" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in as Zoiko staff" }));
    expect(await screen.findByText("STAFF DASHBOARD")).toBeInTheDocument();
    expect(apiFetch).toHaveBeenCalledWith("/api/auth/staff/login", { method: "POST", body: { email: "me@zoikogroup.com", password: "pw-123" } });
    expect(setSession).toHaveBeenCalled();
  });

  it("shows the plain credentials message and never reveals which kind of account exists", async () => {
    apiFetch.mockRejectedValue({ status: 401, serverDetail: "Invalid email or password." });
    app();
    fireEvent.change(screen.getByLabelText("Zoiko work email"), { target: { value: "me@zoikogroup.com" } });
    fireEvent.change(screen.getByLabelText("Staff password"), { target: { value: "wrong" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in as Zoiko staff" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password."));
  });

  it("links to the staff forgot-password page; the Customer option is the switch above the form", () => {
    app();
    expect(screen.getByRole("link", { name: "Forgot your staff password?" })).toHaveAttribute("href", "/super-admin/forgot-password");
    expect(screen.getByRole("button", { name: "Customer" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("button", { name: "Zoiko staff" })).toHaveAttribute("aria-pressed", "true");
  });

  it("shows the short notice when a staff session was sent here from the customer sign-in", () => {
    app("/super-admin/login", { notice: "Zoiko staff now sign in on this page." });
    expect(screen.getByTestId("staff-login-notice")).toHaveTextContent("Zoiko staff now sign in on this page.");
  });
});

describe("customer sign-in page and staff", () => {
  it("has a Customer | Zoiko staff switch instead of a footer link", () => {
    app("/login");
    expect(screen.getByRole("button", { name: "Customer" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Zoiko staff" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByRole("link", { name: "Zoiko staff sign-in" })).toBeNull();
  });

  it("sends a Zoiko staff session that opens /login to the staff sign-in with a notice", () => {
    setStoredUser({ id: 1, role: "super_admin", email: "me@zoikogroup.com" });
    app("/login");
    expect(screen.getByRole("heading", { name: "Zoiko staff sign-in" })).toBeInTheDocument();
    expect(screen.getByTestId("staff-login-notice")).toBeInTheDocument();
  });
});

describe("staff forgot-password", () => {
  it("asks the STAFF reset endpoint", async () => {
    apiFetch.mockResolvedValue({});
    app("/super-admin/forgot-password");
    expect(screen.getByText("Forgot your Zoiko staff password?")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "me@zoikogroup.com" } });
    fireEvent.click(screen.getByRole("button", { name: "Send reset link" }));
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/auth/staff/forgot-password", { method: "POST", body: { email: "me@zoikogroup.com" } }));
    expect(screen.getByRole("link", { name: /Back to sign in/ }) || true).toBeTruthy();
  });
});
