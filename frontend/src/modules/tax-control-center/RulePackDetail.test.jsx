import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";

import { axe } from "../../test/a11y";

vi.setConfig({ testTimeout: 20000 });

const { svc, reg, through } = vi.hoisted(() => {
  const fns = (names) => Object.fromEntries(names.map((k) => [k, vi.fn()]));
  const through = (o) => Object.fromEntries(Object.keys(o).map((k) => [k, (...a) => o[k](...a)]));
  return { through, svc: fns(["getRuleComments", "addRuleComment", "getPackFixtures", "decideFixture", "signAllFixtures", "getRulePackChecklist"]),
           reg: fns(["rulePackAction", "runRegression", "getRegression", "getRetroPreview", "getEvidenceBundle", "listTaxPeople", "listApprovalsInbox", "amendRulePack"]) };
});
vi.mock("./rulePackReviewService", () => through(svc));
vi.mock("./taxRegistryService", async (importOriginal) => ({ ...(await importOriginal()), ...through(reg) }));

import { PackDetail, STEPS, checklistSummary, packStep, skippedSteps } from "./RulePackDetail";
import { resetPeopleCache } from "./shared";

const HASH = `26f2276a${"0".repeat(56)}`;
const pack = (over = {}) => ({ id: 2, code: "GB-VAT-DOMESTIC-SERVICES", version: "3", status: "IN_APPROVAL", code_hash: HASH, running_code_hash: HASH,
  integrity: "MATCH", markets: [{ jurisdiction_code: "GB", tax_type: "VAT" }], rounding_rule: "PER_LINE", rounding_mode: "HALF_UP",
  required_facts: ["TAX_DATE_MISSING", "ADDRESS_AMBIGUOUS"], valid_from: null, valid_to: null, maker_user_id: 9, created_by_user_id: 9,
  golden_test_report: { suite: "uk", commit: "a4e70654", passed: 47, failed: 0 }, created_at: "2026-12-28T09:00:00Z",
  runs: { class_name: "UkVatDomesticServicesV3", code_version: "3", running_code_hash: HASH }, newer_code_versions: [],
  source_dependencies: [], live_sources: [{ handoff_ref: "S11", title: "VAT on services", approved: true, reason: null },
    { handoff_ref: "UK-04", title: "Notice 700", approved: false, reason: "evidence not captured and reviewed" },
    { handoff_ref: "UK-06", title: "Notice 741A", approved: true, reason: null }], ...over });
const live = (over = {}) => ({ code_version: "3", regression_current: true, regression_problem: null,
  fixtures: { total: 2, signed: 0, rejected: 0, pending: 2 },
  items: [{ key: "a", label: "Source S11 approved", state: "OK", detail: null }, { key: "b", label: "Fixtures signed", state: "FAILED", detail: "0 of 2 signed" },
          { key: "c", label: "Scope confirmed", state: "MANUAL", detail: "UK VAT on services and digital services" }], ...over });
const value = { tax: "20.00", lines: [{ outcome: "STANDARD", rate: "20", tax: "20.00" }] };
const fixture = (id) => ({ fixture_id: id, title: `Case ${id}`, code_version: "3", expected: value, actual: value, matches: true });
const REVIEWER = { id: 9, platform_role: "tax_reviewer" };
const PUBLISHER = { id: 7, platform_role: "tax_publisher" };

beforeEach(() => {
  [...Object.values(svc), ...Object.values(reg)].forEach((f) => f.mockReset());
  svc.getRuleComments.mockResolvedValue({ items: [], rules: [], commentable: true });
  svc.getPackFixtures.mockResolvedValue({ fixtures: [fixture("DRAFT-UK-001"), fixture("DRAFT-UKB5-006")], decisions: [] });
  svc.getRulePackChecklist.mockResolvedValue(live());
  reg.getRegression.mockResolvedValue({ report: null, current_problem: null });
  reg.getRetroPreview.mockResolvedValue({ retroactive: false, preview: null });
  reg.listTaxPeople.mockResolvedValue({ items: [], next_cursor: null });
  reg.listApprovalsInbox.mockResolvedValue({ items: [{ kind: "rule_pack", id: 2, can_approve: true, reason_if_not: null }], next_cursor: null });
  resetPeopleCache();
});
afterEach(cleanup);

