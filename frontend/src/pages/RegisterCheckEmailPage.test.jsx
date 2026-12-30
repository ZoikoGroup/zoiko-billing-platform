import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { apiFetch } from "../api/client";
import RegisterCheckEmailPage, { RegisterConfirmPage } from "./RegisterCheckEmailPage";

vi.mock("../api/client", () => ({ apiFetch: vi.fn() }));
vi.mock("../context/AuthContext", () => ({ useAuth: () => ({}) }));
const go = vi.fn();
vi.mock("react-router-dom", async () => ({ ...(await vi.importActual("react-router-dom")), useNavigate: () => go }));
beforeEach(() => vi.clearAllMocks());
const at = (Page, entry) => render(<MemoryRouter initialEntries={[entry]}><Page /></MemoryRouter>);

describe("item 316: sign-up is finished from the email", () => {
  it("says to check the email, and nothing about an existing account", () => {
    at(RegisterCheckEmailPage, { pathname: "/register/check-email", state: { email: "jane@acme.test" } });
    expect(screen.getByRole("heading", { name: "Check your email to continue" })).toBeInTheDocument();
    expect(screen.getByText("jane@acme.test")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/already (has|registered|exists)/i);
  });
  it("without an email it goes back to the form", () => {
    at(RegisterCheckEmailPage, "/register/check-email");
    expect(go).toHaveBeenCalledWith("/register", { replace: true });
  });
  it("creates nothing until the button is pressed, then opens the success page", async () => {
    apiFetch.mockResolvedValue({ organization_name: "Acme", start_mode: "trial", intended_plan: "essentials", trial_ends_at: "2027-01-13", user: { email: "jane@acme.test" } });
    at(RegisterConfirmPage, "/register/confirm#token=abc-_1==");
    expect(apiFetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(go).toHaveBeenCalledWith("/register/success", { replace: true, state: {
      organizationName: "Acme", email: "jane@acme.test", startMode: "trial", planName: "Essentials", trialEndsAt: "2027-01-13" } }));
    expect(apiFetch).toHaveBeenCalledWith("/api/auth/register/confirm", expect.objectContaining({ method: "POST", body: { token: "abc-_1==" } }));
  });
  it("a bought plan goes on to its payment", async () => {
    apiFetch.mockResolvedValue({ start_mode: "paid", payment_token: "tok" });
    at(RegisterConfirmPage, "/register/confirm#token=abc");
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(go).toHaveBeenCalledWith("/platform-invoice/tok/checkout", { replace: true }));
  });
  it("says what is wrong with an old or a broken link", async () => {
    apiFetch.mockRejectedValue(new Error("This link is not valid or has expired. Register again to get a new one."));
    const { unmount } = at(RegisterConfirmPage, "/register/confirm#token=abc");
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("has expired");
    unmount();
    at(RegisterConfirmPage, "/register/confirm");
    expect(screen.getByRole("alert")).toHaveTextContent("not complete");
    expect(screen.queryByRole("button", { name: "Create account" })).toBeNull();
  });
});
