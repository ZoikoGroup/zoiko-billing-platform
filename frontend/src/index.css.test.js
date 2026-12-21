import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";

// UX-005: keeps sr-only table-header labels from widening the page on phones.
describe("global table cell positioning", () => {
  it("makes th and td the positioning context", () => {
    const css = readFileSync("src/index.css", "utf8");
    expect(css).toMatch(/th,\s*td\s*\{\s*position:\s*relative;\s*\}/);
  });
});
