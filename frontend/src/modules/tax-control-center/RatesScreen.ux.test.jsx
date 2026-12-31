import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";

// Rates & change review UX gaps (24 Dec 2026): table columns and filters, empty rates, names with emails, the
// 7-step progress line, the Amend form (dates in words, supersedes picker, country sources, owner, seed note) and
// server messages with their reference.

const { svc, current } = vi.hoisted(() => ({
  current: { user: null },
  svc: Object.fromEntries([
    "listApprovalsInbox", "approveInboxItem", "listSourceRevisions", "listStagedRates", "getStagedRateComparison",
    "stagedRateAction", "stageRate", "amendStagedRate", "listRateVersionsForKey", "listJurisdictions", "getStagedRate",
    "listAuthorities", "listTaxTypes", "listComponents", "listTaxPeople", "getEvidenceBundle", "getRegression", "runRegression",
    "getRetroPreview", "runRetroPreview",
  ].map((k) => [k, vi.fn()])),
}));
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => current.user }));
vi.mock("../../service/mfaSettings", () => ({
  useMfaSettings: () => ({ tenantEnabled: true, staffRequired: true, loaded: true }), loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn(),
}));
vi.mock("./taxRegistryService", async (importOriginal) => ({
  fetchAllPages: (await importOriginal()).fetchAllPages,
  ...Object.fromEntries(Object.keys(svc).map((k) => [k, (...args) => svc[k](...args)])),
}));

import TaxControlCenterPage from "./TaxControlCenterPage";
import { CHANGED_SINCE_VALIDATION, EMPTY_RATE, EMPTY_SEED_TEXT, STEPS, currentStep, splitNotes } from "./RatesScreen";
import { dateInWords, resetPeopleCache, withFieldLabels } from "./shared";
import { __resetErrorReferences, rememberErrorReference } from "../../service/errorReference";

vi.setConfig({ testTimeout: 20000 });
const page = (items, next = null) => Promise.resolve({ items, next_cursor: next });
const renderAt = (path) => render(
  <MemoryRouter initialEntries={[path]}>
    <Routes><Route path="/super-admin/tax/:section" element={<TaxControlCenterPage />} /></Routes>
  </MemoryRouter>,
);

const SOURCES = [
  { id: 4, handoff_ref: "UK-01", title: "VAT rates", country_code: "GB", evidence_status: "CAPTURED", redistribution_permission: "PERMITTED" },
  { id: 5, handoff_ref: "UK-02", title: "VAT notice 700", country_code: "GB", evidence_status: "NOT_CAPTURED", redistribution_permission: "PERMITTED" },
  { id: 6, handoff_ref: "DE-01", title: "UStG", country_code: "DE", evidence_status: "CAPTURED", redistribution_permission: "PERMITTED" },
];
const row = (over = {}) => ({
  id: 31, origin: "MANUAL", component_id: 1, component_code: "GB-VAT", component_name: "UK VAT", tax_code: "standard",
  tax_code_name: "Standard rate", product_scope: "GENERAL", rate_kind: "STANDARD", rate_percent: "20.000000",
  valid_from: "2011-01-04", valid_to: null, owner: "Tax compliance operations", source_revision_id: 4,
  source: { id: 4, handoff_ref: "UK-01", title: "VAT rates" }, status: "PENDING_REVIEW", country_code: "GB",
  country_name: "United Kingdom", jurisdiction_code: "GB", jurisdiction_name: "United Kingdom", created_at: "2026-11-05T09:00:00Z",
  last_change: { by: "Mara Maker (mara@tax.example)", at: "2026-12-20T10:00:00Z" }, ...over,
});
const comparison = (staged, over = {}) => ({
  staged, component: { code: "GB-VAT", tax_type: "VAT", jurisdiction_code: "GB", jurisdiction_name: "United Kingdom" },
  superseded: null, overlapping_active: [], active_for_key: [], errors: [], conflicts: [], warnings: [], ...over,
});