const show = async (user, p = pack()) => {
  const onChanged = vi.fn();
  const view = render(<PackDetail pack={p} user={user} onChanged={onChanged} />);
  await waitFor(() => expect(screen.getByRole("button", { name: /^Checklist .*to check by hand/ })).toBeInTheDocument());
  return { ...view, onChanged };
};
const bar = () => screen.getByRole("region", { name: "Actions" });
const names = (el) => within(el).queryAllByRole("button").map((b) => b.textContent);
const section = (name) => screen.getByRole("button", { name: new RegExp(`^${name}`) });

describe("progress line (item 29)", () => {
  it("highlights the step, says who is next, and makes only that button primary", async () => {
    await show(PUBLISHER);
    const steps = screen.getByRole("list", { name: "Steps for this rule pack" });
    expect(within(steps).getAllByRole("listitem").map((l) => l.textContent.replace(/→|\(done\)|\(current step\)|\(not done\)/g, ""))).toEqual(STEPS);
    expect(within(steps).getByText("Sign fixtures").closest("li")).toHaveAttribute("aria-current", "step");
    expect(within(steps).getByText("Start date (optional)").closest("li")).toHaveTextContent("(not done)");
    expect(screen.getByTestId("next-step")).toHaveTextContent("Next: Sign the fixtures (2 pending), then approve.");
    expect(bar()).toHaveTextContent("Who can do this: You");
    expect(within(bar()).getByRole("button", { name: "Sign all pending (2)" }).className).toMatch(/bg-brand|from-brand|bg-blue/);
    expect(within(bar()).getByRole("button", { name: "Approve" }).className).not.toBe(within(bar()).getByRole("button", { name: "Sign all pending (2)" }).className);
  });

  it("finds the step from the status and live data", () => {
    const none = { golden_test_report: null };
    const at = (p, l = live()) => STEPS[packStep(pack(p), l)] || "done";
    expect(at({ status: "PENDING_REVIEW", ...none })).toBe("Attach golden report");
    expect(at({ status: "PENDING_REVIEW" })).toBe("Validate");
    expect(at({ status: "VALIDATED" }, live({ regression_current: false }))).toBe("Run regression");
    expect(at({ status: "VALIDATED" })).toBe("Submit");
    expect(at({}, live({ regression_current: false }))).toBe("Run regression");
    expect(at({}, live({ fixtures: { total: 2, signed: 2, rejected: 0, pending: 0 } }))).toBe("Approve");
    expect(at({ status: "APPROVED" })).toBe("Publish");
    expect(at({ status: "ACTIVE" })).toBe("done");
    expect(skippedSteps(pack({ status: "APPROVED" }), live(), 8)).toEqual([2, 6]);     // unsigned fixtures are never ticked
  });
});

