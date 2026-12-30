import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import RegisterPage from "./RegisterPage";
import { apiFetch } from "../api/client";

vi.mock("../api/client", () => ({ apiFetch: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({ login: vi.fn() }) }));
const mockNavigate = vi.fn();
vi.mock("react-router-dom", async () => ({
  ...(await vi.importActual("react-router-dom")),
  useNavigate: () => mockNavigate,
}));

function fillForm() {
  const set = (label, value) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
  set(/Organization name/, "Acme Inc.");
  set(/Admin name/, "Jane Doe");
  set(/Admin email/, "jane@acme.test");
  set(/^Password/, "StrongPass123!");
  set(/Phone number/, "+1 555 123 4567");
  set(/^Address/, "1 Main St");
  set(/^Country/, "United States");
  fireEvent.click(screen.getByLabelText(/accept the Terms/));
}

const submit = () => fireEvent.click(document.querySelector('button[type="submit"]'));

beforeEach(() => {
  vi.clearAllMocks();
  apiFetch.mockImplementation((path) =>
    path === "/api/auth/country-defaults"
      ? Promise.resolve({ countries: [{ name: "United States", currency: "USD" }] })
      : Promise.resolve({ message: "Check your email to continue." }),
  );
});

const renderPage = () => render(<MemoryRouter><RegisterPage /></MemoryRouter>);

describe("RegisterPage", () => {
  it("shows every self-serve plan with its limits, and Enterprise as contact-only", () => {
    renderPage();
    for (const name of ["Essentials", "Professional", "Business"]) {
      expect(screen.getByRole("heading", { name })).toBeInTheDocument();
    }
    expect(screen.getAllByText("$49").length).toBeGreaterThan(0);
    // limits per plan: Essentials 5 seats / 100 customers, Professional 1,000 customers, Business 10,000 customers
    expect(screen.getAllByText("Customers").length).toBeGreaterThan(0);
    expect(screen.getAllByText("1,000").length).toBeGreaterThan(0);
    expect(screen.getAllByText("10,000").length).toBeGreaterThan(0);
    expect(screen.getAllByText("100").length).toBeGreaterThan(0);
    // Features that don't exist in the product yet are not advertised.
    expect(screen.queryByText(/API requests/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Webhook endpoints/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Legal entities/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Single sign-on/)).not.toBeInTheDocument();
    expect(screen.getByText(/Need Enterprise\?/)).toBeInTheDocument();
  });

  it("is light-themed (no dark page background)", () => {
    const { container } = renderPage();
    const root = container.firstChild;
    expect(root.className).toMatch(/bg-slate-50/);
    expect(root.style.colorScheme).toBe("light");
  });

  it("defaults to the 14-day Essentials trial and registers with start_mode=trial", async () => {
    renderPage();
    expect(screen.getByRole("button", { name: /Start my 14-day free trial/ })).toBeInTheDocument();
    fillForm();
    submit();

    await waitFor(() => expect(mockNavigate).toHaveBeenCalled());
    const call = apiFetch.mock.calls.find(([p]) => p === "/api/auth/register");
    expect(call[1].body).toMatchObject({ intended_plan: "essentials", start_mode: "trial" });
    // item 316: the same page for every email; the emailed link creates the account
    expect(mockNavigate).toHaveBeenCalledTimes(1);
    expect(mockNavigate).toHaveBeenCalledWith("/register/check-email", { state: { email: "jane@acme.test" } });
  });

  it("buy-now registers the chosen plan and the payment waits for the emailed link", async () => {
    apiFetch.mockImplementation((path) =>
      path === "/api/auth/country-defaults"
        ? Promise.resolve({ countries: [] })
        : Promise.resolve({ message: "Check your email to continue." }),
    );
    renderPage();
    fireEvent.click(screen.getByRole("radio", { name: /Buy a plan now/ }));
    fireEvent.click(screen.getByRole("radio", { name: "Business plan" }));
    expect(screen.getByRole("button", { name: /Create account & pay \$399/ })).toBeInTheDocument();
    fillForm();
    submit();

    await waitFor(() => expect(mockNavigate).toHaveBeenCalledWith("/register/check-email", expect.anything()));
    const call = apiFetch.mock.calls.find(([p]) => p === "/api/auth/register");
    expect(call[1].body).toMatchObject({ intended_plan: "business", start_mode: "paid" });
  });

  it("shows the server error and stays on the page when registration fails", async () => {
    apiFetch.mockImplementation((path) =>
      path === "/api/auth/country-defaults"
        ? Promise.resolve({ countries: [] })
        : Promise.reject(new Error("Check the phone number")),
    );
    renderPage();
    fillForm();
    submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("Check the phone number");
    expect(mockNavigate).not.toHaveBeenCalled();
  });
});

describe("BUG-32 trial limits on the registration page", () => {
  it("states the trial allowance for a trial, and only the plan limits when buying", () => {
    renderPage();
    expect(screen.getByText(/up to 5 each of customers, invoices, products/)).toBeInTheDocument();
    expect(screen.getAllByText("5 during trial")).toHaveLength(3);
    fireEvent.click(screen.getByRole("radio", { name: /Buy a plan now/ }));
    expect(screen.queryByText("5 during trial")).not.toBeInTheDocument();
  });
});

describe("BUG-37 / BUG-38 registration input rules", () => {
  it("phone takes no letters, and a symbol in the organization name blocks sign-up", () => {
    renderPage();
    fillForm();
    fireEvent.change(screen.getByLabelText(/Phone number/), { target: { value: "+1 555 abc 123 4567" } });
    expect(screen.getByLabelText(/Phone number/).value).not.toMatch(/[a-z]/i);
    fireEvent.change(screen.getByLabelText(/Organization name/), { target: { value: "Acme #1" } });
    expect(screen.getByText(/can't contain emojis or symbols/)).toBeInTheDocument();
    submit();
    expect(apiFetch.mock.calls.some(([p]) => p === "/api/auth/register")).toBe(false);
  });
});