beforeEach(() => {
  current.user = { id: 2, role: "super_admin", platform_role: "tax_reviewer", first_name: "Rhea", last_name: "Reviewer",
                   email: "rhea@tax.example" };
  Object.values(svc).forEach((fn) => fn.mockReset());
  svc.listApprovalsInbox.mockImplementation(() => page([]));
  svc.listStagedRates.mockImplementation(() => page([]));
  svc.listSourceRevisions.mockImplementation(() => page(SOURCES));
  svc.listJurisdictions.mockImplementation(() => page([{ id: 1, code: "GB", name: "United Kingdom", country_code: "GB" },
                                                        { id: 2, code: "DE", name: "Germany", country_code: "DE" }]));
  svc.listComponents.mockImplementation(() => page([{ id: 1, code: "GB-VAT", name: "UK VAT", jurisdiction_code: "GB", tax_type: "VAT" }]));
  svc.listRateVersionsForKey.mockResolvedValue({ items: [] });
  svc.getRegression.mockResolvedValue({ report: null, current_problem: "no regression report has been run" });
  svc.getRetroPreview.mockResolvedValue({ retroactive: false, preview: null, current_problem: null });
  svc.listTaxPeople.mockImplementation(() => page([
    { id: 9, name: "Mara Maker", email: "mara@tax.example", platform_role: "TAX_REVIEWER", active: true },
    { id: 7, name: "Chen Checker", email: "chen@tax.example", platform_role: "TAX_PUBLISHER", active: true },
  ]));
  resetPeopleCache();
  __resetErrorReferences();
});
afterEach(cleanup);

describe("rates table", () => {
  it("shows country, component, plain rates, words for dates, source and who changed it last", async () => {
    svc.listStagedRates.mockImplementation(() => page([row()]));
    renderAt("/super-admin/tax/rates");
    const table = await screen.findByRole("table", { name: "Staged rates" });
    for (const h of ["Country", "Component", "Tax code", "Rate", "Effective from", "Source", "Origin", "Status", "Last change"]) {
      expect(within(table).getByRole("columnheader", { name: h })).toBeInTheDocument();
    }
    expect(within(table).getByText("United Kingdom", { exact: false })).toBeInTheDocument();
    expect(within(table).getByText("GB-VAT")).toBeInTheDocument();
    expect(within(table).getByText("20%")).toBeInTheDocument();                  // not "20.000000%"
    expect(within(table).getByText("4 January 2011")).toBeInTheDocument();
    expect(within(table).getByText("UK-01 · VAT rates")).toBeInTheDocument();
    expect(within(table).getByText(/Mara Maker \(mara@tax\.example\)/)).toBeInTheDocument();
  });

  it("an empty rate reads 'Not set' (warning colour, full text as tooltip and for screen readers), never a dash or null%", async () => {
    svc.listStagedRates.mockImplementation(() => page([row({ origin: "SEED", rate_percent: null, last_change: null })]));
    renderAt("/super-admin/tax/rates");
    const table = await screen.findByRole("table", { name: "Staged rates" });
    const cell = within(table).getByTitle(EMPTY_RATE);
    expect(cell).toHaveTextContent(EMPTY_RATE);                 // "Not set" + screen-reader-only " — needs a value"
    expect(cell.className).toMatch(/amber/);
    expect(cell.className).toMatch(/whitespace-nowrap/);
    expect(within(table).queryByText(/null%/)).toBeNull();
    expect(within(table).getByText("Seed (system)")).toBeInTheDocument();
  });

  it("filters by country and tax code on the server", async () => {
    renderAt("/super-admin/tax/rates");
    fireEvent.change(await screen.findByLabelText("Filter by country"), { target: { value: "GB" } });
    await waitFor(() => expect(svc.listStagedRates).toHaveBeenLastCalledWith(expect.objectContaining({ country: "GB" })));
    fireEvent.change(screen.getByLabelText("Filter by tax code"), { target: { value: "REDUCED" } });
    await waitFor(() => expect(svc.listStagedRates).toHaveBeenLastCalledWith(expect.objectContaining({ country: "GB", taxCode: "REDUCED" })));
  });
});

