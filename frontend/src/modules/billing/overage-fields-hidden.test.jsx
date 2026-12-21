import { describe, it, expect } from "vitest";
import fs from "node:fs";
import path from "node:path";

// APP-OVERAGE-RATE-DROPPED, interim (b): the Overage Rate and Included Hours inputs are hidden because the API has no
// field for them and nothing bills overage. The item payloads never carried them. Contract create and quotation create
// are also checked by rendering (*.amounts.p2.test.jsx); the invoice wizard is guarded here at the source level.
const SCREENS = ["contracts/contract-create.jsx", "quotations/quotation-create.jsx", "invoicing/create-invoice-wizard.jsx"];

describe.each(SCREENS)("%s", (file) => {
  const src = fs.readFileSync(path.resolve(__dirname, file), "utf8");
  it("has no Overage Rate or Included Hours input, state or prefill", () => {
    expect(src).not.toMatch(/Overage Rate|Included Hours|overage_rate|included_hours/);
  });
  it("still builds its item payload without those fields", () => {
    const payload = src.slice(src.indexOf("buildItemsPayload"));
    expect(payload).not.toMatch(/overage|included_hours/i);
  });
});
