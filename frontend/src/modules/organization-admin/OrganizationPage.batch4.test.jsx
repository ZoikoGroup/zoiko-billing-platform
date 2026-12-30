import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";

// B4-11: typing in Edit Organization lost focus after every character
// (EditField was declared inside the page body and remounted each render).
// B4-12: Connect Stripe failed on click when Connect isn't configured.
// B4-13: dialog semantics, validation, and no Edit for billing admins.

const m = vi.hoisted(() => ({
  details: vi.fn(), update: vi.fn(), status: vi.fn(), onboarding: vi.fn(), role: { value: "org_admin" },
}));
vi.mock("../../service/orgAdminService", () => ({
  getOrganizationDetails: (...a) => m.details(...a),
  updateOrganizationDetails: (...a) => m.update(...a),
}));
vi.mock("../../service/billingService", () => ({
  stripeConnectApi: {
    getStatus: (...a) => m.status(...a), getOnboardingUrl: (...a) => m.onboarding(...a),
    sync: vi.fn(), disconnect: vi.fn(), completeOAuth: vi.fn(),
  },
}));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ user: { role: m.role.value } }) }));

import OrgAdminOrganizationPage, { validateOrgForm } from "./OrganizationPage";

const org = { name: "Acme Org", code: "ACME", status: "active", currency: "INR", timezone: "UTC", industry: "", address: "" };

beforeEach(() => {
  vi.clearAllMocks();
  m.role.value = "org_admin";
  m.details.mockResolvedValue(org);
  m.update.mockResolvedValue({});
  m.status.mockResolvedValue({ connected: false, status: "pending_onboarding", environment: "test", connect_configured: true });
});
afterEach(() => cleanup());

const openEdit = async () => {
  render(<OrgAdminOrganizationPage />);
  fireEvent.click(await screen.findByRole("button", { name: /edit organization/i }));
  return screen.getByRole("dialog", { name: /edit organization/i });
};

describe("B4-11 Edit Organization typing", () => {
  it("keeps the same input (and focus) across keystrokes in the custom industry box", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("Industry"), { target: { value: "__other__" } });
    const other = screen.getByLabelText("Specify industry");
    other.focus();
    let typed = "";
    for (const ch of "Aero") {
      typed += ch;
      fireEvent.change(screen.getByLabelText("Specify industry"), { target: { value: typed } });
      // A remounted input is a different DOM node and would have dropped focus.
      expect(screen.getByLabelText("Specify industry")).toBe(other);
    }
    expect(other).toHaveValue("Aero");
    expect(document.activeElement).toBe(other);
  });
});

describe("B4-13 Edit Organization dialog", () => {
  it("validates the name with the backend rule instead of surfacing a raw 422", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("Organization Name"), { target: { value: "   " } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    expect(await screen.findByText("Organization name is required.")).toBeInTheDocument();
    expect(m.update).not.toHaveBeenCalled();
  });

  it("Escape closes the dialog", async () => {
    await openEdit();
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });

  it("billing admins get a read-only view (no Edit organization)", async () => {
    m.role.value = "billing_admin";
    render(<OrgAdminOrganizationPage />);
    expect(await screen.findByText("Organization details")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /edit organization/i })).toBeNull();
  });

  it("validateOrgForm mirrors the backend currency rule", () => {
    expect(validateOrgForm({ name: "A", currency: "US" }).currency).toBeTruthy();
    expect(validateOrgForm({ name: "A", currency: "usd" })).toEqual({});
    expect(validateOrgForm({ name: "A", currency: "" })).toEqual({});
  });
});

describe("B4-12 Connect Stripe availability", () => {
  it("Connect is disabled with an explanation when the platform hasn't enabled Connect", async () => {
    m.status.mockResolvedValue({ connected: false, status: "pending_onboarding", environment: "test", connect_configured: false });
    render(<OrgAdminOrganizationPage />);
    expect(await screen.findByText(/Stripe Connect isn't available on this platform yet/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /connect stripe/i })).toBeDisabled();
    expect(m.onboarding).not.toHaveBeenCalled();
  });

  it("Connect stays available when configured", async () => {
    render(<OrgAdminOrganizationPage />);
    await waitFor(() => expect(screen.getByRole("button", { name: /connect stripe/i })).toBeEnabled());
  });
});

describe("BUG-24 reloading with unsaved organization changes", () => {
  const reloadAsks = () => {
    const e = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(e);
    return e.defaultPrevented;
  };

  it("asks only while there are unsaved changes", async () => {
    await openEdit();
    expect(reloadAsks()).toBe(false);
    fireEvent.change(screen.getByLabelText("City"), { target: { value: "Bangalore" } });
    expect(reloadAsks()).toBe(true);
    fireEvent.change(screen.getByLabelText("City"), { target: { value: "" } });
    expect(reloadAsks()).toBe(false);
  });

  it("stops asking once the changes are saved", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("City"), { target: { value: "Bangalore" } });
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(m.update).toHaveBeenCalledWith({ city: "Bangalore" });
    await waitFor(() => expect(reloadAsks()).toBe(false));
  });

  it("stops asking once the changes are discarded", async () => {
    await openEdit();
    fireEvent.change(screen.getByLabelText("City"), { target: { value: "Bangalore" } });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() => expect(reloadAsks()).toBe(false));
  });
});

