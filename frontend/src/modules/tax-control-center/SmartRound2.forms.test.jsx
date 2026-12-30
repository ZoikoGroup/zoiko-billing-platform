import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

// Items 239 and 241: a file or a source fills a form. The person still reads it, can change it, and presses the button.
vi.setConfig({ testTimeout: 20000 });
const { svc, review, launch } = vi.hoisted(() => {
  const lazy = (make) => new Proxy({}, { get: (o, k) => (o[k] ||= vi.fn(make)) });
  return { svc: lazy(() => Promise.resolve({ items: [], next_cursor: null })), review: lazy(() => Promise.resolve({})), launch: { readGoldenFile: vi.fn(), getRateHints: vi.fn() } };
});
const USER = { id: 9, role: "super_admin", platform_role: "tax_reviewer" };
vi.mock("../../api/client", async (importOriginal) => ({ ...(await importOriginal()), getStoredUser: () => USER }));
vi.mock("../../service/mfaSettings", () => ({ useMfaSettings: () => ({ tenantEnabled: true, staffRequired: false, loaded: true }), loadMfaSettings: vi.fn(), resetMfaSettings: vi.fn() }));
vi.mock("./taxRegistryService", async (importOriginal) => {
  const real = await importOriginal();
  return { ...Object.fromEntries(Object.keys(real).map((k) => [k, (...a) => svc[k](...a)])), fetchAllPages: real.fetchAllPages };
});
vi.mock("./rulePackReviewService", async (importOriginal) => Object.fromEntries(Object.keys(await importOriginal()).map((k) => [k, (...a) => review[k](...a)])));
vi.mock("./launchService", async (importOriginal) => ({ ...(await importOriginal()), ...launch }));

import { RateFormModal } from "./RatesScreen";
import TaxControlCenterPage from "./TaxControlCenterPage";
import { resetPeopleCache } from "./shared";

const page = (items) => Promise.resolve({ items, next_cursor: null });
const SHA = "47b1d009".padEnd(40, "a1");
const RUN = "https://github.com/ZoikoGroup/zoiko-billing-platform/actions/runs/123456789";
const PACK = { id: 12, code: "AU-GST-DOMESTIC-SERVICES", version: "3", status: "PENDING_REVIEW", markets: [{ jurisdiction_code: "AU", tax_type: "GST" }], default_timezone: null,
  valid_from: null, rounding_rule: "PER_DOCUMENT", rounding_mode: "HALF_UP", required_facts: [], source_dependencies: [], golden_test_report: null,
  created_by_user_id: 9, created_at: "2026-12-20T09:00:00Z", people: {} };
beforeEach(() => {
  vi.clearAllMocks();
  review.getRuleComments.mockResolvedValue({ items: [], rules: [], commentable: false });
  review.getPackFixtures.mockResolvedValue({ fixtures: [], decisions: [] });
  review.getRulePackChecklist.mockResolvedValue({ code_version: "3", running_commit: SHA, fixtures: { total: 1, signed: 0, rejected: 0, pending: 1 }, regression_current: false, items: [] });
  svc.getRulePackCatalogue.mockResolvedValue({ items: [] });
  svc.listRulePacks.mockImplementation(() => page([PACK]));
});
afterEach(() => { cleanup(); resetPeopleCache(); });

it("239: the CI file fills the golden report, and nothing is attached until the person says so", async () => {
  launch.readGoldenFile.mockResolvedValue({ on_main: true, warnings: ["The report has no CI run link. Add it yourself."],
    report: { suite: "tests/test_au_b5_digital_pack.py", commit: SHA, passed: 39, failed: 0, ci_run_url: null } });
  svc.amendRulePack.mockResolvedValue(PACK);
  render(<MemoryRouter initialEntries={["/super-admin/tax/rule-packs?open=12"]}><Routes><Route path="/super-admin/tax/:section" element={<TaxControlCenterPage />} /></Routes></MemoryRouter>);
  const dialog = within(await screen.findByRole("dialog"));
  await dialog.findByTestId("pack-duties");
  fireEvent.click(dialog.getAllByRole("button", { name: /golden-test report/i })[0]);
  const form = within(await screen.findByRole("dialog", { name: /golden/i }));
  const file = new File(["{}"], "golden-report-au.json", { type: "application/json" });
  fireEvent.change(form.getByLabelText("Report file from CI (JSON)"), { target: { files: [file] } });
  expect(await form.findByTestId("golden-read")).toHaveTextContent("Read from golden-report-au.json. The commit is on main.");
  expect(launch.readGoldenFile).toHaveBeenCalledWith(12, file);
  expect(form.getByTestId("golden-file-warning")).toHaveTextContent("no CI run link");
  expect(form.getByLabelText(/^Commit/)).toHaveValue(SHA);
  expect(form.getByLabelText(/^Passed/)).toHaveValue(39);
  expect(svc.amendRulePack).not.toHaveBeenCalled();
  fireEvent.change(form.getByLabelText(/^CI run URL/), { target: { value: RUN } });
  fireEvent.submit(form.getByLabelText(/^Commit/).closest("form"));
  await waitFor(() => expect(svc.amendRulePack).toHaveBeenCalledWith(12, { golden_test_report: { suite: "tests/test_au_b5_digital_pack.py", commit: SHA, passed: 39, failed: 0, ci_run_url: RUN } }));
});

it("241: the source fills the component and the date, never the rate, and keeps what was typed", async () => {
  svc.listComponents.mockImplementation(() => page([{ id: 4, code: "AU-GST", name: "GST", jurisdiction_code: "AU", tax_type: "GST" }]));
  svc.listSourceRevisions.mockImplementation(() => page([{ id: 21, title: "GST Act", country_code: "AU", handoff_ref: "AU-10" }, { id: 22, title: "Other", country_code: "AU", handoff_ref: "AU-05" }]));
  launch.getRateHints.mockImplementation((id) => Promise.resolve({ jurisdiction: { name: "Australia" }, component_id: 4, valid_from: String(id) === "21" ? "2000-07-01" : "2010-01-01", date_note: null }));
  render(<MemoryRouter><RateFormModal open onClose={() => {}} onDone={() => {}} user={USER} /></MemoryRouter>);
  const source = await screen.findByLabelText(/^Legal source/);
  await waitFor(() => expect(within(source).getAllByRole("option").length).toBe(3));
  fireEvent.change(source, { target: { value: "21" } });
  expect(await screen.findByTestId("rate-hints")).toHaveTextContent("Jurisdiction on the source: Australia");
  await waitFor(() => expect(screen.getByLabelText(/^Component/)).toHaveValue("4"));
  expect(screen.getByTestId("rate-hints")).toHaveTextContent("filled in below; check it");
  expect(screen.getByLabelText(/^Rate %/)).toHaveValue("");
  fireEvent.change(source, { target: { value: "22" } });                       // the date already in the form stays
  await waitFor(() => expect(launch.getRateHints).toHaveBeenCalledTimes(2));
  await waitFor(() => expect(screen.getByTestId("rate-hints")).not.toHaveTextContent("filled in below"));
});
