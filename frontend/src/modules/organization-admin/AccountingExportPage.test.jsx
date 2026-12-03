import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import AccountingExportPage from "./AccountingExportPage";

vi.mock("../../service/accountingExportService", () => ({
  listExportBatches: vi.fn(), listExportTargets: vi.fn(), runExport: vi.fn(),
}));
import * as svc from "../../service/accountingExportService";

describe("AccountingExportPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    svc.listExportTargets.mockResolvedValue({ items: ["file_json", "zoikosuite"] });
  });

  it("lists batches with counts and reconciliation", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [{ id: 1, period_start: "2026-11-01", period_end: "2026-11-30", target: "zoikosuite", records_sent: 12, records_failed: 0, reconciled: true, status: "completed" }] });
    render(<AccountingExportPage />);
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(screen.getByText("Matched")).toBeInTheDocument();
  });

  it("exports a period then reloads", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [] });
    svc.runExport.mockResolvedValue({});
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-11-01" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-11-30" } });
    fireEvent.click(screen.getByRole("button", { name: /export period/i }));
    await waitFor(() => expect(svc.runExport).toHaveBeenCalledWith({ target: "file_json", period_start: "2026-11-01", period_end: "2026-11-30" }));
  });
});
