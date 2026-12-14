import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";

/**
 * Audit & Evidence → Filters → From / To.
 *
 * Regression: the bounds could not be typed with the keyboard. The selected
 * quick-range preset was re-derived from the dates on every render and the
 * From/To inputs only rendered while it was "Custom" — so a typed range that
 * happened to equal a preset unmounted the input mid-typing, and "Custom"
 * was a no-op once a preset was active (no inputs to type into at all). Every
 * intermediate value a native date input emits while the year is typed
 * (0002-…, 0020-…, 0202-…) was also sent straight to the server.
 */

const { listPlatformAuditLogs, listSubscriptionAuditLogs, listCommercialAccounts, listSuperAdminUsers, verifyAuditChain } =
  vi.hoisted(() => ({
    listPlatformAuditLogs: vi.fn(),
    listSubscriptionAuditLogs: vi.fn(),
    listCommercialAccounts: vi.fn(),
    listSuperAdminUsers: vi.fn(),
    verifyAuditChain: vi.fn(),
  }));

vi.mock("../../service/commercialService", () => ({
  listPlatformAuditLogs,
  listSubscriptionAuditLogs,
  listCommercialAccounts,
  listSuperAdminUsers,
  verifyAuditChain,
}));
vi.mock("../../utils/export-helpers", () => ({ downloadCSV: vi.fn() }));

import AuditLogsPage from "./AuditLogsPage";

function isoDay(date) {
  const m = `${date.getMonth() + 1}`.padStart(2, "0");
  const d = `${date.getDate()}`.padStart(2, "0");
  return `${date.getFullYear()}-${m}-${d}`;
}

function last7Bounds() {
  const today = new Date();
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const from = new Date(start);
  from.setDate(from.getDate() - 6);
  return { from: isoDay(from), to: isoDay(start) };
}

const callsWith = (predicate) => listPlatformAuditLogs.mock.calls.map((c) => c[0]).filter(predicate);

// What Chrome's <input type="date"> emits while DD, MM, YYYY are typed: no
// event until every segment holds something, then one per year digit.
function typeDateLikeChrome(input, iso) {
  const [year, month, day] = iso.split("-");
  for (let i = 1; i <= 4; i += 1) {
    const partialYear = year.slice(0, i).padStart(4, "0");
    fireEvent.change(input, { target: { value: `${partialYear}-${month}-${day}` } });
  }
}

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/super-admin/audit-logs"]}>
      <AuditLogsPage />
    </MemoryRouter>
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  listPlatformAuditLogs.mockResolvedValue({ logs: [], total: 0 });
  listSubscriptionAuditLogs.mockResolvedValue({ logs: [], total: 0 });
  listCommercialAccounts.mockResolvedValue({ accounts: [] });
  listSuperAdminUsers.mockResolvedValue({ users: [] });
  verifyAuditChain.mockResolvedValue({ verified: true, total_records: 0 });
});

