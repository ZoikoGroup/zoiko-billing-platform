import React from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";

import { axe } from "../../test/a11y";

const api = vi.hoisted(() => ({ list: vi.fn(), preview: vi.fn(), toggle: vi.fn() }));
vi.mock("../../service/emailTemplateService", () => ({
  listEmailTemplates: api.list, previewEmailTemplate: api.preview, toggleEmailTemplate: api.toggle,
  emailTemplateHref: (id) => `/super-admin/email-templates?template=${id}`,
}));

import EmailTemplatesPage, { ALWAYS_ON } from "./EmailTemplatesPage";
import { PreviewTemplateDialog, ToggleTemplateDialog } from "./EmailTemplateDialogs";

const PAST_DUE_NOTE = "Sent to your tenants' customers. Turn on only after tenants agree.";
const ITEMS = [
  { template_id: "ZB-SEC-003", name: "Password reset requested", family: "SEC", recipient_type: "staff_and_tenant", recipient_label: "Staff and tenant users",
    branding: "zoiko_billing", branding_label: "Zoiko Billing", enabled: true, always_on: true, default_off: false, note: ALWAYS_ON, changed_by: null, changed_at: null },
  { template_id: "ZB-INV-013", name: "Invoice overdue reminder", family: "INV", recipient_type: "tenant_customers", recipient_label: "Tenant's customers",
    branding: "organisation", branding_label: "Organisation", enabled: false, always_on: false, default_off: true, note: PAST_DUE_NOTE, changed_by: null, changed_at: null },
  { template_id: "ZB-COM-003", name: "Zoiko Billing trial ending", family: "COM", recipient_type: "tenant", recipient_label: "Tenant",
    branding: "organisation", branding_label: "Organisation", enabled: true, always_on: false, default_off: false, note: null,
    changed_by: "Sam Admin", changed_at: "2026-12-24T09:00:00" },
];
const LIST = (canManage = true) => ({
  items: ITEMS, total: ITEMS.length, families: ["COM", "INV", "SEC"], can_manage: canManage,
  recipient_types: [{ value: "staff", label: "Zoiko staff" }, { value: "tenant", label: "Tenant" }, { value: "tenant_customers", label: "Tenant's customers" },
    { value: "staff_and_tenant", label: "Staff and tenant users" }],
});

const show = (path = "/super-admin/email-templates") => render(
  <MemoryRouter initialEntries={[path]}><Routes><Route path="/super-admin/email-templates" element={<EmailTemplatesPage />} /></Routes></MemoryRouter>,
);
const rowOf = (id) => screen.getByTestId(`template-row-${id}`).closest("tr");

beforeEach(() => {
  api.list.mockReset().mockResolvedValue(LIST());
  api.preview.mockReset();
  api.toggle.mockReset().mockResolvedValue({});
});
afterEach(() => cleanup());

