import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter, Routes, Route } from "react-router-dom";

// ── Module mocks ─────────────────────────────────────────────────────────────
vi.mock("../api/client", () => ({
  apiFetch: vi.fn(),
  setSession: vi.fn(),
}));

const loginMock = vi.fn(() => Promise.resolve());
vi.mock("../context/AuthContext", () => ({
  useAuth: () => ({ login: loginMock }),
}));

import { apiFetch, setSession } from "../api/client";
import LoginPage from "./LoginPage";

const signInCalls = () => apiFetch.mock.calls;

function renderLogin() {
  return render(
    <MemoryRouter initialEntries={["/login"]}>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/dashboard" element={<div>SUPER ADMIN DASHBOARD</div>} />
        <Route
          path="/organization-admin/dashboard"
          element={<div>ORG ADMIN DASHBOARD</div>}
        />
      </Routes>
    </MemoryRouter>
  );
}

function fillForm({ email, password }) {
  if (email !== undefined) {
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: email },
    });
  }
  if (password !== undefined) {
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: password },
    });
  }
}

function submit() {
  fireEvent.click(screen.getByRole("button", { name: /^log in$/i }));
}

beforeEach(() => {
  vi.clearAllMocks();
});

// ── Frontend validation ──────────────────────────────────────────────────────

describe("LoginPage — client-side validation", () => {
  it("blocks submission and shows a field error when the email is empty", async () => {
    renderLogin();
    fillForm({ password: "SomePass123!" });
    submit();

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(signInCalls()).toHaveLength(0);
  });

  it("blocks submission for a malformed email address", async () => {
    renderLogin();
    fillForm({ email: "not-an-email", password: "SomePass123!" });
    submit();

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(signInCalls()).toHaveLength(0);
  });

  it("blocks submission for a whitespace-only email address", async () => {
    renderLogin();
    fillForm({ email: "   ", password: "SomePass123!" });
    submit();

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(signInCalls()).toHaveLength(0);
  });

  it("blocks submission and shows a field error when the password is empty", async () => {
    renderLogin();
    fillForm({ email: "user@example.com" });
    submit();

    expect(await screen.findByText("Enter your password.")).toBeInTheDocument();
    expect(signInCalls()).toHaveLength(0);
  });

  it("shows both field errors when everything is empty", async () => {
    renderLogin();
    submit();

    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    expect(signInCalls()).toHaveLength(0);
  });
});

// ── Request shape ────────────────────────────────────────────────────────────

describe("LoginPage — request payload", () => {
  it("sends a trimmed email and the untouched password", async () => {
    apiFetch.mockResolvedValue({
      access_token: "at",
      refresh_token: "rt",
      token_type: "bearer",
      user: { role: "org_admin", email: "user@example.com" },
    });
    renderLogin();
    fillForm({ email: "  user@example.com  ", password: "  padded-pass  " });
    submit();

    await waitFor(() => expect(signInCalls()).toHaveLength(1));
    const [path, opts] = signInCalls()[0];
    expect(path).toBe("/api/auth/login");
    expect(opts.method).toBe("POST");
    expect(opts.body.email).toBe("user@example.com");
    // Password is transmitted exactly as typed — never trimmed or altered.
    expect(opts.body.password).toBe("  padded-pass  ");
  });
});

