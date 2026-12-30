import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, within, cleanup, fireEvent } from "@testing-library/react";

import { axe } from "../../test/a11y";

const { svc } = vi.hoisted(() => ({
  svc: Object.fromEntries(["getRuleComments", "addRuleComment", "getPackFixtures", "decideFixture", "signAllFixtures"].map((k) => [k, vi.fn()])),
}));
vi.mock("./rulePackReviewService", () => ({
  getRuleComments: (...a) => svc.getRuleComments(...a), addRuleComment: (...a) => svc.addRuleComment(...a),
  getPackFixtures: (...a) => svc.getPackFixtures(...a), decideFixture: (...a) => svc.decideFixture(...a),
  signAllFixtures: (...a) => svc.signAllFixtures(...a), getRulePackChecklist: vi.fn(),
}));

import {
  FixturesSection, RulesSection, useRulePackReview, signBlockedReason, reviewSummary, pendingToSign, IS_AUTHOR, MISMATCH, NOT_PUBLISHER,
} from "./RulePackReviewPanel";
import { useStepUp } from "./shared";

/** The two sections over one loader, as RulePackDetail.jsx uses them. */
function RulePackReviewPanel({ pack: p, user }) {
  const stepUp = useStepUp();
  const review = useRulePackReview(p, user, stepUp);
  return <><RulesSection pack={p} review={review} /><FixturesSection pack={p} user={user} review={review} />{stepUp.modal}</>;
}

const pack = { id: 5, code: "GB-VAT-DOMESTIC-SERVICES", status: "PENDING_REVIEW", maker_user_id: 9, created_by_user_id: 9 };
const rule = { id: "UK-R01", market: "GB", topic: "standard rate", statement: "Standard-rated services are charged at the standard rate.", cited_value: "20%", sources: ["UK-01"] };
const values = (tax) => ({ tax, lines: [{ outcome: "STANDARD", rate: "20", tax }] });
const fx = (over = {}) => ({ fixture_id: "DRAFT-UK-001", fixture_version: "uk_au_draft_v1", title: "UK standard rate",
                             expected: values("20.00"), actual: values("20.00"), matches: true, ...over });
const publisher = { id: 7, platform_role: "tax_publisher" };
const reviewer = { id: 8, platform_role: "tax_reviewer" };

function setup({ comments = [], fixtures = [fx()], decisions = [], commentable = true } = {}) {
  svc.getRuleComments.mockResolvedValue({ items: comments, rules: [rule], commentable });
  svc.getPackFixtures.mockResolvedValue({ fixtures, decisions });
}
beforeEach(() => { Object.values(svc).forEach((f) => f.mockReset()); setup(); });
afterEach(cleanup);

const show = async (user, p = pack) => {
  const view = render(<RulePackReviewPanel pack={p} user={user} />);
  if (user?.platform_role) {
    await screen.findByRole("list", { name: "Fixtures" });
  }
  return view;
};
const btn = (name) => screen.getByRole("button", { name });

