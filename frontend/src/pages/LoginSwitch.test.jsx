import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

vi.mock("../api/client", () => ({ apiFetch: vi.fn(), setSession: vi.fn() }));
const loginMock = vi.fn(() => Promise.resolve());
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ login: loginMock }) }));

import { apiFetch } from "../api/client";
import { clearStoredSession } from "../service/sessionStorage";
import { installAbortRejectionGuard, isAbortLike } from "../abortGuard";
import LoginPage, { isStaffDomain } from "./LoginPage";
import StaffLoginPage from "./StaffLoginPage";

/* One sign-in page, two separate accounts (24 Dec 2026): the Customer | Zoiko staff switch, the staff-domain hint, the staff-domain
 * addition to a failed customer sign-in, the forgot-password link following the tab, the remembered tab, and no uncaught AbortError. */

const DOMAINS = { staff_email_domains: ["zoikogroup.com", "zoikobilling.com"] };
const INVALID = { status: 401, serverDetail: "Invalid email or password." };
const mount = (start = "/login") => render(
  <MemoryRouter initialEntries={[start]}>
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/super-admin/login" element={<StaffLoginPage />} />
      <Route path="/dashboard" element={<div>STAFF DASHBOARD</div>} />
    </Routes>
  </MemoryRouter>,
);
const respond = (login) => apiFetch.mockImplementation((path) => (path === "/api/auth/login-options" ? Promise.resolve(DOMAINS) : login(path)));
const type = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const signIn = (name) => fireEvent.click(screen.getByRole("button", { name }));

beforeEach(() => { vi.clearAllMocks(); clearStoredSession(); window.localStorage.clear(); respond(() => Promise.reject(INVALID)); });
afterEach(() => { vi.restoreAllMocks(); cleanup(); clearStoredSession(); window.localStorage.clear(); });

