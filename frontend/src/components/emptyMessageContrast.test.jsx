import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { EmptyState } from "./billing-shared";

/* R3-20: the real-browser axe run (frontend/e2e) measured text-slate-500 (#62748e) on the page background (#f8f7f4)
 * at 4.44 to 4.48:1, below the 4.5:1 WCAG AA minimum, on the small empty-state message used by Payout Reconciliation and
 * Accounting Export, and on the Webhook Inbox status labels and table header. They now use text-slate-600. jsdom cannot
 * measure contrast, so this pins the token so it is not lowered again. */

const sources = import.meta.glob(["./billing-ui.jsx", "./billing-shared.jsx", "../modules/super-admin/WebhookInboxPage.jsx"],
  { query: "?raw", import: "default", eager: true });

describe("small helper text keeps AA contrast on the page background", () => {
  it("EmptyState message is slate-600, not slate-500", () => {
    render(<EmptyState title="Nothing here" message="Choose a period and export it." />);
    const message = screen.getByText("Choose a period and export it.");
    expect(message.className).toMatch(/text-slate-600/);
    expect(message.className).not.toMatch(/text-slate-500/);
  });

  it("the DataTable empty message (both variants) is slate-600", () => {
    const ui = Object.values(sources).find((s) => s.includes("export function DataTable"));
    const lines = ui.split("\n").filter((l) => l.includes("{emptyMessage &&"));
    expect(lines.length).toBeGreaterThanOrEqual(2);
    for (const line of lines) {
      expect(line).toMatch(/text-slate-600/);
      expect(line).not.toMatch(/text-slate-500/);
    }
  });

  it("Webhook Inbox status labels and table header are slate-600", () => {
    const page = Object.entries(sources).find(([k]) => k.endsWith("WebhookInboxPage.jsx"))[1];
    expect(page).not.toMatch(/text-xs uppercase text-slate-500/);
    expect(page.match(/text-xs uppercase text-slate-600/g).length).toBeGreaterThanOrEqual(2);
  });
});