describe("comments", () => {
  it.each([["tax_reviewer", reviewer], ["tax_publisher", publisher]])("%s can read, add and reply", async (_r, user) => {
    setup({ comments: [{ id: 1, rule_id: "UK-R01", text: "Which source?", actor_id: 8, actor_label: "Rae Reviewer (rae@zoiko.example)", actor_role: "tax_reviewer", at: "2026-12-18T10:00:00Z", parent_id: null }] });
    svc.addRuleComment.mockResolvedValue({});
    await show(user);
    expect(screen.getByText("Which source?")).toBeInTheDocument();
    expect(screen.getByText(/^Rae Reviewer \(rae@zoiko.example\) · Tax reviewer/)).toBeInTheDocument();
    expect(screen.queryByText(/#8/)).toBeNull();
    fireEvent.change(screen.getByLabelText("Add a comment on UK-R01"), { target: { value: "New note" } });
    fireEvent.click(btn("Add comment"));
    await waitFor(() => expect(svc.addRuleComment).toHaveBeenCalledWith(5, { rule_id: "UK-R01", text: "New note", parent_id: null }));
    fireEvent.click(btn("Reply to comment 1 on UK-R01"));
    fireEvent.change(screen.getByLabelText("Reply on UK-R01"), { target: { value: "Answer" } });
    fireEvent.click(btn("Send reply"));
    await waitFor(() => expect(svc.addRuleComment).toHaveBeenLastCalledWith(5, { rule_id: "UK-R01", text: "Answer", parent_id: 1 }));
  });

  it("add is disabled until there is text", async () => {
    await show(reviewer);
    expect(btn("Add comment")).toBeDisabled();
  });

  it("shows nothing to other roles and nothing is fetched", async () => {
    render(<RulePackReviewPanel pack={pack} user={{ id: 3, platform_role: "platform_administrator" }} />);
    expect(screen.queryByRole("button")).toBeNull();
    expect(svc.getRuleComments).not.toHaveBeenCalled();
  });

  it.each(["ACTIVE", "APPROVED", "SCHEDULED", "SUPERSEDED", "REJECTED"])("is read-only when the pack is %s: signatures and comments stay, with nothing to press (items 34, 45)", async (status) => {
    // `commentable` true on purpose: the status alone must be enough to take the boxes away.
    setup({ comments: [{ id: 1, rule_id: "UK-R01", text: "Which source?", actor_id: 8, actor_label: "Rae Reviewer (rae@zoiko.example)", actor_role: "tax_reviewer", at: "2026-12-18T10:00:00Z", parent_id: null }],
            decisions: [{ fixture_id: "DRAFT-UK-001", decision: "signed", actor_id: 7, actor_label: "Chen (chen@zoiko.example)", at: "2026-12-18T10:00:00Z" }] });
    await show(publisher, { ...pack, status });
    expect(screen.getByText("Which source?")).toBeInTheDocument();
    expect(screen.getByText(/^by Chen \(chen@zoiko.example\) · 18 Dec 2026/)).toBeInTheDocument();
    expect(screen.queryByRole("textbox")).toBeNull();
    expect(screen.queryByRole("button", { name: /^(Sign|Reject|Reply|Add comment)\b/ })).toBeNull();
  });

  it("shows a read-only thread when the backend says comments are closed", async () => {
    setup({ commentable: false });
    await show(reviewer);
    expect(screen.queryByLabelText("Add a comment on UK-R01")).toBeNull();
  });
});

describe("fixtures", () => {
  it("shows expected and actual side by side and the status summary", async () => {
    setup({ fixtures: [fx(), fx({ fixture_id: "DRAFT-UK-003", title: "Zero rate" }), fx({ fixture_id: "DRAFT-UK-009", title: "Rounding" })],
            decisions: [{ fixture_id: "DRAFT-UK-001", decision: "signed", actor_id: 7, at: "2026-12-18T10:00:00Z" },
                        { fixture_id: "DRAFT-UK-003", decision: "rejected", actor_id: 7, at: "2026-12-18T10:05:00Z", reason: "wrong" }] });
    await show(publisher);
    expect(screen.getByRole("status")).toHaveTextContent("1 signed · 1 rejected · 1 pending");
    for (const b of screen.getAllByRole("button", { name: /^Show values/ })) fireEvent.click(b);
    expect(screen.getAllByText("Expected (pending signature)").length).toBe(1);
    expect(screen.getAllByText("Expected (rejected)").length).toBe(1);
    expect(screen.getAllByText("Expected (signed)").length).toBe(1);
    expect(screen.getAllByText("Actual (code today)").length).toBe(3);
  });

  it("a publisher who did not draft the pack signs after MFA step-up", async () => {
    svc.decideFixture
      .mockRejectedValueOnce(Object.assign(new Error("MFA step-up is required"), { code: "TAX_REGISTRY_STEP_UP_REQUIRED" }))
      .mockResolvedValueOnce({});
    await show(publisher);
    expect(btn("Sign DRAFT-UK-001")).toBeEnabled();
    fireEvent.click(btn("Sign DRAFT-UK-001"));
    const code = await screen.findByLabelText(/Authenticator code/);
    fireEvent.change(code, { target: { value: "123456" } });
    fireEvent.click(btn("Confirm"));
    await waitFor(() => expect(svc.decideFixture).toHaveBeenLastCalledWith(5, "DRAFT-UK-001", { decision: "sign", code: "123456" }));
  });

  it("reject asks for a reason first", async () => {
    svc.decideFixture.mockResolvedValue({});
    await show(publisher);
    fireEvent.click(btn("Reject DRAFT-UK-001"));
    fireEvent.change(await screen.findByLabelText(/Reason/), { target: { value: "Rate is not on the source" } });
    fireEvent.click(btn("Reject fixture"));
    await waitFor(() => expect(svc.decideFixture).toHaveBeenCalledWith(5, "DRAFT-UK-001", { decision: "reject", reason: "Rate is not on the source" }));
  });

  it("a tax reviewer sees one disabled button and one reason for the whole panel (item 27)", async () => {
    setup({ fixtures: [fx(), fx({ fixture_id: "DRAFT-UK-003" }), fx({ fixture_id: "DRAFT-UK-009" })] });
    await show(reviewer);
    expect(btn("Sign or reject fixtures")).toBeDisabled();
    expect(btn("Sign or reject fixtures")).toHaveAccessibleDescription(NOT_PUBLISHER);
    expect(screen.queryByRole("button", { name: /^(Sign|Reject) DRAFT/ })).toBeNull();
    expect(screen.getAllByText(NOT_PUBLISHER)).toHaveLength(1);
  });

  it("the pack's author cannot sign or reject, with the reason shown", async () => {
    await show({ id: 9, platform_role: "tax_publisher" });
    expect(btn("Sign or reject fixtures")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /^(Sign|Reject) DRAFT/ })).toBeNull();
    expect(screen.getAllByText(IS_AUTHOR)).toHaveLength(1);
  });

  it("Sign is disabled when actual differs from expected, Reject stays available", async () => {
    setup({ fixtures: [fx({ actual: values("19.00"), matches: false })] });
    await show(publisher);
    expect(btn("Sign DRAFT-UK-001")).toBeDisabled();
    expect(screen.getByText(MISMATCH)).toBeInTheDocument();
    expect(btn("Reject DRAFT-UK-001")).toBeEnabled();
  });

  it("shows which version's code produced the results, and a held case in words", async () => {
    const held = { tax: null, lines: [{ outcome: "NOT_DETERMINED", rate: null, tax: null }] };
    setup({ fixtures: [fx({ fixture_id: "DRAFT-UKB5-006", code_version: "3", expected: held, actual: held })] });
    await show(publisher);
    fireEvent.click(btn("Show values of DRAFT-UKB5-006"));
    expect(screen.getByText("Actual (version 3 code today)")).toBeInTheDocument();
    expect(screen.getAllByText("Line 1: NOT_DETERMINED, no tax worked out").length).toBe(2);
    expect(btn("Sign DRAFT-UKB5-006")).toBeEnabled();
  });

  it("names the taxes that make up an Indian line, so IGST and CGST + UTGST can be told apart", async () => {
    const both = { tax: "180.00", lines: [{ outcome: "STANDARD", rate: "18", tax: "180.00", components: [
      { code: "IN-CGST", rate: "9", tax: "90.00" }, { code: "IN-UTGST", rate: "9", tax: "90.00" }] }] };
    setup({ fixtures: [fx({ fixture_id: "DRAFT-INB5-003", code_version: "2", expected: both, actual: both })] });
    await show(publisher);
    fireEvent.click(btn("Show values of DRAFT-INB5-003"));
    expect(screen.getAllByText("Line 1: STANDARD, rate 18%, tax 180.00 (IN-CGST 90.00 + IN-UTGST 90.00)").length).toBe(2);
  });

  it("a decision made on another version's results does not count as signed", async () => {
    setup({ decisions: [{ fixture_id: "DRAFT-UK-001", decision: "signed", actor_id: 7, at: "2026-12-18T10:00:00Z", stale: true }] });
    await show(publisher);
    expect(screen.getByRole("status")).toHaveTextContent("0 signed · 0 rejected · 1 pending");
    expect(screen.getByText(/do not count here/)).toBeInTheDocument();
  });

  it("a signature shows on the card at once, before the reload answers (item 34)", async () => {
    await show(publisher);
    fireEvent.click(btn("Show values of DRAFT-UK-001"));
    svc.getPackFixtures.mockReturnValue(new Promise(() => {}));          // the reload never answers
    svc.decideFixture.mockResolvedValue({ fixture_id: "DRAFT-UK-001", decision: "signed", actor_id: 7, actor_label: "Chen (chen@zoiko.example)", at: "2026-12-18T10:00:00Z" });
    fireEvent.click(btn("Sign DRAFT-UK-001"));
    expect(await screen.findByText("Expected (signed)")).toBeInTheDocument();
    expect(screen.queryByText("Expected (pending signature)")).toBeNull();
    expect(screen.getByText("Signed")).toBeInTheDocument();
    expect(screen.getByText(/^by Chen \(chen@zoiko.example\) · 18 Dec 2026/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign DRAFT-UK-001" })).toBeNull();
    expect(screen.getByRole("status")).toHaveTextContent("1 signed · 0 rejected · 0 pending");
  });

  it("never shows a raw user id when a name is missing (item 35)", async () => {
    setup({ decisions: [{ fixture_id: "DRAFT-UK-001", decision: "signed", actor_id: 7341, at: "2026-12-18T10:00:00Z" }] });
    const { container } = await show(publisher);
    expect(screen.getByText(/^by an unknown account · /)).toBeInTheDocument();
    expect(container.textContent).not.toMatch(/7341/);
  });

  it("puts the result chip right of every title, whatever its decision (item 37)", async () => {
    setup({ fixtures: [fx(), fx({ fixture_id: "DRAFT-UK-003" }), fx({ fixture_id: "DRAFT-UK-009", matches: false })],
            decisions: [{ fixture_id: "DRAFT-UK-001", decision: "signed", actor_label: "Chen (c@z.example)", at: "2026-12-18T10:00:00Z" }] });
    await show(publisher);
    for (const [id, text] of [["DRAFT-UK-001", "Passed"], ["DRAFT-UK-003", "Passed"], ["DRAFT-UK-009", "Failed"]]) {
      const chip = screen.getByTestId(`result-${id}`);
      expect(chip).toHaveTextContent(text);
      expect(chip.previousElementSibling).toBe(screen.getByRole("heading", { name: new RegExp(id) }));
      expect(chip.parentElement).toHaveClass("justify-between");
    }
  });

  it("a failed decision shows the error and records nothing locally", async () => {
    svc.decideFixture.mockRejectedValue(new Error("The decision was refused."));
    await show(publisher);
    fireEvent.click(btn("Sign DRAFT-UK-001"));
    expect(await screen.findByText(/The decision was refused/)).toBeInTheDocument();
  });

  it("has no accessibility violations", async () => {
    const { container } = await show(publisher);
    expect(await axe(container)).toHaveNoViolations();
  });
});

describe("filters and rules", () => {
  it("filters fixtures by pending, signed and disagree", async () => {
    setup({ fixtures: [fx(), fx({ fixture_id: "DRAFT-UK-003" }), fx({ fixture_id: "DRAFT-UK-009", matches: false })],
            decisions: [{ fixture_id: "DRAFT-UK-001", decision: "signed", actor_id: 7, actor_label: "Chen (chen@zoiko.example)", at: "2026-12-18T10:00:00Z", reason: "ok" }] });
    await show(publisher);
    const ids = () => within(screen.getByRole("list", { name: "Fixtures" })).getAllByRole("heading").map((h) => h.textContent.split(" ")[0]);
    fireEvent.click(btn("Signed (1)"));
    expect(ids()).toEqual(["DRAFT-UK-001"]);
    expect(screen.queryByRole("button", { name: "Sign DRAFT-UK-001" })).toBeNull();   // signed: only Reject is left
    expect(screen.getByText(/^by Chen \(chen@zoiko.example\) · 18 Dec 2026/)).toBeInTheDocument();
    expect(screen.queryByText("Reason: ok")).toBeNull();                              // one line per fixture, the reason on request (item 168)
    fireEvent.click(btn("Show the reason for DRAFT-UK-001"));
    expect(screen.getByText("Reason: ok")).toBeInTheDocument();
    fireEvent.click(btn("Pending (2)"));
    expect(ids()).toEqual(["DRAFT-UK-003", "DRAFT-UK-009"]);
    fireEvent.click(btn("Disagree (1)"));
    expect(ids()).toEqual(["DRAFT-UK-009"]);
  });

  it("says whether this version implements each rule, and collapses EMPTY rules (item 31)", async () => {
    svc.getRuleComments.mockResolvedValue({ items: [], commentable: false, rules: [
      { ...rule, implementation: { state: "IMPLEMENTED", label: "Implemented by v3" } },
      { ...rule, id: "UK-R05", implementation: { state: "NOT_IMPLEMENTED", label: "Not implemented" } },
      { ...rule, id: "UK-R10", cited_value: null, implementation: { state: "OTHER_VERSION", label: "Not in this version" } }] });
    await show(reviewer);
    expect(screen.getByText("Implemented by v3")).toBeInTheDocument();
    expect(screen.getByText("Not implemented")).toBeInTheDocument();
    expect(screen.queryByText(/^UK-R10/)).toBeNull();
    fireEvent.click(btn(/Show 1 EMPTY rules/));
    expect(screen.getByText(/^UK-R10/)).toBeInTheDocument();
    expect(screen.getByText("Not in this version")).toBeInTheDocument();
  });
});

describe("helpers", () => {
  it("sign all offers only undecided fixtures whose results agree", () => {
    const fixtures = [fx(), fx({ fixture_id: "B" }), fx({ fixture_id: "C", matches: false })];
    expect(pendingToSign({ fixtures, decisions: [{ fixture_id: "B", decision: "signed" }] }).map((f) => f.fixture_id)).toEqual(["DRAFT-UK-001"]);
  });

  it("block reasons and summary", () => {
    expect(signBlockedReason(publisher, pack, fx())).toBeNull();
    expect(signBlockedReason({ id: 9, platform_role: "tax_publisher" }, pack, fx())).toBe(IS_AUTHOR);
    expect(signBlockedReason(publisher, pack, fx({ matches: false }))).toBe(MISMATCH);
    expect(reviewSummary([fx()], [])).toEqual({ signed: 0, rejected: 0, pending: 1 });
  });
});