describe("Audit & Evidence date filters", () => {
  it("keeps a keyboard-typed From date and filters by it once complete", async () => {
    renderPage();
    const from = await screen.findByLabelText("From");
    await waitFor(() => expect(listPlatformAuditLogs).toHaveBeenCalled());

    typeDateLikeChrome(from, "2026-12-04");
    expect(from).toHaveValue("2026-12-04");

    await waitFor(() => expect(callsWith((p) => p.date_from === "2026-12-04")).toHaveLength(1));
    // None of the half-typed years reached the server.
    expect(callsWith((p) => p.date_from && p.date_from !== "2026-12-04")).toHaveLength(0);
    expect(screen.getByLabelText("From")).toHaveValue("2026-12-04");
  });

  it("types a range equal to a preset without the inputs disappearing", async () => {
    const { from: wantFrom, to: wantTo } = last7Bounds();
    renderPage();
    const from = await screen.findByLabelText("From");
    const to = screen.getByLabelText("To");

    typeDateLikeChrome(from, wantFrom);
    typeDateLikeChrome(to, wantTo);

    await waitFor(() =>
      expect(callsWith((p) => p.date_from === wantFrom && p.date_to === wantTo).length).toBeGreaterThan(0)
    );
    // Same input elements, still mounted, still holding what was typed.
    expect(from).toBeInTheDocument();
    expect(to).toBeInTheDocument();
    expect(from).toHaveValue(wantFrom);
    expect(to).toHaveValue(wantTo);
    expect(screen.getByRole("button", { name: "Custom" })).toHaveAttribute("aria-pressed", "true");
  });

  it("accepts typing through user-event", async () => {
    const user = userEvent.setup();
    renderPage();
    const from = await screen.findByLabelText("From");
    await user.type(from, "2026-11-30");
    expect(from).toHaveValue("2026-11-30");
    await waitFor(() => expect(callsWith((p) => p.date_from === "2026-11-30")).toHaveLength(1));
  });

  it("does not wipe or send a partially typed date", async () => {
    renderPage();
    const from = await screen.findByLabelText("From");
    typeDateLikeChrome(from, "2026-12-04");
    await waitFor(() => expect(callsWith((p) => p.date_from === "2026-12-04")).toHaveLength(1));
    const before = listPlatformAuditLogs.mock.calls.length;

    // The operator clears the year segment to retype it: the browser reports
    // "" with validity.badInput (day + month still filled in).
    Object.defineProperty(from, "validity", { configurable: true, value: { badInput: true } });
    fireEvent.change(from, { target: { value: "" } });
    fireEvent.blur(from);

    await new Promise((r) => setTimeout(r, 600));
    // No request — neither for the half date nor one dropping the filter.
    expect(listPlatformAuditLogs.mock.calls.length).toBe(before);
    expect(screen.getByText(/enter a full date/i)).toBeInTheDocument();
  });

  it("shows an inline message for From after To and does not send that range", async () => {
    renderPage();
    const from = await screen.findByLabelText("From");
    const to = screen.getByLabelText("To");

    typeDateLikeChrome(from, "2026-12-10");
    await waitFor(() => expect(callsWith((p) => p.date_from === "2026-12-10")).toHaveLength(1));

    typeDateLikeChrome(to, "2026-12-01");
    expect(await screen.findByText(/to is before from/i)).toBeInTheDocument();
    expect(to).toHaveValue("2026-12-01");
    expect(callsWith((p) => p.date_to === "2026-12-01")).toHaveLength(0);

    // Fixing it applies the range and clears the message.
    typeDateLikeChrome(to, "2026-12-20");
    await waitFor(() =>
      expect(callsWith((p) => p.date_from === "2026-12-10" && p.date_to === "2026-12-20")).toHaveLength(1)
    );
    expect(screen.queryByText(/to is before from/i)).not.toBeInTheDocument();
  });

  it("fills both fields from a preset, switches to Custom on edit, and Reset clears them", async () => {
    const { from: wantFrom, to: wantTo } = last7Bounds();
    renderPage();
    await screen.findByLabelText("From");

    fireEvent.click(screen.getByRole("button", { name: "Last 7 days" }));
    expect(screen.getByLabelText("From")).toHaveValue(wantFrom);
    expect(screen.getByLabelText("To")).toHaveValue(wantTo);
    expect(screen.getByRole("button", { name: "Last 7 days" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(callsWith((p) => p.date_from === wantFrom && p.date_to === wantTo).length).toBeGreaterThan(0));

    // "Custom" keeps the bounds and the inputs.
    fireEvent.click(screen.getByRole("button", { name: "Custom" }));
    expect(screen.getByLabelText("From")).toHaveValue(wantFrom);

    fireEvent.click(screen.getByRole("button", { name: "Last 7 days" }));
    typeDateLikeChrome(screen.getByLabelText("From"), "2020-01-01");
    expect(screen.getByRole("button", { name: "Custom" })).toHaveAttribute("aria-pressed", "true");
    await waitFor(() => expect(callsWith((p) => p.date_from === "2020-01-01" && p.date_to === wantTo).length).toBe(1));

    fireEvent.click(screen.getByRole("button", { name: /reset/i }));
    await waitFor(() => expect(screen.getByLabelText("From")).toHaveValue(""));
    expect(screen.getByLabelText("To")).toHaveValue("");
    await waitFor(() => {
      const last = listPlatformAuditLogs.mock.calls.at(-1)[0];
      expect(last.date_from).toBeUndefined();
      expect(last.date_to).toBeUndefined();
    });
  });
});
