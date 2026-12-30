import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, fireEvent, cleanup, waitFor } from "@testing-library/react";

// BUG-43: going Preview -> Back -> Upload -> forward again, then Import, ended
// with "Import session has expired or is invalid".

const api = vi.hoisted(() => ({ importPreview: vi.fn(), importConfirm: vi.fn(), downloadTemplate: vi.fn() }));
vi.mock("../../service/billingService", () => ({ customerApi: api, productApi: api, taxApi: api }));

import CustomerImportWizard from "./customers/customer-import-wizard";
import ProductImportWizard from "./products/import-wizard";
import TaxRateImportWizard from "./tax/tax-rate-import-wizard";

const row = (i, status = "valid") => ({ row_index: i, status, raw_data: { name: `N${i}` }, mapped_data: { name: `N${i}` }, errors: [], warnings: [], matched_existing_id: status === "duplicate" ? 9 : null });
const preview = (id, rows = [row(2), row(3)]) => ({
  session_id: id, total: rows.length, valid: rows.filter((r) => r.status === "valid").length,
  duplicate: rows.filter((r) => r.status === "duplicate").length, invalid: 0, warning: 0, rows, summary_stats: {},
});
const batch = (over) => ({ imported: 2, skipped: 0, failed: 0, warnings: 0, total_rows: 2, next_offset: null, is_complete: true, ...over });
const expired = () => Object.assign(new Error("Import session has expired or is invalid. Please re-upload your file and preview again."), { status: 410 });

beforeEach(() => { api.importPreview.mockReset(); api.importConfirm.mockReset(); });
afterEach(() => cleanup());

const button = (name) => screen.getByRole("button", { name });
const enabled = async (name) => { await waitFor(() => expect(button(name)).toBeEnabled()); return button(name); };

async function toPreview(Wizard) {
  const { container } = render(<Wizard onClose={() => {}} onImported={() => {}} />);
  fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(["a,b"], "f.csv", { type: "text/csv" })] } });
  fireEvent.click(await enabled("Next"));
  fireEvent.click(await enabled("Validate & Preview"));
  await enabled(/^Import 2/);
}

describe.each([["customer", CustomerImportWizard], ["product", ProductImportWizard], ["tax rate", TaxRateImportWizard]])("BUG-43 %s import", (_, Wizard) => {
  it("imports after going back through the steps", async () => {
    let n = 0;
    api.importPreview.mockImplementation(async () => preview(`s${++n}`));
    api.importConfirm.mockResolvedValue(batch());
    await toPreview(Wizard);
    fireEvent.click(button("Back"));
    fireEvent.click(await enabled("Back"));
    fireEvent.click(await enabled("Next"));
    fireEvent.click(await enabled("Validate & Preview"));
    fireEvent.click(await enabled(/^Import 2/));
    await waitFor(() => expect(api.importConfirm).toHaveBeenCalled());
    expect(api.importConfirm.mock.calls[0][0].session_id).toBe(`s${n}`);
  });

  it("previews the file again by itself when the session is gone", async () => {
    let n = 0;
    api.importPreview.mockImplementation(async () => preview(`s${++n}`));
    api.importConfirm.mockRejectedValueOnce(expired()).mockResolvedValue(batch());
    await toPreview(Wizard);
    fireEvent.click(button(/^Import 2/));
    await waitFor(() => expect(api.importConfirm).toHaveBeenCalledTimes(2));
    expect(api.importConfirm.mock.calls[1][0].session_id).toBe("s3");
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Import 2/ })).toBeNull());
    expect(screen.queryByText(/expired/)).toBeNull();
  });

  it("asks for a review when the new preview differs", async () => {
    api.importPreview.mockResolvedValue(preview("s1"));
    api.importConfirm.mockRejectedValue(expired());
    await toPreview(Wizard);
    api.importPreview.mockResolvedValue(preview("s2", [row(2), row(3, "duplicate")]));
    fireEvent.click(button(/^Import 2/));
    expect(await screen.findByText(/some results changed/)).toBeInTheDocument();
    expect(api.importConfirm).toHaveBeenCalledTimes(1);
  });

  it("never restarts an import that already processed rows", async () => {
    api.importPreview.mockResolvedValue(preview("s1"));
    api.importConfirm.mockResolvedValueOnce(batch({ imported: 1, next_offset: 1, is_complete: false })).mockRejectedValue(expired());
    await toPreview(Wizard);
    const before = api.importPreview.mock.calls.length;
    fireEvent.click(button(/^Import 2/));
    expect(await screen.findByText(/stopped after 1 of 2 rows/)).toBeInTheDocument();
    expect(api.importPreview).toHaveBeenCalledTimes(before);
  });
});

describe("item 334: product import preview", () => {
  const openPreview = async (body) => {
    api.importPreview.mockResolvedValue(body);
    const { container } = render(<ProductImportWizard onClose={() => {}} onImported={() => {}} />);
    fireEvent.change(container.querySelector('input[type="file"]'), { target: { files: [new File(["a,b"], "f.csv", { type: "text/csv" })] } });
    fireEvent.click(await enabled("Next"));
    fireEvent.click(await enabled("Validate & Preview"));
  };

  it("says how prices are read, lists each refused row with its reason, and counts rows with a warning", async () => {
    const bad = { ...row(5, "invalid"), errors: ["Price must be a number", "Type is required"] };
    await openPreview({ ...preview("s1", [row(2), row(3), row(4, "warning"), bad]), warning: 1, invalid: 1, tax_inclusive: { setting: true, from_settings: 2, file_yes: 1, file_no: 0 } });
    expect(await screen.findByTestId("import-tax-inclusive")).toHaveTextContent("2 products will be imported as including tax (from your settings).1 product will be imported as including tax (from your file).");
    expect(screen.getByRole("list", { name: /Refused rows/ })).toHaveTextContent("Row 5 (N5): Price must be a number; Type is required");
    expect(button(/^Import 3/)).toBeEnabled();
  });

  it("a file where every row only has a warning can be imported", async () => {
    await openPreview({ ...preview("s1", [row(2, "warning")]), warning: 1 });
    expect(await enabled(/^Import 1/)).toBeEnabled();
  });
});
