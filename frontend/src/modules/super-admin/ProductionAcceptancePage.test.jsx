import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { getProductionAcceptanceReport } = vi.hoisted(() => ({ getProductionAcceptanceReport: vi.fn() }));
vi.mock("../../service/commercialService", () => ({ getProductionAcceptanceReport }));

import ProductionAcceptancePage, { AUTO_REFRESH_MS, parseServerDate } from "./ProductionAcceptancePage";

const report = (generatedAt = new Date().toISOString()) => ({
  generated_at: generatedAt,
  overall_status: "CONDITIONAL",
  summary: "Conditionally ready. No criteria are failing, but 1 need attention before an unconditional go-live: FIN-02.",
  items: [
    { id: "FIN-02", criterion: "Issued invoices cannot be destructively edited.", status: "WARNING", evidence: "e1" },
    { id: "PAY-01", criterion: "Webhooks verify signatures.", status: "PASS", evidence: "e2" },
  ],
});

beforeEach(() => {
  vi.clearAllMocks();
  getProductionAcceptanceReport.mockImplementation(() => Promise.resolve(report()));
});
afterEach(() => vi.useRealTimers());

describe("ProductionAcceptancePage", () => {
  it("keeps the Blocking filter clickable at zero and says nothing is blocking", async () => {
    render(<ProductionAcceptancePage embedded />);
    const blocking = await screen.findByRole("button", { name: /blocking/i });
    expect(blocking).toBeEnabled();
    fireEvent.click(blocking);
    expect(screen.getByText(/nothing is blocking go-live/i)).toBeInTheDocument();
    expect(screen.queryByText("FIN-02", { selector: "p" })).not.toBeInTheDocument();
  });

  it("re-runs the assessment on demand without blanking the checklist", async () => {
    render(<ProductionAcceptancePage embedded />);
    await screen.findByRole("button", { name: /re-run now/i });
    expect(screen.getByText(/re-checks automatically every 5 min/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /re-run now/i }));
    expect(screen.getByText("Webhooks verify signatures.")).toBeInTheDocument();
    await waitFor(() => expect(getProductionAcceptanceReport).toHaveBeenCalledTimes(2));
  });

  it("re-runs automatically while the page is open", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    render(<ProductionAcceptancePage embedded />);
    await screen.findByRole("button", { name: /re-run now/i });
    expect(getProductionAcceptanceReport).toHaveBeenCalledTimes(1);

    await act(async () => {
      vi.advanceTimersByTime(AUTO_REFRESH_MS + 10);
    });
    await waitFor(() => expect(getProductionAcceptanceReport).toHaveBeenCalledTimes(2));
  });

  it("does not show an overall verdict banner", async () => {
    render(<ProductionAcceptancePage embedded />);
    await screen.findByRole("button", { name: /re-run now/i });
    expect(screen.queryByText(/overall verdict/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/conditionally ready/i)).not.toBeInTheDocument();
    // The checklist itself still shows each item's status.
    expect(screen.getByText("Issued invoices cannot be destructively edited.")).toBeInTheDocument();
  });

  it("keeps showing the previous assessment if a re-run fails", async () => {
    render(<ProductionAcceptancePage embedded />);
    await screen.findByRole("button", { name: /re-run now/i });
    getProductionAcceptanceReport.mockRejectedValueOnce(new Error("server busy"));
    fireEvent.click(screen.getByRole("button", { name: /re-run now/i }));
    expect(await screen.findByText(/re-run failed: server busy/i)).toBeInTheDocument();
    expect(screen.getByText("Webhooks verify signatures.")).toBeInTheDocument();
  });
});

describe("ProductionAcceptancePage — plain language", () => {
  it("reads the server's zone-less timestamp as UTC, so a fresh report is not flagged stale", async () => {
    // FastAPI serializes datetime.utcnow() without a "Z".
    const naiveUtc = new Date().toISOString().replace("Z", "");
    getProductionAcceptanceReport.mockImplementation(() => Promise.resolve(report(naiveUtc)));
    render(<ProductionAcceptancePage embedded />);
    expect(await screen.findByText(/just now/i)).toBeInTheDocument();
    expect(screen.queryByText(/did not complete/i)).not.toBeInTheDocument();
  });

  it("parses zone-less timestamps as UTC and leaves explicit offsets alone", () => {
    expect(parseServerDate("2026-12-09T09:39:00").toISOString()).toBe("2026-12-09T09:39:00.000Z");
    expect(parseServerDate("2026-12-09T09:39:00+05:30").toISOString()).toBe("2026-12-09T04:09:00.000Z");
    expect(parseServerDate(null)).toBeNull();
  });

  it("gives each requirement a plain title and keeps the official wording", async () => {
    render(<ProductionAcceptancePage embedded />);
    expect(await screen.findByText("Issued invoices can't be edited or deleted")).toBeInTheDocument();
    expect(screen.getByText("Issued invoices cannot be destructively edited.")).toBeInTheDocument();
    expect(screen.getByText(/no blockers, but 1 requirement still needs work/i)).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Invoices & finance" })).toBeInTheDocument();
  });

  it("previews long evidence and expands it on demand", async () => {
    const long = "is_placeholder_pricing is set. " + "x".repeat(300);
    getProductionAcceptanceReport.mockImplementation(() =>
      Promise.resolve({ ...report(), items: [{ id: "COM-01", criterion: "c", status: "WARNING", evidence: long }] })
    );
    render(<ProductionAcceptancePage embedded />);
    const toggle = await screen.findByRole("button", { name: /show full details/i });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(toggle);
    expect(screen.getByRole("button", { name: /show less/i })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("is_placeholder_pricing", { selector: "code" })).toBeInTheDocument();
  });
});
