import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import AccountingExportPage from "./AccountingExportPage";

vi.mock("../../service/accountingExportService", () => ({
  getExportContext: vi.fn(), downloadExportPackage: vi.fn(), listExportBatches: vi.fn(), listExportTargets: vi.fn(), runExport: vi.fn(),
  downloadExportJson: vi.fn(), listExportDownloads: vi.fn(),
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
const CONTEXT = {
  organization: "Acme Ltd", seller: "Acme India Pvt Ltd", destination: "File download", date_format: "DD-MM-YYYY",
  data_as_of: "2026-12-14T10:00:00+00:00", default_seller_id: 1,
  sellers: [{ id: 1, entity_code: "MAIN", legal_name: "Acme India Pvt Ltd", country_code: "IN", is_default: true },
            { id: 2, entity_code: "UK", legal_name: "Acme UK Ltd", country_code: "GB", is_default: false }],
};
const pickPeriod = () => {
  fireEvent.change(screen.getByLabelText("From"), { target: { value: "01/11/2026" } });
  fireEvent.change(screen.getByLabelText("To"), { target: { value: "30/11/2026" } });
};
const loaded = () => screen.findByText("No downloads yet");

describe("AccountingExportPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    svc.listExportTargets.mockResolvedValue(TARGETS);
    svc.getExportContext.mockResolvedValue(CONTEXT);
    svc.listExportDownloads.mockResolvedValue({ items: [] });
    svc.listExportBatches.mockResolvedValue({ items: [] });
    globalThis.URL.createObjectURL = vi.fn(() => "blob:x");
    globalThis.URL.revokeObjectURL = vi.fn();
  });

  it("ZoikoSuite runs show counts and reconciliation; downloads are a separate table", async () => {
    svc.listExportBatches.mockResolvedValue({ items: [{ id: 1, period_start: "2026-11-01", period_end: "2026-11-30", target: "zoikosuite", records_sent: 12, records_failed: 0, reconciled: true, status: "completed" }] });
    render(<AccountingExportPage />);
    expect(await screen.findByText("12")).toBeInTheDocument();
    expect(screen.queryByText("Matched")).not.toBeInTheDocument();      // never inferred from the old boolean
    expect(screen.getByText("Not verified")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "ZoikoSuite" })).toBeInTheDocument();
    expect(screen.getByText("01/11/2026 to 30/11/2026")).toBeInTheDocument();     // organization date style
    expect(screen.getByRole("table", { name: "ZoikoSuite runs" })).toBeInTheDocument();
  });

  it("the ZoikoSuite run columns (Sent, Failed, Delivery, Reconciliation) are not in the downloads table", async () => {
    svc.listExportDownloads.mockResolvedValue({ items: [{ id: 5, downloaded_at: "2026-12-20T09:30:00+00:00", downloaded_by: "Asha Rao", format: "CSV + JSON package", file: "exp2-abc.zip", seller_entity_id: 1, period_start: "2026-11-01", period_end: "2026-11-30" }] });
    render(<AccountingExportPage />);
    const table = await screen.findByRole("table", { name: "Downloads" });
    ["Downloaded by", "Format", "File"].forEach((h) => expect(within(table).getByText(h)).toBeInTheDocument());
    ["Sent", "Failed", "Delivery", "Reconciliation"].forEach((h) => expect(within(table).queryByText(h)).toBeNull());
    expect(within(table).getByText("Asha Rao")).toBeInTheDocument();
    expect(within(table).getByText("exp2-abc.zip")).toBeInTheDocument();
    expect(within(table).getByText("Acme India Pvt Ltd (IN)")).toBeInTheDocument();
    expect(screen.queryByRole("table", { name: "ZoikoSuite runs" })).toBeNull();   // no runs: no run table
  });

  it("shows the seller once, in the form, and no environment to a company (357)", async () => {
    render(<AccountingExportPage />);
    await loaded();
    const ctx = screen.getByLabelText("Export context");
    expect(within(ctx).getByText("File download")).toBeInTheDocument();
    expect(within(ctx).queryByText(/Acme India/)).toBeNull();
    expect(screen.queryByText("Environment")).toBeNull();
    expect(screen.queryByText("Not recorded")).toBeNull();
  });

  it("Zoiko staff still see the environment, which only they are sent", async () => {
    svc.getExportContext.mockResolvedValue({ ...CONTEXT, environment: "Production" });
    render(<AccountingExportPage />);
    await loaded();
    expect(within(screen.getByLabelText("Export context")).getByText("Production")).toBeInTheDocument();
  });

  it("a quick period fills both dates; until then the button says why it is off", async () => {
    render(<AccountingExportPage />);
    await loaded();
    const button = screen.getByRole("button", { name: /download csv \+ json package/i });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription(/period|date/i);
    fireEvent.click(screen.getByRole("button", { name: "Last month" }));
    expect(screen.getByLabelText("From")).not.toHaveValue("");
    expect(screen.getByLabelText("To")).not.toHaveValue("");
    expect(button).toBeEnabled();
  });

  it("the Seller dropdown lists the organization's seller entities, primary first selected, and exports for the chosen one", async () => {
    svc.downloadExportPackage.mockResolvedValue({ data: new Blob(["zip"], { type: "application/zip" }) });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<AccountingExportPage />);
    await loaded();
    const select = screen.getByLabelText("Seller");
    await waitFor(() => expect(select).toHaveValue("1"));
    expect(screen.getByRole("option", { name: /Acme UK Ltd \(GB\)/ })).toBeInTheDocument();
    fireEvent.change(select, { target: { value: "2" } });
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /download csv \+ json package/i }));
    await waitFor(() => expect(svc.downloadExportPackage).toHaveBeenCalledWith({ period_start: "2026-11-01", period_end: "2026-11-30", seller_entity_id: 2 }));
    click.mockRestore();
  });

  it("dates are typed and shown in the organization's style (dd/mm/yyyy for India, mm/dd/yyyy for the US)", async () => {
    render(<AccountingExportPage />);
    await loaded();
    expect(screen.getByLabelText("From")).toHaveAttribute("placeholder", "dd/mm/yyyy");
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "31/02/2026" } });
    expect(screen.getByText("Use dd/mm/yyyy.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /download csv \+ json package/i })).toBeDisabled();
    pickPeriod();
    expect(screen.getByRole("button", { name: /download csv \+ json package/i })).toBeEnabled();
  });

  it("US organizations see mm/dd/yyyy", async () => {
    svc.getExportContext.mockResolvedValue({ ...CONTEXT, date_format: "MM-DD-YYYY" });
    render(<AccountingExportPage />);
    await loaded();
    await waitFor(() => expect(screen.getByLabelText("From")).toHaveAttribute("placeholder", "mm/dd/yyyy"));
    fireEvent.change(screen.getByLabelText("From"), { target: { value: "11/30/2026" } });
    fireEvent.change(screen.getByLabelText("To"), { target: { value: "12/31/2026" } });
    expect(screen.getByRole("button", { name: /download csv \+ json package/i })).toBeEnabled();
  });

  it("the package is the primary button and the old JSON file sits under Legacy format with a note", async () => {
    render(<AccountingExportPage />);
    await loaded();
    const legacy = screen.getByTestId("legacy-format");
    expect(within(legacy).getByText("Legacy format")).toBeInTheDocument();
    expect(within(legacy).getByText(/The older single JSON file/)).toBeInTheDocument();
    expect(within(legacy).getByRole("button", { name: /download json file \(legacy\)/i })).toBeInTheDocument();
    expect(within(legacy).queryByRole("button", { name: /csv \+ json package/i })).toBeNull();
  });

  it("downloads the legacy JSON file for a period, audit-logged server side, and runs no push export", async () => {
    svc.downloadExportJson.mockResolvedValue({ batch: "export-abc", record_count: 3, nothing_to_export: false, records: [{}, {}, {}] });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<AccountingExportPage />);
    await loaded();
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /download json file \(legacy\)/i }));
    await waitFor(() => expect(svc.downloadExportJson).toHaveBeenCalledWith({ period_start: "2026-11-01", period_end: "2026-11-30", seller_entity_id: 1 }));
    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(svc.runExport).not.toHaveBeenCalled();
    expect(await screen.findByText(/Downloaded 3 records as a JSON file\. Downloaded . not posted to ZoikoSuite\./)).toBeInTheDocument();
    click.mockRestore();
  });

  it("a period with no records says nothing to export and saves no file", async () => {
    svc.downloadExportJson.mockResolvedValue({ batch: "export-abc", record_count: 0, nothing_to_export: true, records: [] });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<AccountingExportPage />);
    await loaded();
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /download json file \(legacy\)/i }));
    expect(await screen.findByText("Nothing to export for this period")).toBeInTheDocument();
    expect(click).not.toHaveBeenCalled();
    click.mockRestore();
  });

  it("Send to ZoikoSuite and Check connection are disabled, with the tooltip, until ZoikoSuite is connected", async () => {
    render(<AccountingExportPage />);
    await loaded();
    expect(screen.getByText(/Not connected . Connection unavailable/)).toBeInTheDocument();
    for (const name of ["Send to ZoikoSuite", "Check connection"]) {
      const b = screen.getByRole("button", { name });
      expect(b).toBeDisabled();
      expect(b).toHaveAttribute("title", "Available once ZoikoSuite is connected");
    }
    pickPeriod();
    expect(screen.getByRole("button", { name: "Send to ZoikoSuite" })).toBeDisabled();
    expect(svc.runExport).not.toHaveBeenCalled();
  });

  it("with only plain codes from an older server, ZoikoSuite is treated as not connected (fail closed)", async () => {
    svc.listExportTargets.mockResolvedValue({ items: ["file_json", "zoikosuite"] });
    render(<AccountingExportPage />);
    await loaded();
    expect(screen.getByRole("button", { name: "Send to ZoikoSuite" })).toBeDisabled();
  });

  it("sends to a connected ZoikoSuite then reloads, and shows nothing-to-export for an empty period", async () => {
    svc.listExportTargets.mockResolvedValue({ connection: { state: "CONNECTED" }, items: ["file_json", "zoikosuite"], targets: [
      { code: "file_json", label: "JSON file download", available: true },
      { code: "zoikosuite", label: "ZoikoSuite", available: true },
    ] });
    svc.runExport.mockResolvedValueOnce({}).mockResolvedValueOnce({ nothing_to_export: true });
    render(<AccountingExportPage />);
    await loaded();
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: "Send to ZoikoSuite" }));
    await waitFor(() => expect(svc.runExport).toHaveBeenCalledWith({ target: "zoikosuite", period_start: "2026-11-01", period_end: "2026-11-30" }));
    expect(await screen.findByText(/Export finished/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Send to ZoikoSuite" }));
    expect(await screen.findByText("Nothing to export for this period")).toBeInTheDocument();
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
    svc.downloadExportPackage.mockResolvedValue({ data: new Blob(["zip"], { type: "application/zip" }) });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    render(<AccountingExportPage />);
    await loaded();
    pickPeriod();
    fireEvent.click(screen.getByRole("button", { name: /download csv \+ json package/i }));
    await waitFor(() => expect(svc.downloadExportPackage).toHaveBeenCalled());
    expect(await screen.findByText(/not posted to ZoikoSuite/)).toBeInTheDocument();
    expect(click).toHaveBeenCalled();
    click.mockRestore();
  });
});