describe("sections (items 24, 25, 28, 30, 32)", () => {
  it("opens Overview and Fixtures by default; the rest open on click", async () => {
    await show(REVIEWER);
    const state = Object.fromEntries(["Overview", "Sources", "Checklist", "Fixtures", "Rules", "History", "Evidence"].map((n) => [n, section(n).getAttribute("aria-expanded")]));
    expect(state).toEqual({ Overview: "true", Sources: "false", Checklist: "false", Fixtures: "true", Rules: "false", History: "false", Evidence: "false" });
    fireEvent.click(section("Evidence"));
    expect(screen.getByRole("button", { name: "Printable summary" })).toBeVisible();
  });

  it("lists every source this version declares, with status and reason", async () => {
    await show(REVIEWER);
    expect(section("Sources")).toHaveTextContent("2 of 3 passed");
    fireEvent.click(section("Sources"));
    const items = within(screen.getByRole("region", { name: "Sources" })).getAllByRole("listitem").map((l) => l.textContent);
    expect(items).toEqual(["PassedS11 VAT on services", "FailedUK-04 Notice 700— evidence not captured and reviewed. Fix it in Source register: open the source and capture its evidence.", "PassedUK-06 Notice 741A"]);
  });

  it("shows the class, version and short hash it runs, and collapsed required facts", async () => {
    await show(REVIEWER);
    expect(screen.getByText("UkVatDomesticServicesV3 · v3")).toBeInTheDocument();
    expect(screen.getAllByText("26f2276a…")).toHaveLength(3);              // approved, running (short below lg) and runs code
    screen.getAllByText(HASH).forEach((h) => expect(h.parentElement).toHaveClass("whitespace-nowrap"));
    expect(screen.getByText(/2 required facts/)).toBeInTheDocument();
    expect(screen.queryByText("Address is ambiguous")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show all required facts" }));
    expect(screen.getByText("ADDRESS_AMBIGUOUS")).toBeInTheDocument();
  });

  it("shows the checklist with done, not done and by-hand items in words, not colour only", async () => {
    await show(REVIEWER);
    fireEvent.click(section("Checklist"));
    const rows = within(screen.getByRole("list", { name: "Sign-off checklist" })).getAllByRole("listitem");
    expect(rows.map((r) => r.textContent)).toEqual(["Done: Source S11 approved", "Not done: Fixtures signed0 of 2 signed",
      "Check by hand: Scope confirmedUK VAT on services and digital services"]);
    expect(checklistSummary(live().items)).toBe("1 of 2 done, 1 to check by hand");
  });
});

describe("sticky actions (item 33)", () => {
  it("shows only what the role may do now", async () => {
    await show(REVIEWER, pack({ status: "VALIDATED" }));
    expect(bar().className).toMatch(/sticky -bottom-4/);
    expect(names(bar())).toEqual(["Validate", "Run regression again", "Withdraw draft", "Submit for approval"]);
    cleanup();
    await show(PUBLISHER, pack({ status: "APPROVED" }));
    expect(names(bar())).toEqual(["Publish"]);
    cleanup();
    await show({ id: 9, platform_role: "tax_publisher" });                         // the drafter: nothing to sign with
    expect(names(bar())).not.toContain("Sign all pending (2)");
    cleanup();
    await show(PUBLISHER, pack({ status: "ACTIVE" }));
    expect(screen.queryByRole("region", { name: "Actions" })).toBeNull();
  });

  it("runs the regression and reloads the checklist", async () => {
    svc.getRulePackChecklist.mockResolvedValueOnce(live({ regression_current: false, regression_problem: "none" })).mockResolvedValue(live());
    reg.runRegression.mockResolvedValue({});
    await show(REVIEWER, pack({ status: "VALIDATED" }));
    fireEvent.click(within(bar()).getByRole("button", { name: "Run regression" }));
    await waitFor(() => expect(reg.runRegression).toHaveBeenCalledWith("rule_pack", 2));
    expect(await within(bar()).findByRole("button", { name: "Run regression again" })).toBeInTheDocument();
  });

  it("signs all pending: lists every fixture, one reason, one MFA, one call", async () => {
    svc.signAllFixtures.mockRejectedValueOnce(Object.assign(new Error("MFA"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" })).mockResolvedValue({ items: [] });
    await show(PUBLISHER);
    fireEvent.click(within(bar()).getByRole("button", { name: "Sign all pending (2)" }));
    const modal = await screen.findByRole("dialog", { name: "Sign 2 pending fixtures" });
    expect(within(modal).getAllByRole("listitem").map((l) => l.textContent)).toEqual([
      "DRAFT-UK-001 · Case DRAFT-UK-001 (tax 20.00)", "DRAFT-UKB5-006 · Case DRAFT-UKB5-006 (tax 20.00)"]);
    fireEvent.change(within(modal).getByLabelText(/^Reason/), { target: { value: "short" } });
    fireEvent.submit(within(modal).getByLabelText(/^Reason/).closest("form"));
    expect(await within(modal).findByText(/at least 10 characters\.$/)).toBeInTheDocument();
    expect(svc.signAllFixtures).not.toHaveBeenCalled();
    fireEvent.change(within(modal).getByLabelText(/^Reason/), { target: { value: "Checked against HMRC" } });
    fireEvent.click(within(modal).getByRole("button", { name: "Sign all listed" }));
    fireEvent.change(await screen.findByLabelText(/Authenticator code/), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(svc.signAllFixtures).toHaveBeenLastCalledWith(2, {
      fixture_ids: ["DRAFT-UK-001", "DRAFT-UKB5-006"], reason: "Checked against HMRC", code: "123456" }));
    await waitFor(() => expect(svc.getRulePackChecklist.mock.calls.length).toBeGreaterThan(1));
  });

  it("has no accessibility violations with every section open", async () => {
    const { container } = await show(PUBLISHER);
    ["Sources", "Checklist", "Rules", "History", "Evidence"].forEach((n) => fireEvent.click(section(n)));
    expect(await axe(container)).toHaveNoViolations();
  });
});
