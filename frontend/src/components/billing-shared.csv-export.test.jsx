import { describe, expect, it, vi } from "vitest";
import { buildDashboardCsv, exportDashboardToCsv } from "./billing-shared";
import { TAX_RATE_EXPORT_COLUMNS } from "../modules/billing/tax/tax-helpers";

// BUG-08: exporting tax rates produced one wide row with index-prefixed
// columns (1_id, 1_name, 2_id ...) because Array.map passed each row's index
// as flatten()'s prefix. Every array export through this helper was affected.

const rates = [
  { id: 1, organization_id: 9, name: "GST 18%", code: "GST18", rate: "18.000000", tax_type: "gst", is_active: true,
    is_compound: false, is_recoverable: true, is_default: true, priority: 0, jurisdiction: "India",
    country_code: "IN", currency_code: "INR", applies_to: "both", effective_from: "2026-01-01", effective_to: null,
    created_at: "2026-01-02T10:11:12Z", tax_type_label: null },
  { id: 2, organization_id: 9, name: 'NYC "Sales", combined', code: "NYC", rate: "8.875000", tax_type: "sales_tax",
    is_active: false, is_compound: true, is_recoverable: false, is_default: false, priority: 2, jurisdiction: "New York",
    country_code: "US", currency_code: "USD", applies_to: "sales", effective_from: "2026-03-01", effective_to: "2026-12-31",
    created_at: "2026-03-01T00:00:00Z", tax_type_label: "Sales Tax" },
  { id: 3, organization_id: 9, name: "VAT", code: "VAT20", rate: "20", tax_type: "vat", is_active: true,
    effective_from: "2026-02-01" },
];

const lines = (csv) => csv.split("\r\n");

describe("buildDashboardCsv", () => {
  it("writes one header row and one row per record, never index-prefixed", () => {
    const csv = buildDashboardCsv(rates);
    const rows = lines(csv);
    expect(rows).toHaveLength(4);
    expect(csv).not.toMatch(/"\d+_id"/);
    const header = rows[0].split(",").map((h) => h.replace(/"/g, ""));
    expect(header.slice(0, 4)).toEqual(["id", "organization_id", "name", "code"]);
    expect(header.filter((h) => h === "id")).toHaveLength(1);
    expect(rows[2].startsWith('"2","9","NYC ""Sales"", combined","NYC"')).toBe(true);
  });

  it("still flattens nested objects per row and keeps arrays in one cell", () => {
    const csv = buildDashboardCsv([
      { id: 1, address: { city: "Pune", geo: { lat: 1 } }, tags: ["a", "b"] },
      { id: 2, address: { city: "Leeds" } },
    ]);
    const rows = lines(csv);
    expect(rows[0]).toBe('"id","address_city","address_geo_lat","tags"');
    expect(rows[1]).toBe('"1","Pune","1","[""a"",""b""]"');
    expect(rows[2]).toBe('"2","Leeds","",""');
  });

  it("accepts a single object (dashboard summary payloads)", () => {
    expect(lines(buildDashboardCsv({ total: 5, stats: { open: 2 } }))).toEqual(['"total","stats_open"', '"5","2"']);
  });

  it("uses explicit columns with labels and value formatters", () => {
    const rows = lines(buildDashboardCsv(rates, TAX_RATE_EXPORT_COLUMNS));
    expect(rows).toHaveLength(4);
    expect(rows[0]).toBe(
      '"ID","Name","Code","Rate (%)","Tax Type","Tax Type Label","Jurisdiction","Country","Currency","Applies To",'
      + '"Compound","Recoverable","Default","Priority","Status","Effective From","Effective To","Created","Updated"'
    );
    expect(rows[1]).toBe('"1","GST 18%","GST18","18.00","gst","","India","IN","INR","both","No","Yes","Yes","0","Active","2026-01-01","","2026-01-02",""');
    expect(rows[2]).toBe('"2","NYC ""Sales"", combined","NYC","8.875","sales_tax","Sales Tax","New York","US","USD","sales","Yes","No","No","2","Inactive","2026-03-01","2026-12-31","2026-03-01",""');
    expect(rows[3].startsWith('"3","VAT","VAT20","20.00","vat"')).toBe(true);
  });
});

describe("exportDashboardToCsv", () => {
  it("downloads a BOM-prefixed CSV built from the rows", async () => {
    const created = [];
    const origCreate = URL.createObjectURL;
    const origRevoke = URL.revokeObjectURL;
    URL.createObjectURL = (blob) => { created.push(blob); return "blob:test"; };
    URL.revokeObjectURL = () => {};
    let downloadName = null;
    const clickSpy = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () { downloadName = this.download; });
    try {
      exportDashboardToCsv(rates, "tax-rates-2026-12-15", TAX_RATE_EXPORT_COLUMNS);
      expect(downloadName).toBe("tax-rates-2026-12-15.csv");
      const text = await new Promise((resolve) => {
        const reader = new FileReader();
        reader.onload = () => resolve(new TextDecoder("utf-8", { ignoreBOM: true }).decode(reader.result));
        reader.readAsArrayBuffer(created[0]);
      });
      expect(text.charCodeAt(0)).toBe(0xfeff);
      expect(text.slice(1)).toBe(buildDashboardCsv(rates, TAX_RATE_EXPORT_COLUMNS));
    } finally {
      clickSpy.mockRestore();
      URL.createObjectURL = origCreate;
      URL.revokeObjectURL = origRevoke;
    }
  });
});
