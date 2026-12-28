import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";

import { axe } from "../../test/a11y";

vi.setConfig({ testTimeout: 20000 });

const { svc } = vi.hoisted(() => ({
  svc: Object.fromEntries(["listTaxCodeSets", "draftTaxCodeSet", "upsertTaxCode", "removeTaxCode", "taxCodeSetAction",
    "getEvidenceBundle", "listTaxPeople", "listApprovalsInbox"].map((k) => [k, vi.fn()])),
}));
vi.mock("./taxRegistryService", async (importOriginal) => ({
  ...(await importOriginal()),
  ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...args) => svc[k](...args)])),
}));

import TaxCodesScreen, { codeChanges, currentStep } from "./TaxCodesScreen";
import { InboxReview } from "./ApprovalsInboxScreen";
import { resetPeopleCache } from "./shared";

const REVIEWER = { id: 9, role: "super_admin", platform_role: "tax_reviewer" };
const PUBLISHER = { id: 7, role: "super_admin", platform_role: "tax_publisher" };
const BOTH = { id: 9, role: "super_admin", platform_roles: ["tax_reviewer", "tax_publisher"], platform_role: "tax_publisher" };
const code = (over = {}) => ({ id: 1, code: "SVC", name: "Services", description: null, parent_code: null,
  supply_category: "SERVICES", registry_product_scope: "GENERAL", ...over });
const DIG = code({ id: 2, code: "DIG-STD", name: "Digital services", supply_category: "DIGITAL" });
const setOf = (over = {}) => ({ id: 3, code: "ZB-TC", version: 2, notes: null, status: "PENDING_REVIEW", validation_errors: null,
  created_by_user_id: 9, maker_user_id: null, checker_user_id: null, publisher_user_id: null, predecessor_id: null,
  created_at: "2026-12-28T10:00:00Z", published_at: null, superseded_at: null, codes: [code()], ...over });
const LIVE = setOf({ id: 1, version: 1, status: "ACTIVE", published_at: "2026-11-01T00:00:00Z" });

const show = (user, sets) => {
  svc.listTaxCodeSets.mockResolvedValue({ items: sets, next_cursor: null });
  return render(<MemoryRouter><TaxCodesScreen user={user} /></MemoryRouter>);
};
const openSet = async (name) => fireEvent.click(await screen.findByRole("button", { name: `Open ${name}` }));
const field = (label) => screen.getByLabelText(label);
const fill = (label, value) => fireEvent.change(field(label), { target: { value } });

beforeEach(() => {
  Object.values(svc).forEach((fn) => fn.mockReset());
  svc.listTaxPeople.mockResolvedValue({ items: [
    { id: 9, first_name: "Rae", last_name: "Reviewer", email: "rae@zoiko.example" },
    { id: 7, first_name: "Chen", last_name: "Publisher", email: "chen@zoiko.example" }], next_cursor: null });
  svc.listApprovalsInbox.mockResolvedValue({ items: [], next_cursor: null });
  resetPeopleCache();
});
afterEach(cleanup);