describe("Email templates page", () => {
  it("lists id, name, family, recipient, branding, status and last change", async () => {
    show();
    await screen.findByTestId("template-row-ZB-COM-003");
    const row = rowOf("ZB-COM-003");
    expect(within(row).getByText("COM")).toBeInTheDocument();
    expect(within(row).getByText("Tenant")).toBeInTheDocument();
    expect(within(row).getByText("Organisation")).toBeInTheDocument();
    expect(within(row).getByText("On")).toBeInTheDocument();
    expect(within(row).getByText(/Sam Admin/)).toBeInTheDocument();
  });

  it("shows the past due notice as Off by default with its note", async () => {
    show();
    const row = (await screen.findByTestId("template-row-ZB-INV-013")).closest("tr");
    expect(within(row).getByText("Off")).toBeInTheDocument();
    expect(within(row).getByText(PAST_DUE_NOTE)).toBeInTheDocument();
    expect(within(row).getByText("Off by default")).toBeInTheDocument();
  });

  it("security templates show a lock and no switch", async () => {
    show();
    await screen.findByTestId("template-row-ZB-SEC-003");
    expect(screen.getByTestId("always-on-ZB-SEC-003")).toHaveTextContent(ALWAYS_ON);
    expect(within(rowOf("ZB-SEC-003")).queryByRole("switch")).toBeNull();
  });

  it("filters by search, family, status and recipient", async () => {
    show();
    await screen.findByTestId("template-row-ZB-COM-003");
    fireEvent.change(screen.getByLabelText("Search templates"), { target: { value: "trial" } });
    expect(screen.queryByTestId("template-row-ZB-INV-013")).toBeNull();
    fireEvent.change(screen.getByLabelText("Search templates"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Filter by family"), { target: { value: "INV" } });
    expect(screen.getByTestId("template-row-ZB-INV-013")).toBeInTheDocument();
    expect(screen.queryByTestId("template-row-ZB-COM-003")).toBeNull();
    fireEvent.change(screen.getByLabelText("Filter by family"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Filter by status"), { target: { value: "off" } });
    expect(screen.getByTestId("template-row-ZB-INV-013")).toBeInTheDocument();
    expect(screen.queryByTestId("template-row-ZB-SEC-003")).toBeNull();
    fireEvent.change(screen.getByLabelText("Filter by status"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Filter by recipient"), { target: { value: "staff_and_tenant" } });
    expect(screen.getByTestId("template-row-ZB-SEC-003")).toBeInTheDocument();
    expect(screen.queryByTestId("template-row-ZB-COM-003")).toBeNull();
  });

  it("opens on one template from a link (?template=)", async () => {
    show("/super-admin/email-templates?template=ZB-INV-013");
    expect(await screen.findByTestId("template-row-ZB-INV-013")).toBeInTheDocument();
    expect(screen.queryByTestId("template-row-ZB-COM-003")).toBeNull();
    expect(screen.getByLabelText("Search templates")).toHaveValue("ZB-INV-013");
  });

  it("switching needs a reason of at least 10 characters, then saves and reloads", async () => {
    show();
    await screen.findByTestId("template-row-ZB-COM-003");
    fireEvent.click(within(rowOf("ZB-COM-003")).getByRole("switch"));
    expect(await screen.findByText("Turn off ZB-COM-003?")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "too short" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(await screen.findByText("Give a reason of at least 10 characters.")).toBeInTheDocument();
    expect(api.toggle).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText(/Reason/), { target: { value: "  Copy is being reviewed  " } });
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    await waitFor(() => expect(api.toggle).toHaveBeenCalledWith("ZB-COM-003", false, "Copy is being reviewed", {}));
    expect(await screen.findByText("ZB-COM-003 is now off.")).toBeInTheDocument();
    expect(api.list).toHaveBeenCalledTimes(2);
  });

  it("asks for an authenticator code when the server requires step-up, then retries with it", async () => {
    api.toggle.mockRejectedValueOnce({ code: "TAX_REGISTRY_STEP_UP_REQUIRED", message: "MFA step-up is required" }).mockResolvedValueOnce({});
    show();
    await screen.findByTestId("template-row-ZB-COM-003");
    fireEvent.click(within(rowOf("ZB-COM-003")).getByRole("switch"));
    fireEvent.change(await screen.findByLabelText(/Reason/), { target: { value: "Copy is being reviewed" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    fireEvent.change(await screen.findByLabelText(/Authenticator code/), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(api.toggle).toHaveBeenLastCalledWith("ZB-COM-003", false, "Copy is being reviewed", { code: "123456" }));
    expect(await screen.findByText("ZB-COM-003 is now off.")).toBeInTheDocument();
  });

  it("turning on the past due notice shows its note in the dialog", async () => {
    show();
    await screen.findByTestId("template-row-ZB-INV-013");
    fireEvent.click(within(rowOf("ZB-INV-013")).getByRole("switch"));
    expect(await screen.findByTestId("toggle-template-note")).toHaveTextContent(PAST_DUE_NOTE);
  });

  it("shows the server's refusal in the dialog", async () => {
    api.toggle.mockRejectedValue({ detail: "Security emails are always on. ZB-SEC-003 cannot be switched off." });
    show();
    await screen.findByTestId("template-row-ZB-COM-003");
    fireEvent.click(within(rowOf("ZB-COM-003")).getByRole("switch"));
    fireEvent.change(await screen.findByLabelText(/Reason/), { target: { value: "Copy is being reviewed" } });
    fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
    expect(await screen.findByText(/cannot be switched off/)).toBeInTheDocument();
  });

  it("is read-only for someone who is not a Platform Administrator", async () => {
    api.list.mockResolvedValue(LIST(false));
    show();
    await screen.findByTestId("template-row-ZB-COM-003");
    expect(screen.getByTestId("read-only-note")).toHaveTextContent("Only a Platform Administrator");
    expect(screen.queryAllByRole("switch")).toHaveLength(0);
    expect(screen.getAllByRole("button", { name: /^Preview/ }).length).toBe(3);
  });

  it("previews a template in a sandboxed frame", async () => {
    api.preview.mockResolvedValue({ template_id: "ZB-COM-003", name: "Zoiko Billing trial ending", subject: "Your trial ends soon",
      rendered_html: "<p>Hello</p>", source_label: "Catalogue wording in the standard notification layout" });
    show();
    await screen.findByTestId("template-row-ZB-COM-003");
    fireEvent.click(screen.getByRole("button", { name: "Preview ZB-COM-003" }));
    const frame = await screen.findByTitle("Preview of ZB-COM-003");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(screen.getByText("Your trial ends soon")).toBeInTheDocument();
  });

  it("has no axe violations", async () => {
    const { container } = show();
    await screen.findByTestId("template-row-ZB-COM-003");
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("Email template dialogs", () => {
  it("the switch dialog has no axe violations", async () => {
    render(<ToggleTemplateDialog template={ITEMS[1]} onClose={() => {}} onConfirm={() => Promise.resolve()} />);
    expect(screen.getByText("Turn on ZB-INV-013?")).toBeInTheDocument();
    expect(await axe(document.body)).toHaveNoViolations();
  });

  it("the preview dialog has no axe violations", async () => {
    render(<PreviewTemplateDialog preview={{ template_id: "ZB-INV-013", name: "Past due", subject: "S", rendered_html: "<p>x</p>", source_label: "Template file" }}
                                  onClose={() => {}} />);
    // jsdom cannot load a frame for axe; the frame holds the email itself (sandboxed, no scripts), not page controls.
    expect(await axe(document.body, { iframes: false })).toHaveNoViolations();
  });

  it("renders nothing when closed", () => {
    const { container } = render(<ToggleTemplateDialog template={null} onClose={() => {}} onConfirm={() => {}} />);
    expect(container).toBeEmptyDOMElement();
  });
});
