import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, cleanup, fireEvent } from "@testing-library/react";

import { axe } from "../../test/a11y";

const { svc } = vi.hoisted(() => ({
  svc: Object.fromEntries(["getRuleComments", "addRuleComment", "getPackFixtures", "decideFixture"].map((k) => [k, vi.fn()])),
}));
vi.mock("./rulePackReviewService", () => ({
  getRuleComments: (...a) => svc.getRuleComments(...a), addRuleComment: (...a) => svc.addRuleComment(...a),
  getPackFixtures: (...a) => svc.getPackFixtures(...a), decideFixture: (...a) => svc.decideFixture(...a),
}));

import { RulePackReviewPanel, signBlockedReason, reviewSummary, IS_AUTHOR, MISMATCH, NOT_PUBLISHER } from "./RulePackReviewPanel";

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
    await screen.findByText(/Review status/);
    await screen.findAllByRole("button", { name: /^Sign / });   // the fixtures load after the status line; wait for them
  }
  return view;
};
const btn = (name) => screen.getByRole("button", { name });

describe("comments", () => {
  it.each([["tax_reviewer", reviewer], ["tax_publisher", publisher]])("%s can read, add and reply", async (_r, user) => {
    setup({ comments: [{ id: 1, rule_id: "UK-R01", text: "Which source?", actor_id: 8, actor_role: "tax_reviewer", at: "2026-12-18T10:00:00Z", parent_id: null }] });
    svc.addRuleComment.mockResolvedValue({});
    await show(user);
    expect(screen.getByText("Which source?")).toBeInTheDocument();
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
    const { container } = render(<RulePackReviewPanel pack={pack} user={{ id: 3, platform_role: "platform_administrator" }} />);
    expect(container).toBeEmptyDOMElement();
    expect(svc.getRuleComments).not.toHaveBeenCalled();
  });

  it.each(["ACTIVE", "APPROVED", "SCHEDULED", "SUPERSEDED", "REJECTED"])("is hidden when the pack is %s", (status) => {
    const { container } = render(<RulePackReviewPanel pack={{ ...pack, status }} user={publisher} />);
    expect(container).toBeEmptyDOMElement();
    expect(svc.getRuleComments).not.toHaveBeenCalled();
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
    expect(screen.getByRole("status")).toHaveTextContent("1 signed, 1 rejected, 1 pending");
    expect(screen.getAllByText("Expected (pending signature)").length).toBe(3);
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

  it("a tax reviewer sees the buttons disabled with a plain reason", async () => {
    await show(reviewer);
    expect(btn("Sign DRAFT-UK-001")).toBeDisabled();
    expect(btn("Reject DRAFT-UK-001")).toBeDisabled();
    expect(screen.getAllByText(NOT_PUBLISHER).length).toBe(2);
  });

  it("the pack's author cannot sign or reject, with the reason shown", async () => {
    await show({ id: 9, platform_role: "tax_publisher" });
    expect(btn("Sign DRAFT-UK-001")).toBeDisabled();
    expect(btn("Reject DRAFT-UK-001")).toBeDisabled();
    expect(screen.getAllByText(IS_AUTHOR).length).toBe(2);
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
    expect(screen.getByText("Actual (version 3 code today)")).toBeInTheDocument();
    expect(screen.getAllByText("Line 1: NOT_DETERMINED, no tax worked out").length).toBe(2);
    expect(btn("Sign DRAFT-UKB5-006")).toBeEnabled();
  });

  it("a decision made on another version's results does not count as signed", async () => {
    setup({ decisions: [{ fixture_id: "DRAFT-UK-001", decision: "signed", actor_id: 7, at: "2026-12-18T10:00:00Z", stale: true }] });
    await show(publisher);
    expect(screen.getByRole("status")).toHaveTextContent("0 signed, 0 rejected, 1 pending");
    expect(screen.getByText(/do not count here/)).toBeInTheDocument();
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

describe("helpers", () => {
  it("block reasons and summary", () => {
    expect(signBlockedReason(publisher, pack, fx())).toBeNull();
    expect(signBlockedReason({ id: 9, platform_role: "tax_publisher" }, pack, fx())).toBe(IS_AUTHOR);
    expect(signBlockedReason(publisher, pack, fx({ matches: false }))).toBe(MISMATCH);
    expect(reviewSummary([fx()], [])).toEqual({ signed: 0, rejected: 0, pending: 1 });
  });
});