describe("LoginPage — where each role lands (items 294 and 303)", () => {
  it.each([
    ["finance_approver", undefined, "MY WORK"], ["finance_approver", "/billing", "MY WORK"],            // not "back to" the revenue dashboard
    ["finance_approver", "/billing/settings", "MY WORK"], ["finance_approver", "/billing/credit-notes", "CREDIT NOTES"],
    ["org_admin", undefined, "ORG ADMIN DASHBOARD"],
  ])("%s who came from %s sees %s", async (role, from, page) => {
    apiFetch.mockResolvedValue({ access_token: "at", refresh_token: "rt", token_type: "bearer", user: { role, email: "user@example.com" } });
    render(
      <MemoryRouter initialEntries={[{ pathname: "/login", state: from ? { from: { pathname: from } } : null }]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/billing/my-work" element={<div>MY WORK</div>} />
          <Route path="/billing/credit-notes" element={<div>CREDIT NOTES</div>} />
          <Route path="/organization-admin/dashboard" element={<div>ORG ADMIN DASHBOARD</div>} />
          <Route path="*" element={<div>SOMEWHERE ELSE</div>} />
        </Routes>
      </MemoryRouter>);
    fillForm({ email: "user@example.com", password: "SomePass123!" });
    submit();
    expect(await screen.findByText(page)).toBeInTheDocument();
  });
});

// ── Error categorization ─────────────────────────────────────────────────────

describe("LoginPage — API error categorization", () => {
  it.each([401, 403])("shows invalid credentials for a %i auth rejection", async (status) => {
    apiFetch.mockRejectedValue(
      Object.assign(new Error("Invalid email or password."), { status, serverDetail: "Invalid email or password." })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "wrong-pass" });
    submit();

    expect(await screen.findByText("Invalid email or password.")).toBeInTheDocument();
  });

  it("does not mask an account-state 401 (suspended org) as bad credentials", async () => {
    apiFetch.mockRejectedValue(
      Object.assign(new Error("Your organization has been suspended. Please contact support."), {
        status: 401,
        serverDetail: "Your organization has been suspended. Please contact support.",
      })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "whatever" });
    submit();

    expect(
      await screen.findByText("Your organization has been suspended. Please contact support.")
    ).toBeInTheDocument();
  });

  it("shows the server-error copy for a 5xx response", async () => {
    apiFetch.mockRejectedValue(
      Object.assign(new Error("Request failed (500)"), { status: 500, serverDetail: undefined })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "SomePass123!" });
    submit();

    expect(
      await screen.findByText("We couldn't sign you in right now. Please try again.")
    ).toBeInTheDocument();
  });

  it("shows the rate-limit copy for a 429 response", async () => {
    apiFetch.mockRejectedValue(
      Object.assign(new Error("Request failed (429)"), { status: 429 })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "SomePass123!" });
    submit();

    expect(
      await screen.findByText("Too many sign-in attempts. Please wait a minute and try again.")
    ).toBeInTheDocument();
  });

  it("shows the network-failure copy when the request cannot connect", async () => {
    apiFetch.mockRejectedValue(
      Object.assign(new Error("Network request failed."), { status: 0, network: true })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "SomePass123!" });
    submit();

    expect(
      await screen.findByText("Unable to connect. Check your internet connection and try again.")
    ).toBeInTheDocument();
  });

  it("shows the server-error copy for a malformed (session-less) 2xx response", async () => {
    apiFetch.mockResolvedValue({ detail: "unexpected" });
    renderLogin();
    fillForm({ email: "user@example.com", password: "SomePass123!" });
    submit();

    expect(
      await screen.findByText("We couldn't sign you in right now. Please try again.")
    ).toBeInTheDocument();
    expect(setSession).not.toHaveBeenCalled();
  });
});

// ── Success flow ─────────────────────────────────────────────────────────────

describe("LoginPage — successful authentication", () => {
  const successPayload = {
    access_token: "access-123",
    refresh_token: "refresh-456",
    token_type: "bearer",
    user: { role: "org_admin", email: "user@example.com" },
  };

  it("persists the session and redirects to the role's default page", async () => {
    apiFetch.mockResolvedValue(successPayload);
    renderLogin();
    fillForm({ email: "user@example.com", password: "CorrectPass123!" });
    submit();

    expect(await screen.findByText("ORG ADMIN DASHBOARD")).toBeInTheDocument();
    expect(setSession).toHaveBeenCalledWith(successPayload);
    expect(loginMock).toHaveBeenCalledWith(successPayload.user);
  });

  it("clears any previous error banner on a subsequent attempt", async () => {
    apiFetch.mockRejectedValueOnce(Object.assign(new Error("x"), { status: 401 }));
    renderLogin();
    fillForm({ email: "user@example.com", password: "wrong" });
    submit();
    expect(await screen.findByText("Invalid email or password.")).toBeInTheDocument();

    apiFetch.mockResolvedValueOnce(successPayload);
    submit();
    await waitFor(() =>
      expect(screen.queryByText("Invalid email or password.")).not.toBeInTheDocument()
    );
  });
});

// ── Button behavior ──────────────────────────────────────────────────────────