describe("drafting a set and adding a code", () => {
  it("drafts the next ZB-TC version, then adds the UK pilot code with exactly the API's fields", async () => {
    svc.draftTaxCodeSet.mockResolvedValue(setOf());
    svc.upsertTaxCode.mockResolvedValue(setOf({ codes: [code(), DIG] }));
    show(REVIEWER, [LIVE]);
    await screen.findByText("ZB-TC v1");
    expect(screen.queryByTestId("set-still-open")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Draft tax-code set" }));
    expect(await screen.findByText("v2 (given by the system)")).toBeInTheDocument();
    expect(screen.getByText("All countries")).toBeInTheDocument();
    fill(/Notes/, "UK pilot");
    fireEvent.click(screen.getByRole("button", { name: "Draft set" }));
    await waitFor(() => expect(svc.draftTaxCodeSet).toHaveBeenCalledWith({ code: "ZB-TC", notes: "UK pilot" }));

    fireEvent.click(await screen.findByRole("button", { name: "Add code" }));
    const form = await screen.findByRole("dialog", { name: "Add code" });
    fill(/^Code\*?$/, "dig-std");
    fill(/^Label/, "Digital services");
    fill(/^Supply type/, "DIGITAL");
    fill(/^Rate band/, "GENERAL");
    fireEvent.click(within(form).getByRole("button", { name: "Add code" }));
    await waitFor(() => expect(svc.upsertTaxCode).toHaveBeenCalledWith(3, {
      code: "DIG-STD", name: "Digital services", supply_category: "digital", registry_product_scope: "GENERAL" }));
    expect(await screen.findByRole("cell", { name: "DIG-STD" })).toBeInTheDocument();
    expect(screen.getByTestId("code-changes")).toHaveTextContent("Added: DIG-STD · Changed: none · Removed: none");
  });

  it("never overwrites a code that is already in the set, and warns that UK digital is general rate only", async () => {
    show(REVIEWER, [setOf()]);
    await openSet("ZB-TC v2");
    fireEvent.click(await screen.findByRole("button", { name: "Add code" }));
    const form = await screen.findByRole("dialog", { name: "Add code" });
    fill(/^Code\*?$/, "svc"); fill(/^Label/, "Other"); fill(/^Supply type/, "DIGITAL"); fill(/^Rate band/, "REDUCED");
    expect(within(form).getByText(/UK invoices with this code would be held/)).toBeInTheDocument();
    fireEvent.click(within(form).getByRole("button", { name: "Add code" }));
    expect(await within(form).findByText(/SVC is already in this set/)).toBeInTheDocument();
    expect(svc.upsertTaxCode).not.toHaveBeenCalled();
  });

  it("edits a copied code without losing another country's rate band, and removes a code", async () => {
    const gst = code({ code: "FREE", registry_product_scope: "GST_FREE" });
    svc.upsertTaxCode.mockResolvedValue(setOf({ codes: [gst] }));
    svc.removeTaxCode.mockResolvedValue(setOf({ codes: [] }));
    show(REVIEWER, [setOf({ codes: [gst] })]);
    await openSet("ZB-TC v2");
    fireEvent.click(await screen.findByRole("button", { name: "Edit FREE" }));
    await screen.findByRole("dialog", { name: "Edit code FREE" });
    expect(field(/^Code\*?$/)).toBeDisabled();
    fireEvent.click(screen.getByRole("button", { name: "Save code" }));
    await waitFor(() => expect(svc.upsertTaxCode).toHaveBeenCalledWith(3, expect.objectContaining({ registry_product_scope: "GST_FREE" })));
    fireEvent.click(await screen.findByRole("button", { name: "Remove FREE" }));
    await waitFor(() => expect(svc.removeTaxCode).toHaveBeenCalledWith(3, "FREE"));
  });
});

describe("validate, submit, approve, publish", () => {
  it("validates, then submits with a reason", async () => {
    svc.taxCodeSetAction.mockImplementation((id, action) => Promise.resolve(setOf({ status: action === "validate" ? "VALIDATED" : "IN_APPROVAL" })));
    show(REVIEWER, [setOf()]);
    await openSet("ZB-TC v2");
    expect(await screen.findByTestId("next-step")).toHaveTextContent("Validate the set. A Tax Reviewer can do this.");
    expect(screen.queryByRole("button", { name: "Submit for approval" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Validate" }));
    fireEvent.click(await screen.findByRole("button", { name: "Submit for approval" }));
    fill(/^Reason/, "UK pilot code");
    fireEvent.click(screen.getByRole("button", { name: "Submit" }));
    await waitFor(() => expect(svc.taxCodeSetAction).toHaveBeenCalledWith(3, "submit", { reason: "UK pilot code" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Add code" })).not.toBeInTheDocument());
  });

  it("shows why validation failed", async () => {
    show(REVIEWER, [setOf({ status: "VALIDATION_FAILED", validation_errors: ["Tax code A has unknown parent B."] })]);
    await openSet("ZB-TC v2");
    expect(await screen.findByText("Tax code A has unknown parent B.")).toBeInTheDocument();
  });

  it("lets a different Tax Publisher approve and publish, asking for MFA; people are Name (email)", async () => {
    const waiting = setOf({ status: "IN_APPROVAL", maker_user_id: 9 });
    svc.listApprovalsInbox.mockResolvedValue({ items: [{ kind: "tax_code_set", id: 3, can_approve: true, reason_if_not: null }], next_cursor: null });
    svc.taxCodeSetAction
      .mockRejectedValueOnce(Object.assign(new Error("MFA"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" }))
      .mockResolvedValue(setOf({ status: "APPROVED", maker_user_id: 9, checker_user_id: 7 }));
    const { baseElement } = show(PUBLISHER, [LIVE, waiting]);
    await screen.findByText("ZB-TC v2");
    expect(screen.queryByRole("button", { name: "Draft tax-code set" })).not.toBeInTheDocument();
    await openSet("ZB-TC v2");
    expect((await screen.findAllByText(/Rae Reviewer \(rae@zoiko.example\)/)).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /Add code|Edit|Remove/ })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("button", { name: "Approve" })).toBeEnabled());
    expect(await axe(baseElement)).toHaveNoViolations();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    fill(/^Reason/, "Checked against 741A");
    const reason = screen.getByRole("dialog", { name: "Approve this tax-code set" });
    fireEvent.click(within(reason).getByRole("button", { name: "Approve" }));
    fireEvent.change(await screen.findByLabelText(/Authenticator code/i), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: /Verify|Confirm|Continue/ }));
    await waitFor(() => expect(svc.taxCodeSetAction).toHaveBeenLastCalledWith(3, "approve",
      expect.objectContaining({ reason: "Checked against 741A", code: "123456" })));
    expect(await screen.findByRole("button", { name: "Publish" })).toBeEnabled();
  });

  it("blocks the person who drafted it, and says why", async () => {
    show(BOTH, [setOf({ status: "APPROVED", maker_user_id: 9 })]);
    await openSet("ZB-TC v2");
    expect(await screen.findByRole("button", { name: "Publish" })).toBeDisabled();
    expect(screen.getByText(/a different person must approve it/)).toBeInTheDocument();
  });
});

describe("the approver sees the codes", () => {
  it("lists the set's codes in the inbox review", async () => {
    svc.listTaxCodeSets.mockResolvedValue({ items: [setOf({ codes: [DIG], notes: "UK pilot" })], next_cursor: null });
    render(<InboxReview item={{ kind: "tax_code_set", id: 3, reason: "UK pilot code" }} user={PUBLISHER} />);
    expect(await screen.findByRole("cell", { name: "DIG-STD" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "General (standard rate)" })).toBeInTheDocument();
  });
});

describe("helpers", () => {
  it("finds the step and the changes against the published set", () => {
    expect(["PENDING_REVIEW", "VALIDATED", "IN_APPROVAL", "APPROVED", "ACTIVE"].map((status) => currentStep(setOf({ status })))).toEqual([1, 2, 3, 4, 5]);
    expect(currentStep(setOf({ codes: [] }))).toBe(0);
    expect(codeChanges(setOf({ codes: [code({ name: "New" }), DIG] }), setOf({ codes: [code(), code({ code: "OLD" })] })))
      .toEqual({ added: ["DIG-STD"], changed: ["SVC"], removed: ["OLD"] });
  });
});
