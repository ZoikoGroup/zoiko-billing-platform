// Items 221, 224 and 235: the My actions page, its badge and the Next step panel show one list and never act by themselves.
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { axe, toHaveNoViolations } from "jest-axe";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), role: "org_admin" }));
vi.mock("../../service/api", () => ({ api: { get: m.get, post: m.post }, AUTH_INVALID_EVENT: "x" }));
vi.mock("../../context/AuthContext", () => ({ useAuth: () => ({ role: m.role, user: { role: m.role } }) }));

import { resetMyActions } from "../../hooks/useMyActions";
import MyActionsPage from "./MyActionsPage";
import { sentTo } from "../../service/myActionsService";

const row = (over) => ({ key: "k", kind: "x", group: "decide", title: "T", who: null, when: null, preview: null, link: "/x", button: "Review", waits_for: null, note: null, ...over });
const ITEMS = [
  row({ key: "market_availability:9", title: "#9 · AU GST · Services to consumers", who: "Rev (rev@zoiko.example)", when: "2026-12-29T08:00:00+00:00", preview: "Opens AU GST for services to consumers", link: "/super-admin/tax/availability?open=9" }),
  row({ key: "setup:4:open", group: "do", title: "Ask Zoiko to open automatic tax", button: "Ask Zoiko to open it", link: "/billing/tax/governance/country-setup?country=AU&entity=4&step=7" }),
  row({ key: "regime_migration:3", group: "waiting", title: "Move to governed tax", button: "Open", waits_for: "Ravi Kumar (Finance Approver)", note: "You requested this.", link: "/billing/approvals?open=regime_migration:3" }),
];
const answer = (items) => ({ items, counts: { decide: 1, do: 1, waiting: 1, policy: 0, mine: items.filter((i) => ["decide", "do"].includes(i.group)).length } });
const at = (ui, path = "/billing/my-actions") => render(<MemoryRouter initialEntries={[path]}>{ui}</MemoryRouter>);

expect.extend(toHaveNoViolations);
beforeEach(() => { vi.clearAllMocks(); resetMyActions(); m.role = "org_admin"; m.get.mockResolvedValue(answer(ITEMS)); window.localStorage.clear(); });

describe("My actions page", () => {
  it("says what it is, who asked, when, what changes, and opens it in place", async () => {
    const { container } = at(<MyActionsPage />);
    const mine = await screen.findByTestId("actions-group-decide");
    expect(within(mine).getByText("#9 · AU GST · Services to consumers")).toBeInTheDocument();
    expect(within(mine).getByText("Opens AU GST for services to consumers")).toBeInTheDocument();
    expect(within(mine).getByText(/Asked by Rev \(rev@zoiko.example\) · /)).toBeInTheDocument();
    expect(within(mine).getByRole("link", { name: /Review: #9/ })).toHaveAttribute("href", "/super-admin/tax/availability?open=9");
    const waiting = screen.getByTestId("actions-group-waiting");
    expect(within(waiting).getByText("Waiting for: Ravi Kumar (Finance Approver)")).toBeInTheDocument();
    expect(screen.getByText("2 things need you.")).toBeInTheDocument();
    expect(await axe(container)).toHaveNoViolations();
  });

  it("reads the staff list for Zoiko's people and never posts anything", async () => {
    m.role = "super_admin";
    at(<MyActionsPage />, "/super-admin/my-actions");
    await screen.findByTestId("actions-group-decide");
    expect(m.get).toHaveBeenCalledWith("/api/super-admin/my-actions");
    expect(m.post).not.toHaveBeenCalled();
  });

  it("says when there is nothing, and offers to try again after a failure", async () => {
    m.get.mockResolvedValue(answer([]));
    const { unmount } = at(<MyActionsPage />);
    expect(await screen.findByText("You're all caught up")).toBeInTheDocument();
    unmount(); resetMyActions(); m.get.mockRejectedValueOnce(new Error("down"));
    at(<MyActionsPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByText("You're all caught up")).toBeInTheDocument();
  });

  it("is read again after a decision", async () => {
    at(<MyActionsPage />);
    await screen.findByTestId("actions-group-decide");
    m.get.mockResolvedValue(answer([]));
    act(() => { window.dispatchEvent(new Event("zoiko:approvals-changed")); });
    expect(await screen.findByText("You're all caught up")).toBeInTheDocument();
  });
});

it("asks who a request went to, and a failed answer is only a missing sentence", async () => {
  m.get.mockResolvedValueOnce({ text: "Sent to info@example.com and 1 other" });
  expect(await sentTo("super_admin", "rule_pack:4")).toEqual({ text: "Sent to info@example.com and 1 other" });
  expect(m.get).toHaveBeenCalledWith("/api/super-admin/my-actions/sent-to", { params: { key: "rule_pack:4" } });
  m.get.mockRejectedValueOnce(new Error("no"));
  expect(await sentTo("org_admin", "x:1")).toBeNull();
});
