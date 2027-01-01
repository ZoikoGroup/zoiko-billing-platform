import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("./migrationConfirmService", () => ({ listRegimeMigrationCards: vi.fn(), decideRegimeMigration: vi.fn() }));
import * as svc from "./migrationConfirmService";
import MigrationConfirmationCard from "./MigrationConfirmationCard";

const card = { kind: "regime_migration", id: 5, status: "APPROVED", organization_name: "Acme Ltd",
  seller_entity: { legal_name: "Acme UK Ltd", country_code: "GB" }, effective_date: "2027-01-01", reason: "Pilot",
  readiness: [{ label: "Registration verified", status: "ok" }, { label: "Open drafts are re-quoted", status: "info" }],
  dry_run: { checked: 10, differ: 2, not_determined: 1, legacy_tax_total: "100.00", governed_tax_total: "104.00" },
  chain: [{ step: "Requested", by: "Org Admin", at: "2026-12-01T10:00:00Z" },
          { step: "Approved", by: "The organization's Finance Approver", at: "2026-12-02T10:00:00Z" },
          { step: "Zoiko confirmation", by: "Tenant Tax Approver (MFA)", at: null, waiting: true }] };

beforeEach(() => vi.clearAllMocks());

describe("Tenant approvals: move to governed tax", () => {
  it("shows the readiness checklist, the dry run and the approval chain", async () => {
    svc.listRegimeMigrationCards.mockResolvedValue({ items: [card], recent_rollbacks: [] });
    render(<MigrationConfirmationCard />);
    expect(await screen.findByText(/Move to governed tax #5: Acme Ltd/)).toBeInTheDocument();
    expect(screen.getByText(/Registration verified/)).toBeInTheDocument();
    expect(screen.getByText(/10 checked, 2 would differ, 1 not determined/)).toBeInTheDocument();
    expect(screen.getByText(/The organization's Finance Approver/)).toBeInTheDocument();
    expect(screen.getByText(/waiting for you/)).toBeInTheDocument();
  });

  it("item 391: names who did each step, says when it was the same person, and shows why this approver can't decide", async () => {
    const who = "Olga Admin (olga@example.com)";
    svc.listRegimeMigrationCards.mockResolvedValue({ recent_rollbacks: [], items: [{ ...card, can_decide: false,
      reason_if_not: "Someone who requested or approved step 1 can't confirm step 2",
      chain: [{ ...card.chain[0], person: who }, { ...card.chain[1], person: who, same_person_as: "Requested" }, { ...card.chain[2], person: null }] }],
      recent_confirmed: [{ ...card, id: 4, status: "APPLIED", organization_name: "Beta Ltd", chain: [{ ...card.chain[0], person: "Bo (bo@example.com)" }] }] });
    render(<MigrationConfirmationCard />);
    expect(await screen.findByText("Someone who requested or approved step 1 can't confirm step 2")).toBeInTheDocument();
    expect(screen.getAllByText(/Olga Admin \(olga@example.com\)/)).toHaveLength(2);
    expect(screen.getAllByText("Same person as “Requested”")).toHaveLength(1);
    expect(screen.getByText(/waiting for another approver/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm the move|Decline/ })).toBeNull();
    expect(within(screen.getByRole("list", { name: "Who did each step for Beta Ltd" })).getByText(/Bo \(bo@example.com\)/)).toBeInTheDocument();
  });

  it("confirms through the MFA-aware call and reloads", async () => {
    svc.listRegimeMigrationCards.mockResolvedValue({ items: [card], recent_rollbacks: [] });
    svc.decideRegimeMigration.mockResolvedValue({ status: "CONFIRMED" });
    render(<MigrationConfirmationCard />);
    await userEvent.click(await screen.findByRole("button", { name: /Confirm the move/ }));
    // Item 78: a reason of at least 10 characters, as for every other approval.
    const dialog = await screen.findByRole("dialog");
    const box = within(dialog).getByRole("textbox");
    const send = within(dialog).getAllByRole("button").at(-1);
    await userEvent.type(box, "ok");
    await userEvent.click(send);
    expect(svc.decideRegimeMigration).not.toHaveBeenCalled();
    await userEvent.clear(box);
    await userEvent.type(box, "Checked the readiness list");
    await userEvent.click(send);
    await waitFor(() => expect(svc.decideRegimeMigration).toHaveBeenCalledWith(5, true, expect.objectContaining({ reason: "Checked the readiness list" })));
    expect(await screen.findByText(/Confirmed the move for Acme Ltd/)).toBeInTheDocument();
  });

  it("lists a rollback with its reason, read-only", async () => {
    svc.listRegimeMigrationCards.mockResolvedValue({ items: [], recent_rollbacks: [{ ...card, id: 6, status: "ROLLED_BACK",
      rolled_back_reason: "Pilot paused by the finance team", rolled_back_at: "2026-12-10T10:00:00Z" }] });
    render(<MigrationConfirmationCard />);
    expect(await screen.findByText(/Pilot paused by the finance team/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Confirm the move/ })).toBeNull();
  });

  it("shows nothing when there is nothing to do", async () => {
    svc.listRegimeMigrationCards.mockResolvedValue({ items: [], recent_rollbacks: [] });
    const { container } = render(<MigrationConfirmationCard />);
    await waitFor(() => expect(svc.listRegimeMigrationCards).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
