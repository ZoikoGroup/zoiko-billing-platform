import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

// BUG-44: chart and legend went side by side by SCREEN width, in a card too
// narrow for both, so the percentages ended up outside it. jsdom has no
// layout, so this pins the classes; the geometry was checked in Chrome.
describe("BUG-44 Customer status card", () => {
  it("chooses its layout by the card's own width", () => {
    const src = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "reports.jsx"), "utf8");
    const card = src.slice(src.indexOf('<Panel title="Customer status"'), src.indexOf('<Panel title="New customers"'));
    expect(card).toContain('"@container"');
    expect(card).toContain("@md:flex-row");
    expect(card).not.toMatch(/(?:sm|lg|xl):flex-row/);
  });
});