describe("the Customer | Zoiko staff switch", () => {
  it("Customer posts to /api/auth/login, Zoiko staff posts to /api/auth/staff/login", async () => {
    respond(() => Promise.resolve({ access_token: "a", refresh_token: "r", user: { role: "org_admin" } }));
    mount();
    type("Work email", "buyer@acme.example"); type("Password", "pw-123"); signIn("Log In");
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/auth/login", { method: "POST", body: { email: "buyer@acme.example", password: "pw-123" } }));
    cleanup(); vi.clearAllMocks(); respond(() => Promise.resolve({ access_token: "a", refresh_token: "r", user: { role: "super_admin" } }));
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Zoiko staff" }));
    type("Zoiko work email", "me@zoikogroup.com"); type("Staff password", "pw-456"); signIn("Sign in as Zoiko staff");
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/auth/staff/login", { method: "POST", body: { email: "me@zoikogroup.com", password: "pw-456" } }));
  });

  it("the staff option hides the customer sign-in providers and the register line; switching back restores them", () => {
    mount();
    expect(screen.getByRole("button", { name: /Continue with Google/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Zoiko staff" }));
    expect(screen.getByRole("heading", { name: "Zoiko staff sign-in" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Continue with Google/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Customer" }));
    expect(screen.getByRole("button", { name: /Continue with Google/ })).toBeInTheDocument();
  });

  it("/super-admin/login is the same page with Zoiko staff pre-selected", () => {
    mount("/super-admin/login");
    expect(screen.getByRole("button", { name: "Zoiko staff" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("heading", { name: "Zoiko staff sign-in" })).toBeInTheDocument();
  });

  it("Forgot password follows the selected option (customer reset vs staff reset)", () => {
    mount();
    expect(screen.getByRole("link", { name: "Forgot password?" })).toHaveAttribute("href", "/forgot-password");
    fireEvent.click(screen.getByRole("button", { name: "Zoiko staff" }));
    expect(screen.getByRole("link", { name: "Forgot your staff password?" })).toHaveAttribute("href", "/super-admin/forgot-password");
  });

  it("remembers the last-used option on this device, and still works when storage is unavailable", () => {
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Zoiko staff" }));
    expect(window.localStorage.getItem("zoiko_signin_account")).toBe("staff");
    cleanup();
    mount();
    expect(screen.getByRole("button", { name: "Zoiko staff" })).toHaveAttribute("aria-pressed", "true");
    cleanup();
    const realGet = Storage.prototype.getItem; const realSet = Storage.prototype.setItem;
    const spy = vi.spyOn(Storage.prototype, "getItem").mockImplementation(function (k) { if (k === "zoiko_signin_account") throw new Error("blocked"); return realGet.call(this, k); });
    const set = vi.spyOn(Storage.prototype, "setItem").mockImplementation(function (k, v) { if (k === "zoiko_signin_account") throw new Error("blocked"); return realSet.call(this, k, v); });
    mount();
    fireEvent.click(screen.getByRole("button", { name: "Zoiko staff" }));               // no throw
    expect(screen.getByRole("heading", { name: "Zoiko staff sign-in" })).toBeInTheDocument();
    spy.mockRestore(); set.mockRestore();
  });
});

describe("the staff-domain hint (domain only, never whether an account exists)", () => {
  it("shows under the email for a staff domain and the link switches to Zoiko staff", async () => {
    mount();
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/auth/login-options"));
    type("Work email", "someone@zoikogroup.com");
    expect(await screen.findByTestId("staff-email-hint")).toHaveTextContent("This looks like a Zoiko staff email. Signing in as staff? Switch to Zoiko staff.");
    fireEvent.click(screen.getByRole("button", { name: "Switch to Zoiko staff." }));
    expect(screen.getByRole("button", { name: "Zoiko staff" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByTestId("staff-email-hint")).toBeNull();
  });

  it("is not shown for a customer domain, and not before the domain list arrived", async () => {
    mount();
    type("Work email", "buyer@acme.example");
    await waitFor(() => expect(apiFetch).toHaveBeenCalled());
    expect(screen.queryByTestId("staff-email-hint")).toBeNull();
  });

  it("isStaffDomain looks at the domain only", () => {
    expect(isStaffDomain("A@ZoikoGroup.com ", ["zoikogroup.com"])).toBe(true);
    expect(isStaffDomain("a@evil-zoikogroup.com", ["zoikogroup.com"])).toBe(false);
    expect(isStaffDomain("zoikogroup.com", ["zoikogroup.com"])).toBe(false);
    expect(isStaffDomain("a@zoikogroup.com", [])).toBe(false);
  });

  it("a failed Customer sign-in with a staff-domain email adds the staff pointer; a customer email does not", async () => {
    mount();
    await waitFor(() => expect(apiFetch).toHaveBeenCalledWith("/api/auth/login-options"));
    await new Promise((r) => setTimeout(r, 0));
    type("Work email", "someone@zoikogroup.com"); type("Password", "nope"); signIn("Log In");
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password. Zoiko staff use the Zoiko staff option above."));
    cleanup(); mount();
    type("Work email", "buyer@acme.example"); type("Password", "nope"); signIn("Log In");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Invalid email or password."));
  });

  it("on the staff option the error is the plain message, unchanged", async () => {
    mount("/super-admin/login");
    type("Zoiko work email", "someone@zoikogroup.com"); type("Staff password", "nope"); signIn("Sign in as Zoiko staff");
    await waitFor(() => expect(screen.getByRole("alert").textContent).toBe("Invalid email or password."));
  });
});

describe("aborted requests are never uncaught errors", () => {
  it("an aborted login-options request is swallowed (no error shown, page works)", async () => {
    apiFetch.mockImplementation((path) => (path === "/api/auth/login-options" ? Promise.reject(Object.assign(new Error("signal is aborted without reason"), { name: "AbortError" })) : Promise.reject(INVALID)));
    mount();
    type("Work email", "someone@zoikogroup.com");
    await new Promise((r) => setTimeout(r, 0));
    expect(screen.queryByRole("alert")).toBeNull();
    expect(screen.queryByTestId("staff-email-hint")).toBeNull();
  });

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
