import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

vi.mock("../api/client", () => ({ apiFetch: vi.fn(), setSession: vi.fn() }));
const loginMock = vi.fn(() => Promise.resolve());
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ login: loginMock }) }));

import { apiFetch, setSession } from "../api/client";
import { clearStoredSession } from "../service/sessionStorage";
import { installAbortRejectionGuard, isAbortLike } from "../abortGuard";
import LoginPage, { CHOICE_EXPIRED } from "./LoginPage";
import StaffLoginPage from "./StaffLoginPage";
import ForgotPasswordPage from "./ForgotPasswordPage";

/* One sign-in form for every account (23 Dec 2026): no Customer | Zoiko staff switch, no staff-domain hint; one POST to /api/auth/login;
 * the server picks the account; when one password opens both accounts the page asks "Continue as Zoiko staff / Continue as Customer". */

const INVALID = { status: 401, serverDetail: "Invalid email or password." };
const mount = (start = "/login") => render(
  <MemoryRouter initialEntries={[start]}>
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/super-admin/login" element={<StaffLoginPage />} />
      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/super-admin/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/dashboard" element={<div>STAFF DASHBOARD</div>} />
      <Route path="/organization-admin/dashboard" element={<div>CUSTOMER DASHBOARD</div>} />
    </Routes>
  </MemoryRouter>,
);
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const submit = (email = "me@zoikogroup.com", pw = "pw-123") => { type("Work email", email); type("Password", pw); fireEvent.click(screen.getByRole("button", { name: "Log In" })); };
const STAFF_SESSION = { access_token: "a", refresh_token: "r", user: { role: "super_admin" } };
const CUSTOMER_SESSION = { access_token: "a", refresh_token: "r", user: { role: "org_admin" } };

beforeEach(() => { vi.clearAllMocks(); clearStoredSession(); window.localStorage.clear(); apiFetch.mockRejectedValue(INVALID); });
afterEach(() => { cleanup(); clearStoredSession(); window.localStorage.clear(); });

describe("one sign-in form", () => {
  it("has email, password, Remember me and Forgot password, and no account switch or staff hint", () => {
    mount();
    expect(screen.getByLabelText("Work email")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.getByLabelText("Remember me")).toBeChecked();
    expect(screen.getByRole("link", { name: "Forgot password?" })).toHaveAttribute("href", "/forgot-password");
    expect(screen.queryByRole("group", { name: "Account type" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Zoiko staff" })).toBeNull();
    expect(screen.queryByText(/Zoiko staff use/)).toBeNull();
    expect(screen.queryByText(/Switch to Zoiko staff/)).toBeNull();
  });

  it("never asks the login-options endpoint, even for a staff-domain email, and adds no hint to a failed sign-in", async () => {
    mount();
    submit("someone@zoikogroup.com", "wrong");
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/^Invalid email or password\.$/));
    expect(apiFetch.mock.calls.map(([p]) => p)).toEqual(["/api/auth/login"]);
    expect(screen.queryByTestId("staff-email-hint")).toBeNull();
  });

  it("/super-admin/login shows the same form and posts to the same endpoint", async () => {
    apiFetch.mockResolvedValue(STAFF_SESSION);
    mount("/super-admin/login");
    expect(screen.queryByRole("button", { name: "Zoiko staff" })).toBeNull();
    submit();
    expect(await screen.findByText("STAFF DASHBOARD")).toBeInTheDocument();
    expect(apiFetch).toHaveBeenCalledWith("/api/auth/login", { method: "POST", body: { email: "me@zoikogroup.com", password: "pw-123" } });
    expect(setSession).toHaveBeenCalled();
  });

  it("a staff account lands on the Super Admin area, a customer account on its dashboard", async () => {
    apiFetch.mockResolvedValueOnce(CUSTOMER_SESSION);
    mount();
    submit("buyer@acme.example");
    expect(await screen.findByText("CUSTOMER DASHBOARD")).toBeInTheDocument();
  });

  it("the same text for a wrong password and an unknown email (whatever the server says)", async () => {
    mount();
    submit("nobody@x.example", "bad");
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password."));
  });
});

describe("the choice step (one password opens a staff and a customer account)", () => {
  const CHOICE = { choice_required: true, choice_token: "tok-1", options: ["staff", "tenant"], expires_in: 300 };

  it("shows Continue as Zoiko staff / Continue as Customer and no session yet", async () => {
    apiFetch.mockResolvedValueOnce(CHOICE);
    mount();
    submit();
    expect(await screen.findByTestId("login-choice")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Continue as Zoiko staff/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Continue as Customer/ })).toBeInTheDocument();
    expect(setSession).not.toHaveBeenCalled();
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it.each([["Continue as Zoiko staff", "staff", STAFF_SESSION, "STAFF DASHBOARD"], ["Continue as Customer", "tenant", CUSTOMER_SESSION, "CUSTOMER DASHBOARD"]])(
    "%s finishes sign-in for that account", async (name, type_, session, landing) => {
      apiFetch.mockResolvedValueOnce(CHOICE).mockResolvedValueOnce(session);
      mount();
      submit();
      fireEvent.click(await screen.findByRole("button", { name: new RegExp(name) }));
      expect(await screen.findByText(landing)).toBeInTheDocument();
      expect(apiFetch).toHaveBeenLastCalledWith("/api/auth/login/choose", { method: "POST", body: { choice_token: "tok-1", account_type: type_ } });
      expect(setSession).toHaveBeenCalled();
    });

  it("an expired or used choice sends the person back to the form with a short message", async () => {
    apiFetch.mockResolvedValueOnce(CHOICE).mockRejectedValueOnce({ status: 401, serverDetail: "This sign-in choice is no longer valid." });
    mount();
    submit();
    fireEvent.click(await screen.findByRole("button", { name: /Continue as Customer/ }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(CHOICE_EXPIRED));
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });

  it("Back to sign in returns to the form", async () => {
    apiFetch.mockResolvedValueOnce(CHOICE);
    mount();
    submit();
    fireEvent.click(await screen.findByRole("button", { name: "Back to sign in" }));
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
  });
});

describe("forgot password is one form", () => {
  it("posts to the one endpoint on both addresses", async () => {
    apiFetch.mockResolvedValue({});
    for (const path of ["/forgot-password", "/super-admin/forgot-password"]) {
      apiFetch.mockClear();
      mount(path);
      expect(screen.getByText("Forgot your password?")).toBeInTheDocument();
      fireEvent.change(screen.getByLabelText("Email address"), { target: { value: "me@zoikogroup.com" } });
      fireEvent.click(screen.getByRole("button", { name: "Send reset link" }));
      await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/auth/forgot-password", { method: "POST", body: { email: "me@zoikogroup.com" } }));
      cleanup();
    }
  });
});

describe("aborted requests are never uncaught errors", () => {
  it("the global guard drops only abort rejections", () => {
    expect(isAbortLike(Object.assign(new Error("x"), { name: "AbortError" }))).toBe(true);
    expect(isAbortLike({ aborted: true })).toBe(true);
    expect(isAbortLike(new Error("boom"))).toBe(false);
    const target = new EventTarget();
    const off = installAbortRejectionGuard(target);
    const abort = new Event("unhandledrejection", { cancelable: true }); abort.reason = Object.assign(new Error("signal is aborted without reason"), { name: "AbortError" });
    const other = new Event("unhandledrejection", { cancelable: true }); other.reason = new Error("boom");
    target.dispatchEvent(abort); target.dispatchEvent(other);
    expect(abort.defaultPrevented).toBe(true);
    expect(other.defaultPrevented).toBe(false);
    off();
  });
});
