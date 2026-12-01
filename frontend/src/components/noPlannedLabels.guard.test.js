import { describe, it, expect } from "vitest";

// Regression guard. The "Planned — not applied yet" label was removed in
// bfe235e (badge component deleted) and was reintroduced by 856444a / 379054a.
// No settings page may show an unfinished-setting badge, and the badge
// component and its `planned` prop must not exist in the shipped source.

const sources = import.meta.glob("/src/**/*.{js,jsx}", { query: "?raw", import: "default", eager: true });
const shipped = Object.entries(sources).filter(([path]) => !/\.test\.(js|jsx)$/.test(path) && !path.includes("/test/"));

const offenders = (pattern) => shipped.filter(([, text]) => pattern.test(text)).map(([path]) => path);

describe("no unfinished-setting labels in the shipped source", () => {
  it("scans the real source tree", () => {
    expect(shipped.length).toBeGreaterThan(200);
  });

  it("never renders the 'Planned — not applied yet' label", () => {
    expect(offenders(/Planned\s+[—-]\s+not applied yet/i)).toEqual([]);
  });

  it("has no badge component and no `planned` prop on settings fields or toggles", () => {
    expect(offenders(/PlannedTag/)).toEqual([]);
    expect(offenders(/<(Field|Toggle|SettingsField)\b[^>]*\splanned(\s|=|\/|>)/)).toEqual([]);
    expect(offenders(/function (Field|Toggle|SettingsField)\([^)]*\bplanned\b/)).toEqual([]);
  });

  it("has no equivalent placeholder badges on settings pages", () => {
    // Scoped to the settings pages (other modules have their own, unrelated copy).
    const settingsPages = shipped.filter(([path]) => /\/settings\.jsx$/.test(path) || /\/tax-pricing\.jsx$/.test(path));
    expect(settingsPages.length).toBeGreaterThan(5);
    const bad = settingsPages.filter(([, text]) => /Coming soon|Not implemented yet|Not yet implemented/i.test(text)).map(([path]) => path);
    expect(bad).toEqual([]);
  });

  it("has no Coming soon tag, and no unimplemented options in the super-admin evaluation pages", () => {
    expect(offenders(/comingSoon|Coming soon/)).toEqual([]);
    const evaluation = shipped.filter(([path]) => /\/(Plane1BillingPage|EvaluationProgramsPage)\.jsx$/.test(path));
    expect(evaluation.length).toBe(2);
    const bad = evaluation.filter(([, text]) => /not yet implemented|not automated yet|not implemented yet/i.test(text)).map(([path]) => path);
    expect(bad).toEqual([]);
  });
});
