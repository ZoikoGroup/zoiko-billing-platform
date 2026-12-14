import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor } from "@testing-library/react";
import AccountingExportPage from "./AccountingExportPage";

vi.mock("../../service/accountingExportService", () => ({
  getExportContext: vi.fn(), downloadExportPackage: vi.fn(), listExportBatches: vi.fn(), listExportTargets: vi.fn(), runExport: vi.fn(), downloadExportJson: vi.fn(),
}));
import * as svc from "../../service/accountingExportService";

const NOT_CONNECTED = "Not connected \u2014 available once your ZoikoSuite connection is set up";
const TARGETS = {
  connection: { state: "NOT_CONNECTED", detail: "Connection unavailable" },
  items: ["file_json", "zoikosuite"],
  targets: [
    { code: "file_json", label: "JSON file download", available: true, reason: null },
    { code: "zoikosuite", label: "ZoikoSuite", available: false, reason: NOT_CONNECTED },
  ],
};
const pickPeriod = () => {
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "2026-11-01" } });
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "2026-11-30" } });
};

describe("AccountingExportPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    svc.listExportTargets.mockResolvedValue(TARGETS);
    svc.getExportContext.mockResolvedValue({ organization: "Acme Ltd", seller: "Not recorded", destination: "ZoikoSuite", environment: "development", data_as_of: "2026-12-14T10:00:00+00:00" });
    globalThis.URL.createObjectURL = vi.fn(() => "blob:x");
    globalThis.URL.revokeObjectURL = vi.fn();
  });

  it("lists batches with counts and reconciliation, showing readable target names", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [{ id: 1, period_start: "2026-11-01", period_end: "2026-11-30", target: "zoikosuite", records_sent: 12, records_failed: 0, reconciled: true, status: "completed" }] });
    render(<AccountingExportPage />);
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(screen.queryByText("Matched")).not.toBeInTheDocument();      // never inferred from the old boolean
    expect(screen.getByText("Not verified")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "ZoikoSuite" })).toBeInTheDocument();
    expect(screen.queryByText("zoikosuite")).not.toBeInTheDocument();
  });

  it("never shows internal target codes and disables ZoikoSuite with the reason", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [] });
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    expect(screen.getByRole("option", { name: "JSON file download" })).toBeEnabled();
    expect(screen.getByRole("option", { name: /ZoikoSuite/ })).toBeDisabled();
    expect(screen.getByText(`ZoikoSuite: ${NOT_CONNECTED}`)).toBeInTheDocument();
    expect(screen.queryByText("file_json")).not.toBeInTheDocument();
    expect(screen.queryByText("zoikosuite")).not.toBeInTheDocument();
  });

  it("with only plain codes from an older server, ZoikoSuite is treated as not connected (fail closed)", async () => {
    svc.listExportTargets.mockResolvedValue({ items: ["file_json", "zoikosuite"] });
    svc.listExportBatches.mockResolvedValue({ items: [] });
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    expect(screen.getByRole("option", { name: /ZoikoSuite/ })).toBeDisabled();
  });

  it("downloads the JSON file for a period, audit-logged server side, and runs no push export", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [] });
    svc.downloadExportJson.mockResolvedValue({ batch: "export-abc", record_count: 3, nothing_to_export: false, records: [{}, {}, {}] });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /download json file/i }));
    await waitFor(() => expect(svc.downloadExportJson).toHaveBeenCalledWith({ period_start: "2026-11-01", period_end: "2026-11-30" }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(svc.runExport).not.toHaveBeenCalled();
    expect(await screen.findByText(/Downloaded 3 records as a JSON file\. Downloaded . not posted to ZoikoSuite\./)).toBeInTheDocument();
    click.mockRestore();
  });

  it("a period with no records says nothing to export and saves no file", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [] });
    svc.downloadExportJson.mockResolvedValue({ batch: "export-abc", record_count: 0, nothing_to_export: true, records: [] });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /download json file/i }));
    expect(await screen.findByText("Nothing to export for this period")).toBeInTheDocument();
    expect(click).not.toHaveBeenCalled();
    click.mockRestore();
  });

  it("exports to a connected ZoikoSuite then reloads, and shows nothing-to-export for an empty period", async () => {
    svc.listExportTargets.mockResolvedValue({ items: ["file_json", "zoikosuite"], targets: [
      { code: "file_json", label: "JSON file download", available: true },
      { code: "zoikosuite", label: "ZoikoSuite", available: true },
    ] });
    svc.listExportBatches.mockResolvedValue({ items: [] });
    svc.runExport.mockResolvedValueOnce({}).mockResolvedValueOnce({ nothing_to_export: true });
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    fireEvent.change(screen.getByLabelText("Target"), { target: { value: "zoikosuite" } });
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /export period/i }));
    await waitFor(() => expect(svc.runExport).toHaveBeenCalledWith({ target: "zoikosuite", period_start: "2026-11-01", period_end: "2026-11-30" }));
    expect(await screen.findByText(/Export finished/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /export period/i }));
    expect(await screen.findByText("Nothing to export for this period")).toBeInTheDocument();
  });

  it("does not run when only ZoikoSuite is offered and it is not connected", async () => {
    svc.listExportTargets.mockResolvedValue({ items: ["zoikosuite"], targets: [{ code: "zoikosuite", label: "ZoikoSuite", available: false, reason: NOT_CONNECTED }] });
    svc.listExportBatches.mockResolvedValue({ items: [] });
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    pickPeriod();
    expect(screen.getByRole("button", { name: /export period/i })).toBeDisabled();
  });

  it("shows a not-connected card with disabled controls and the header context", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [] });
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    expect(screen.getByText(/Not connected . Connection unavailable/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send to ZoikoSuite" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Check connection" })).toBeDisabled();
    expect(await screen.findByText("Acme Ltd")).toBeInTheDocument();
    expect(screen.getByText("development")).toBeInTheDocument();
  });

  it("states come from the server: submitted batches are awaiting confirmation, empty ones say nothing to export", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [
      { id: 1, period_start: "2026-11-01", period_end: "2026-11-30", target: "zoikosuite", records_sent: 4, records_failed: 0, reconciled: true, status: "completed", delivery_state: "SUBMITTED_PENDING", reconciliation_state: "NOT_VERIFIED" },
      { id: 2, period_start: "2026-10-01", period_end: "2026-10-31", target: "zoikosuite", records_sent: 0, records_failed: 0, reconciled: true, status: "completed", delivery_state: "READY", reconciliation_state: "NOTHING_TO_EXPORT" },
    ] });
    render(<AccountingExportPage />);
    expect(await screen.findByText(/Submitted . awaiting confirmation/)).toBeInTheDocument();
    expect(screen.getByText("Nothing to export")).toBeInTheDocument();
    expect(screen.queryByText("Matched")).not.toBeInTheDocument();
    expect(screen.queryByText("Posted")).not.toBeInTheDocument();
  });

  it("downloads the CSV+JSON package and says it was not posted to ZoikoSuite", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [] });
    svc.downloadExportPackage.mockResolvedValue({ data: new Blob(["zip"], { type: "application/zip" }) });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<AccountingExportPage />);
    await screen.findByText("No exports yet");
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /download csv \+ json package/i }));
    await waitFor(() => expect(svc.downloadExportPackage).toHaveBeenCalledWith({ period_start: "2026-11-01", period_end: "2026-11-30" }));
    expect(await screen.findByText(/not posted to ZoikoSuite/)).toBeInTheDocument();
    expect(click).toHaveBeenCalled();
    click.mockRestore();
  });
});