describe("LoginPage — Sign In button states", () => {
  it("disables the button with a loading label while authenticating, re-enables afterwards", async () => {
    let resolveLogin;
    apiFetch.mockImplementation(
      () => new Promise((resolve) => { resolveLogin = resolve; })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "SomePass123!" });

    submit();
    const btn = screen.getByRole("button", { name: /signing in/i });
    expect(btn).toBeDisabled();

    resolveLogin({
      access_token: "a", refresh_token: "r", token_type: "bearer",
      user: { role: "org_admin" },
    });
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^log in$/i })).toBeEnabled()
    );
  });

  it("re-enables the button after a failure so the user can retry", async () => {
    let rejectLogin;
    apiFetch.mockImplementation(
      () => new Promise((_resolve, reject) => { rejectLogin = reject; })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "wrong" });

    submit();
    expect(screen.getByRole("button", { name: /signing in/i })).toBeDisabled();

    rejectLogin(Object.assign(new Error("Invalid email or password."), { status: 401 }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: /^log in$/i })).toBeEnabled()
    );
    expect(await screen.findByText("Invalid email or password.")).toBeInTheDocument();
  });

  it("ignores duplicate submissions while a request is already in flight", async () => {
    let resolveLogin;
    apiFetch.mockImplementation(
      () => new Promise((resolve) => { resolveLogin = resolve; })
    );
    renderLogin();
    fillForm({ email: "user@example.com", password: "SomePass123!" });

    const btn = screen.getByRole("button", { name: /^log in$/i });
    fireEvent.click(btn);
    fireEvent.click(btn); // rapid second click before re-render

    resolveLogin({
      access_token: "a", refresh_token: "r", token_type: "bearer",
      user: { role: "org_admin" },
    });
    await waitFor(() => expect(loginMock).toHaveBeenCalled());
    expect(signInCalls()).toHaveLength(1);
  });
});

// ── Password visibility ──────────────────────────────────────────────────────

describe("LoginPage — password field", () => {
  it("masks by default and toggles visibility with the eye control", () => {
    renderLogin();
    const pw = screen.getByLabelText("Password");
    expect(pw).toHaveAttribute("type", "password");

    fireEvent.click(screen.getByRole("button", { name: "Show password" }));
    expect(pw).toHaveAttribute("type", "text");

    fireEvent.click(screen.getByRole("button", { name: "Hide password" }));
    expect(pw).toHaveAttribute("type", "password");
  });

  it("never places the password value into the DOM as visible text", () => {
    renderLogin();
    fillForm({ password: "secret-value" });
    expect(document.body.textContent).not.toContain("secret-value");
  });
});

// ── Layout (redesign) ────────────────────────────────────────────────────────

describe("LoginPage — layout", () => {
  it("shows the brand artwork with its text available to screen readers", () => {
    const { container } = renderLogin();
    const img = container.querySelector('img[src="/login-hero.webp"]');
    expect(img).toBeInTheDocument();
    expect(img).toHaveAttribute("alt", "");
    expect(screen.getByText("Billing clarity. From invoice to payment.")).toBeInTheDocument();
  });

  it("offers Login / Register / Reset Password tabs and the four sign-in options", () => {
    renderLogin();
    const tabs = screen.getByRole("navigation", { name: "Account" });
    expect(tabs).toHaveTextContent("Login");
    expect(screen.getAllByRole("link", { name: "Register" })[0]).toHaveAttribute("href", "/register");
    expect(screen.getByRole("link", { name: "Reset Password" })).toHaveAttribute("href", "/forgot-password");
    for (const name of [/microsoft/i, /google/i, /apple/i, /company sso/i]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
  });

  it("says a provider without a backend flow isn't available instead of acting as a dead control", () => {
    renderLogin();
    fireEvent.click(screen.getByRole("button", { name: /continue with microsoft/i }));
    expect(screen.getByRole("alert")).toHaveTextContent(/microsoft sign-in isn't available yet/i);
    fireEvent.click(screen.getByRole("button", { name: /company sso/i }));
    expect(screen.getByRole("alert")).toHaveTextContent(/company sso isn't set up/i);
  });

  it("keeps the session for this tab only when Remember me is unticked", async () => {
    apiFetch.mockResolvedValue({ access_token: "a", refresh_token: "r", user: { role: "org_admin" } });
    renderLogin();
    fireEvent.click(screen.getByLabelText(/remember me/i));
    fillForm({ email: "user@example.com", password: "CorrectPass123!" });
    submit();
    await waitFor(() => expect(setSession).toHaveBeenCalledWith(expect.any(Object), { persist: false }));
  });

  it("fits one viewport on desktop while the form column can still scroll", () => {
    const { container } = renderLogin();
    const root = container.firstElementChild;
    // Below lg the whole page scrolls; only from lg up is the root pinned.
    expect(root.className).toMatch(/min-h-dvh/);
    expect(root.className).not.toMatch(/(^|\s)(h-screen|h-dvh|overflow-hidden)(\s|$)/);
    expect(root.className).toMatch(/lg:h-dvh/);
    expect(container.querySelector("main").className).toMatch(/lg:overflow-y-auto/);
  });
});