describe("BUG-34 Edit Organization sits above the top bar", () => {
  it("is rendered outside the page's isolated layer, above the top bar's z-50", async () => {
    const { container } = render(<OrgAdminOrganizationPage />);
    fireEvent.click(await screen.findByRole("button", { name: /edit organization/i }));
    const dialog = screen.getByRole("dialog", { name: /edit organization/i });
    expect(container.contains(dialog)).toBe(false);
    const root = dialog.closest(".org-dash-portal");
    expect(root.parentElement).toBe(document.body);
    const overlay = dialog.closest(".modal-overlay");
    expect(Number(getComputedStyle(overlay).zIndex)).toBeGreaterThan(50);
    expect(getComputedStyle(root).isolation).not.toBe("isolate");
  });
});

describe("BUG-37 / BUG-38 Edit Organization input rules", () => {
  it("letters never appear in Phone", async () => {
    await openEdit();
    const phone = screen.getByLabelText("Phone");
    fireEvent.change(phone, { target: { value: "1234567891sssssssss" } });
    expect(phone).toHaveValue("1234567891");
  });

  it.each(["Zoiko Test Org QA@@@@###", "Zoiko Test Org QA\u{1F602}\u{1F60A}"])("%s is refused while typing and not saved", async (name) => {
    await openEdit();
    const field = screen.getByLabelText("Organization Name");
    fireEvent.change(field, { target: { value: name } });
    expect(screen.getByText(/can't contain emojis or symbols/)).toBeInTheDocument();
    expect(field).toHaveAttribute("aria-invalid", "true");
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    expect(m.update).not.toHaveBeenCalled();
    fireEvent.change(field, { target: { value: "Smith & Co. (UK) Ltd" } });
    expect(screen.queryByText(/can't contain emojis or symbols/)).not.toBeInTheDocument();
  });

  it("a name saved before the rule doesn't block other changes", () => {
    const old = { name: "Old @ Name", city: "Pune" };
    expect(validateOrgForm({ ...old, city: "Mumbai" }, old)).toEqual({});
    expect(validateOrgForm({ ...old, name: "New @ Name" }, old).name).toMatch(/emojis or symbols/);
  });
});

describe("BUG-39 organization email", () => {
  const typeEmail = (value) => {
    const field = screen.getByLabelText("Email");
    fireEvent.change(field, { target: { value } });
    fireEvent.blur(field);
    return field;
  };

  it.each([["shreyasa@", /valid email address/], ["shreyasa@ggmail.com", /Did you mean shreyasa@gmail\.com/], ["shreyasa@g.com", /not a valid email domain/]])(
    "%s is refused on leaving the field and not saved", async (value, message) => {
      await openEdit();
      const field = typeEmail(value);
      expect(screen.getByText(message)).toBeInTheDocument();
      expect(field).toHaveAttribute("aria-invalid", "true");
      fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
      expect(m.update).not.toHaveBeenCalled();
    });

  it("a domain the server says takes no mail is shown on the Email field", async () => {
    const text = "Email addresses at ggg.com can't receive mail. Check the address and try again.";
    m.update.mockRejectedValueOnce(Object.assign(new Error(text), { status: 400 }));
    await openEdit();
    const field = typeEmail("shreyasa@ggg.com");
    fireEvent.click(screen.getByRole("button", { name: /save changes/i }));
    expect(await screen.findByText(text)).toHaveAttribute("id", "org-edit-email-error");
    expect(field).toHaveValue("shreyasa@ggg.com");
  });
});

describe("item 333: what is missing", () => {
  it("lists each missing detail; a click opens the editor on that field, and an empty value says Not set", async () => {
    m.details.mockResolvedValue({ ...org, email: "hello@example.com" });
    render(<OrgAdminOrganizationPage />);
    const list = await screen.findByRole("list", { name: /details missing/ });
    expect([...list.querySelectorAll("li")].map((l) => l.textContent)).toEqual(expect.arrayContaining(["Phone", "Tax ID"]));
    expect([...list.querySelectorAll("li")].map((l) => l.textContent)).not.toContain("Email");
    expect(screen.getAllByText("Not set").length).toBeGreaterThan(3);
    fireEvent.click(screen.getByRole("button", { name: "Phone" }));
    await waitFor(() => expect(screen.getByLabelText("Phone")).toHaveFocus());
    expect(screen.getByLabelText("Phone")).toHaveAccessibleDescription(/Not set/);
    fireEvent.change(screen.getByLabelText("Phone"), { target: { value: "+15550100000" } });
    expect(screen.getByLabelText("Phone")).not.toHaveAccessibleDescription(/Not set/);
  });

  it("someone who can't edit sees the names, without links", async () => {
    m.role.value = "billing_admin";
    render(<OrgAdminOrganizationPage />);
    expect(await screen.findByRole("list", { name: /details missing/ })).toHaveTextContent("Tax ID");
    expect(screen.queryByRole("button", { name: "Tax ID" })).toBeNull();
  });
});
