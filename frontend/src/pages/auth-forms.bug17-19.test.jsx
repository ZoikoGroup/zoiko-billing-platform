// BUG-17 / BUG-18: misspelled or impossible email domains are refused on
// register and forgot password. BUG-19: password spaces + strength meter.
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import ForgotPasswordPage from "./ForgotPasswordPage";
import RegisterPage from "./RegisterPage";
import RegistrationSuccessPage from "./RegistrationSuccessPage";
import { apiFetch } from "../api/client";
import { checkEmail, passwordProblem, passwordStrength } from "../utils/credential-rules";

vi.mock("../api/client", () => ({ apiFetch: vi.fn(), setSession: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ login: vi.fn() }) }));

beforeEach(() => {
  vi.clearAllMocks();
  apiFetch.mockImplementation((path) => Promise.resolve(
    path === "/api/auth/country-defaults" ? { countries: [{ name: "United States", currency: "USD" }] } : {},
  ));
});
const callsTo = (path) => apiFetch.mock.calls.filter(([p]) => p === path);
const submit = () => fireEvent.click(document.querySelector('button[type="submit"]'));

describe("credential rules", () => {
  it.each([["s@ggmail.com", "s@gmail.com"], ["s@gmaill.com", "s@gmail.com"], ["s@gmial.com", "s@gmail.com"],
    ["s@yahooo.com", "s@yahoo.com"], ["s@acme.con", "s@acme.com"], ["s@gmail.con", "s@gmail.com"]])(
    "suggests the right address for %s", (bad, good) => expect(checkEmail(bad)?.suggestion).toBe(good));
  it.each(["", "plain", "a@b", "a b@acme.com", "a@acme..com", "a@-acme.com", "x@g.com"])(
    "refuses %s", (v) => expect(checkEmail(v)).not.toBeNull());
  it.each(["s@gmail.com", "s@mail.com", "s@ymail.com", "s@x.com", "s@tcs.com", "a.b+c@zoikogroup.com", "s@acme.co.uk"])(
    "accepts %s", (v) => expect(checkEmail(v)).toBeNull());
  it("grades passwords", () => {
    expect(passwordProblem("S    11")).toMatch(/can't contain spaces/);
    expect(passwordStrength("").label).toBe("");
    expect(passwordStrength("abc").label).toBe("Weak");
    expect(passwordStrength("Password123").label).toBe("Weak");
    expect(passwordStrength("Zebra8Kite").label).toBe("Fair");
    expect(passwordStrength("Zebra8Kite!").label).toBe("Good");
    expect(passwordStrength("Zebra8Kite!Moon").label).toBe("Strong");
  });
});

describe("Forgot password (BUG-18)", () => {
  const type = (value) => fireEvent.change(screen.getByLabelText("Email address"), { target: { value } });

  it.each(["sjjsjsjsjsjsjss@g.com", "not-an-email", "a@b", ""])("stays on the form for %s", (bad) => {
    render(<MemoryRouter><ForgotPasswordPage /></MemoryRouter>);
    type(bad);
    submit();
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(callsTo("/api/auth/forgot-password")).toHaveLength(0);
    expect(screen.queryByText("Check your email")).toBeNull();
  });

  it("offers the corrected address and then sends it", async () => {
    render(<MemoryRouter><ForgotPasswordPage /></MemoryRouter>);
    type("s@ggmail.com");
    submit();
    fireEvent.click(screen.getByRole("button", { name: "s@gmail.com" }));
    expect(screen.queryByRole("alert")).toBeNull();
    submit();
    expect(await screen.findByText("Check your email")).toBeInTheDocument();
    expect(callsTo("/api/auth/forgot-password")[0][1].body).toEqual({ email: "s@gmail.com" });
  });
});

describe("Register (BUG-17, BUG-19)", () => {
  const set = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  function fill({ email = "jane@acme.com", password = "StrongPass123!" } = {}) {
    render(<MemoryRouter><RegisterPage /></MemoryRouter>);
    set(/Organization name/, "TCS"); set(/Admin name/, "Shreyas A"); set(/Admin email/, email);
    set(/^Password/, password); set(/Phone number/, "1111111111"); set(/^Address/, "1 Main St");
    set(/^Country/, "United States");
    fireEvent.click(screen.getByLabelText(/accept the Terms/));
  }

  it("refuses a misspelled email domain", () => {
    fill({ email: "s@ggmail.com" });
    submit();
    expect(screen.getByRole("alert")).toHaveTextContent("Did you mean s@gmail.com");
    expect(callsTo("/api/auth/register")).toHaveLength(0);
  });

  it("flags spaces in the password while typing and blocks submit", () => {
    fill({ password: "Strong Pass 11" });
    expect(screen.getByRole("alert")).toHaveTextContent("Password can't contain spaces.");
    submit();
    expect(callsTo("/api/auth/register")).toHaveLength(0);
  });

  it("shows password strength as it is typed", () => {
    fill({ password: "abc" });
    expect(screen.getByRole("status")).toHaveTextContent("Password strength: Weak");
    set(/^Password/, "Zebra8Kite!Moon");
    expect(screen.getByRole("status")).toHaveTextContent("Password strength: Strong");
  });

  it("registers with a valid email and password", async () => {
    fill();
    submit();
    await waitFor(() => expect(callsTo("/api/auth/register")).toHaveLength(1));
  });
});

it("the success page shows the real Zoiko Billing logo", () => {
  render(
    <MemoryRouter initialEntries={[{ pathname: "/register/success", state: { organizationName: "TCS", email: "s@tcs.com" } }]}>
      <RegistrationSuccessPage />
    </MemoryRouter>,
  );
  expect(screen.getByAltText("Zoiko Billing")).toHaveAttribute("src", "/zoiko-billing-logo-sm.png");
});