describe("detail panel", () => {
  it("shows the 7-step line with the current step and the next action as the primary button", async () => {
    expect(STEPS).toEqual(["Fill in", "Validate", "Run regression", "Retroactive preview", "Submit for approval", "Approve", "Publish"]);
    svc.listStagedRates.mockImplementation(() => page([row()]));
    svc.getStagedRateComparison.mockResolvedValue(comparison(row()));
    renderAt("/super-admin/tax/rates");
    fireEvent.click(await screen.findByRole("button", { name: /^Open .*#31$/ }));
    const dialog = await screen.findByRole("dialog");
    const steps = within(dialog).getByRole("list", { name: "Steps for this rate" });
    expect(within(steps).getAllByRole("listitem")).toHaveLength(7);
    expect(within(steps).getByText("Validate").closest("li")).toHaveAttribute("aria-current", "step");
    expect(within(dialog).getByTestId("next-step")).toHaveTextContent("Next: Validate the rate.");
    expect(within(dialog).getByTestId("rate-footer")).toContainElement(within(dialog).getByRole("button", { name: "Validate" }));
  });

  it("works out each step from the row", () => {
    const ok = row({ status: "VALIDATED" });
    expect(currentStep(row({ rate_percent: null }), false)).toBe(0);
    expect(currentStep(row(), false)).toBe(1);
    expect(currentStep(ok, false)).toBe(2);
    expect(currentStep(ok, true, false)).toBe(3);                               // retroactive, no current preview
    expect(currentStep(ok, true, true)).toBe(4);
    expect(currentStep(row({ status: "IN_APPROVAL" }), true)).toBe(5);
    expect(currentStep(row({ status: "APPROVED" }), true)).toBe(6);
    expect(currentStep(row({ status: "PUBLISHED" }), true)).toBe(7);
  });

  it("after an Amend shows 'Changed since last validation' instead of the old errors (item 3)", async () => {
    const amended = row({ updated_at: "2026-12-24T09:00:00Z", validated_at: null, status: "VALIDATION_FAILED" });
    svc.listStagedRates.mockImplementation(() => page([amended]));
    svc.getStagedRateComparison.mockResolvedValue(comparison(amended, { errors: ["rate_percent is required"] }));
    renderAt("/super-admin/tax/rates");
    fireEvent.click(await screen.findByRole("button", { name: /^Open .*#31$/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByTestId("changed-since-validation")).toHaveTextContent(CHANGED_SINCE_VALIDATION);
    expect(within(dialog).queryByText(/is required/)).toBeNull();
  });

  it("says errors with field labels (item 4) and links the source (item 5)", async () => {
    expect(withFieldLabels("rate_percent is required")).toBe("Rate % is required");
    const failed = row({ status: "VALIDATION_FAILED", validated_at: "2026-12-24T09:00:00Z" });
    svc.listStagedRates.mockImplementation(() => page([failed]));
    svc.getStagedRateComparison.mockResolvedValue(comparison(failed, { errors: ["valid_from is required"] }));
    renderAt("/super-admin/tax/rates");
    fireEvent.click(await screen.findByRole("button", { name: /^Open .*#31$/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/Valid from is required/)).toBeInTheDocument();
    const link = within(dialog).getAllByRole("link", { name: /UK-01 · VAT rates \(rev 4\)/ })[0];
    expect(link).toHaveAttribute("href", "/super-admin/tax/sources?source=4");
  });

  it("explains an empty seed rate", async () => {
    const seed = row({ origin: "SEED", rate_percent: null });
    svc.listStagedRates.mockImplementation(() => page([seed]));
    svc.getStagedRateComparison.mockResolvedValue(comparison(seed));
    renderAt("/super-admin/tax/rates");
    fireEvent.click(await screen.findByRole("button", { name: /^Open .*#31$/ }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByTestId("empty-seed")).toHaveTextContent(EMPTY_SEED_TEXT);
    expect(within(dialog).getByRole("button", { name: "Enter the rate" })).toBeInTheDocument();
  });
});

async function openAmend(staged, { button = "Amend" } = {}) {
  svc.listStagedRates.mockImplementation(() => page([staged]));
  svc.getStagedRateComparison.mockResolvedValue(comparison(staged));
  renderAt("/super-admin/tax/rates");
  fireEvent.click(await screen.findByRole("button", { name: /^Open .*#31$/ }));
  const detail = await screen.findByRole("dialog");
  fireEvent.click(await within(detail).findByRole("button", { name: button }));
  return screen.findByRole("dialog", { name: button === "Amend" ? "Amend staged rate #31" : "Enter the rate for #31" });
}

describe("amend form", () => {
  it("shows each date in words under the field (item 7)", async () => {
    expect(dateInWords("2011-01-04")).toBe("4 January 2011");
    const form = await openAmend(row());
    const words = within(form).getAllByTestId("date-in-words");
    expect(words[0]).toHaveTextContent("4 January 2011");
    fireEvent.change(within(form).getByLabelText(/^Valid to/), { target: { value: "2030-04-01" } });
    expect(within(form).getAllByTestId("date-in-words")[1]).toHaveTextContent("1 April 2030");
  });

  it("offers existing versions to supersede, or says it is the first rate for this key (item 8)", async () => {
    svc.listRateVersionsForKey.mockResolvedValue({ items: [{ id: 3, rate_percent: "17.500000", valid_from: "2008-12-01",
                                                             valid_to: "2010-01-01", status: "ACTIVE" }] });
    let form = await openAmend(row());
    const picker = await within(form).findByLabelText(/^Supersedes version/);
    expect(within(picker).getByRole("option", { name: "#3 · 17.5% from 1 December 2008 to 1 January 2010" })).toBeInTheDocument();
    cleanup();
    svc.listRateVersionsForKey.mockResolvedValue({ items: [] });
    form = await openAmend(row());
    expect(await within(form).findByTestId("first-rate-for-key")).toHaveTextContent("First rate for this key.");
    expect(within(form).queryByLabelText(/^Supersedes version/)).toBeNull();
  });

  it("shows the server's 4xx message for a version that does not exist (item 8)", async () => {
    svc.amendStagedRate.mockRejectedValue(new Error("Version 1 does not exist for this key."));
    const form = await openAmend(row());
    await within(form).findByRole("option", { name: /^UK-01 · VAT rates/ });      // required: until the sources are there, the form is not sent
    fireEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    expect(await within(form).findByText("Version 1 does not exist for this key.")).toBeInTheDocument();
  });

  it("lists only this country's sources as 'UK-01 · VAT rates' (item 9) and only captured, permitted ones for an empty seed", async () => {
    let form = await openAmend(row());
    let select = within(form).getByLabelText(/^Legal source/);
    await waitFor(() => expect(within(select).getByRole("option", { name: /^UK-01 · VAT rates/ })).toBeInTheDocument());
    expect(within(select).getByRole("option", { name: "UK-02 · VAT notice 700 · evidence not captured" })).toBeInTheDocument();
    expect(within(select).queryByRole("option", { name: /DE-01/ })).toBeNull();
    cleanup();
    form = await openAmend(row({ origin: "SEED", rate_percent: null }), { button: "Enter the rate" });
    select = within(form).getByLabelText(/^Legal source/);
    await waitFor(() => expect(within(select).getByRole("option", { name: /^UK-01 · VAT rates/ })).toBeInTheDocument());
    expect(within(select).queryByRole("option", { name: /UK-02/ })).toBeNull();
    expect(select).toHaveValue("");                                              // no default source for an empty seed
  });

  it("owner is a staff picker of 'Name (email)', defaulting to the signed-in reviewer (item 10)", async () => {
    const form = await openAmend(row({ owner: null }));
    const owner = within(form).getByLabelText(/^Owner/);
    expect(owner).toHaveValue("Rhea Reviewer (rhea@tax.example)");
    await waitFor(() => expect(within(owner).getByRole("option", { name: "Mara Maker (mara@tax.example)" })).toBeInTheDocument());
  });

  it("shows the seed note read-only and starts the notes box empty (item 11)", async () => {
    const seedNote = "Seeded from UK-01 (2026-11-30): the cited page does not state this rate.";
    expect(splitNotes(`${seedNote}\n\nReviewer notes:\nchecked`)).toEqual({ seed: seedNote, mine: "checked" });
    const form = await openAmend(row({ origin: "SEED", reviewer_notes: seedNote }));
    expect(within(form).getByTestId("seed-note")).toHaveTextContent(seedNote);
    expect(within(form).getByLabelText(/^Reviewer notes/)).toHaveValue("");
  });

  it("shows the server's message and its reference, never a generic one (item 12)", async () => {
    const message = "valid_to must be after valid_from.";
    rememberErrorReference(message, "req-7f3a");
    svc.amendStagedRate.mockRejectedValue(new Error(message));
    const form = await openAmend(row());
    // Legal source and Owner are required pickers whose options load separately: on a slow runner, clicking Save before
    // they arrive is (correctly) blocked by the form's required check and nothing reaches the server.
    const source = within(form).getByLabelText(/^Legal source/);
    await waitFor(() => expect(within(source).getByRole("option", { name: /^UK-01 · VAT rates/ })).toBeInTheDocument());
    const owner = within(form).getByLabelText(/^Owner/);
    await waitFor(() => expect(within(owner).getByRole("option", { name: "Mara Maker (mara@tax.example)" })).toBeInTheDocument());
    await waitFor(() => expect(source).toHaveValue("4"));
    fireEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(svc.amendStagedRate).toHaveBeenCalled(), { timeout: 5000 });
    expect(await within(form).findByText(/^Valid to must be after Valid from\.$/, {}, { timeout: 5000 })).toBeInTheDocument();     // the field names of the form (item 155)
    expect(within(form).getByTestId("error-reference")).toHaveTextContent("Reference: req-7f3a");
    expect(within(form).queryByText(/Something went wrong/)).toBeNull();
  });
});
