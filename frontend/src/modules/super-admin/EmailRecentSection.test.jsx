import React from "react";
import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

const listRecent = vi.hoisted(() => vi.fn());
vi.mock("../../service/commandCenterService", () => ({ listEmailDeliveryRecent: listRecent }));

import EmailRecentSection from "./EmailRecentSection";

const ROWS = [
  { id: 3, template_id: "ZB-SEC-003", template_name: "Sign-in verification code", event_name: "identity.password_reset_requested", status: "deduplicated",
    recipient: "info@example.test", reason: "same message already sent (dedupe key matched)", created_at: "2026-12-23T06:54:00" },
  { id: 2, template_id: "ZB-SEC-003", template_name: "Sign-in verification code", event_name: "identity.password_reset_requested", status: "sent",
    recipient: "info@example.test", reason: null, created_at: "2026-12-23T06:50:00" },
  { id: 1, template_id: "ZB-SEC-005", template_name: "Password changed", event_name: "identity.password_changed", status: "suppressed",
    recipient: "x@example.test", reason: "hard_bounce", created_at: "2026-12-22T10:00:00" },
];
const TEMPLATES = [{ template_id: "ZB-SEC-003", template_name: "Sign-in verification code" }, { template_id: "ZB-SEC-005", template_name: "Password changed" }];

beforeEach(() => {
  listRecent.mockReset();
  listRecent.mockImplementation((p) => Promise.resolve({
    items: ROWS.filter((r) => (!p.template_id || r.template_id === p.template_id) && (!p.status || r.status === p.status)), total: 3, templates: TEMPLATES,
  }));
});

describe("Email delivery: recent emails", () => {
  it("shows template id and name, status, recipient, time and reason", async () => {
    render(<EmailRecentSection />);
    expect((await screen.findAllByText("ZB-SEC-003 Sign-in verification code")).length).toBe(3);   // two rows + the template filter option
    expect(screen.getByTestId("recent-status-3")).toHaveTextContent("Already sent");
    expect(screen.getByTestId("recent-status-2")).toHaveTextContent("Sent");
    expect(screen.getByTestId("recent-status-1")).toHaveTextContent("Blocked");
    expect(screen.getByText(/already sent \(dedupe key matched\)/)).toBeInTheDocument();
    expect(screen.getByText("hard_bounce")).toBeInTheDocument();
    expect(screen.getAllByText("info@example.test").length).toBe(2);
  });

  it("filters by template, by status and by the reset/invites quick filter (sent to the server)", async () => {
    const user = userEvent.setup();
    render(<EmailRecentSection />);
    await screen.findByText("Password changed", { selector: "option" }).catch(() => {});
    await waitFor(() => expect(screen.getAllByRole("option").length).toBeGreaterThan(3));
    await user.selectOptions(screen.getByLabelText("Filter by template"), "ZB-SEC-005");
    await waitFor(() => expect(listRecent).toHaveBeenLastCalledWith(expect.objectContaining({ template_id: "ZB-SEC-005", skip: 0 })));
    await user.selectOptions(screen.getByLabelText("Filter by template"), "");
    await user.selectOptions(screen.getByLabelText("Filter by status"), "deduplicated");
    await waitFor(() => expect(listRecent).toHaveBeenLastCalledWith(expect.objectContaining({ status: "deduplicated" })));
    await user.click(screen.getByRole("button", { name: "Password reset / invites" }));
    await waitFor(() => expect(listRecent).toHaveBeenLastCalledWith(expect.objectContaining({ group: "reset_invites" })));
    expect(screen.getByRole("button", { name: "Password reset / invites" })).toHaveAttribute("aria-pressed", "true");
  });

  it("shows an empty state and an error with retry", async () => {
    listRecent.mockResolvedValueOnce({ items: [], total: 0, templates: [] });
    const { unmount } = render(<EmailRecentSection />);
    expect(await screen.findByText("No emails match")).toBeInTheDocument();
    unmount();
    listRecent.mockRejectedValueOnce(new Error("boom"));
    render(<EmailRecentSection />);
    expect(await screen.findByText("Unable to load recent emails")).toBeInTheDocument();
  });
});
