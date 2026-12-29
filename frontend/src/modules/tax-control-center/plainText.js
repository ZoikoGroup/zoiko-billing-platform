import { formatRate } from "../../utils/rateFormat";
import { GATES } from "./gates";

/* Item 146 (29 Dec 2026): check results in plain words. The backend's sentences carry its own field names, gate names and
 * paragraph marks; here they are turned into the words on the screen, with where to fix the problem. The sentences
 * themselves, and what they check, are not changed. */

const FIELDS = [
  ["rate_percent", "Rate %"], ["tax_code", "Tax code"], ["valid_from", "Valid from"], ["valid_to", "Valid to"], ["component_id", "Component"],
  ["product_scope", "Product scope"], ["rate_kind", "Rate kind"], ["source_revision_id", "Legal source"], ["supersedes_rate_version_id", "Supersedes version"],
  ["reviewer_notes", "Reviewer notes"], ["tenant_config_permitted", "\"Tenants may configure their own approved rate\""], ["owner is", "Owner is"],
];
const WORDS = [
  ["NOT_APPLICABLE", "not applicable"], ["NATIVE_RULEPACK_APPROVED", "\"Native rule pack approved\""], ["TENANT_CONFIG_APPROVED", "\"Tenant config approved\""],
  ["PROVIDER_APPROVED", "\"Provider approved\""], ["REFERENCE_ONLY", "\"Reference only\""], ["UNSUPPORTED", "\"Unsupported\""], ["SUSPENDED", "\"Suspended\""],
  ["PASSED", "passed"], ["UNKNOWN", "not recorded yet"], ["DENIED", "Denied"], ["ACTIVE", "live"],
];
/** What the check needs → where to do it. The first pattern that fits is used. */
const FIXES = [
  [/still contains template text/i, "Fix it with Amend, under Launch gates: replace that text with the real value."],
  [/names market availability #|must name this market's own number/i, "Fix it with Amend: in gate 07, Insert reference offers this draft's own number."],
  [/^Gate .* cites /i, "Fix it with Amend, under Launch gates: use Insert reference to choose a captured, current source."],
  [/evidence (is )?not captured|redistribution permission|usage rights revoked/i, "Fix it in Source register: open the source and capture its evidence."],
  [/^Source \S+ is not approved: not in the source register/i, "Fix it in Source register: register the source, then capture its evidence."],
  [/licen[cs]e/i, "Fix it in Source licences."],
  [/^Source \S+ is not approved/i, "Fix it in Source register."],
  [/https:\/\/ URL and a citation/i, "Register the source again in Source register with its address and citation, then choose it with Amend."],
  [/secondary commentary|official guidance/i, "If the law itself is registered, choose it as the legal source with Amend."],
  [/overlaps active version .*different rate/i, "Fix it with Amend: choose the live rate under Supersedes version, or change the dates."],
  [/overlaps active version|duplicates staged/i, "The same rate already exists: withdraw this one."],
  [/conflicts with staged/i, "Decide which of the two is right with the tax lead, and withdraw the other."],
  [/golden-test report/i, "Fix it with \"Attach golden-test report\"."],
  [/code hash|pack's code|register a new version|recorded .* no longer matches/i, "Register the pack again under Rule packs, Available in code."],
  [/gate |calculating mode|tenants may configure/i, "Fix it with Amend, under Launch gates."],
  [/is required|must be|allows at most|not a decimal|superseded|rate key/i, "Fix it with Amend."],
];

/** "Gate SOURCE_PROVENANCE… is PASSED without…" → "Gate 02 (Source provenance and freshness) is passed without… Fix it with Amend…" */
export function plainProblem(text) {
  let out = String(text ?? "").replace(/\s*\(?§[\d.]+\)?/g, "").replace(/\s+\./g, ".");
  for (const g of GATES) out = out.replaceAll(`gate ${g.key}`, `gate ${g.no} (${g.label})`).replaceAll(`Gate ${g.key}`, `Gate ${g.no} (${g.label})`).replaceAll(g.key, `${g.no} (${g.label})`);
  for (const [code, words] of FIELDS) out = out.replaceAll(new RegExp(`\\b${code}\\b`, "g"), words);
  for (const [code, words] of WORDS) out = out.replaceAll(new RegExp(`\\b${code}\\b`, "g"), words);
  const fix = FIXES.find(([pattern]) => pattern.test(out))?.[1];
  if (!fix) return out;
  return `${/[.!?]$/.test(out) ? out : `${out}.`} ${fix}`;
}
export const plainProblems = (items) => (items || []).map(plainProblem);

const count = (n, one, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;
const rateOf = (side) => side?.lines?.find((l) => l.rate != null)?.rate ?? null;
const same = (a, b) => a != null && b != null && Number(a) === Number(b);

/**
 * One line above the case list: { text, unexpected }. `rate` is the rate being proposed and `tax` its name ("GST"); a case
 * is expected when it moves from no tax to a rate (that is the proposed one, when we know it), or to the proposed rate.
 */
export function regressionSummary(report, { rate = null, tax = "" } = {}) {
  if (!report) return null;
  const changed = report.changed || [];
  const fresh = report.new_cases?.length || 0;
  const name = tax ? ` ${tax}` : "";
  const groups = new Map();
  let odd = 0;
  let first = changed.length > 0;
  for (const c of changed) {
    const was = c.before?.tax == null ? null : rateOf(c.before);
    const now = c.after?.tax == null ? null : rateOf(c.after);
    if (c.before?.tax != null) first = false;
    const words = (side, r) => (side?.tax == null ? "'no tax worked out'" : r == null ? `tax of ${side.tax}` : `${formatRate(r)}${name}`);
    const from = words(c.before, was), to = words(c.after, now);
    const key = from === to ? `will change their tax amount (still ${to})` : `will change from ${from} to ${to}`;
    groups.set(key, (groups.get(key) || 0) + 1);
    const good = c.after?.tax != null && from !== to && (rate != null ? same(now, rate) : c.before?.tax == null);
    if (!good) odd += 1;
  }
  const parts = [...groups].map(([what, n]) => `${count(n, "test case")} ${n === 1 ? what.replace("change their", "change its") : what}`);
  if (fresh) parts.push(`${count(fresh, "test case")} ${fresh === 1 ? "has" : "have"} nothing earlier to compare with`);
  parts.push(changed.length || fresh ? `${report.unchanged} unchanged` : `None of the ${count(report.cases, "test case")} changes`);
  const why = odd ? `${odd === changed.length ? "Check this" : `Check ${odd} of them`} before you go on: ${rate != null ? `the result is not the proposed ${formatRate(rate)}${name}` : "an existing result changes"}.`
    : first ? "This is expected for a first rate." : changed.length ? "This is what this change is meant to do." : "";
  return { text: `${parts.join(", ")}. ${why}`.trim(), unexpected: odd > 0 };
}

/** "2 past test cases change from no tax to 10%.": the regression's own finding, for the preview's line (item 160). */
export function pastCasesText(report) {
  if (!report) return "";
  const changed = report.changed || [];
  if (!changed.length) return "No past test case changes.";
  const words = (side) => (side?.tax == null ? "no tax" : rateOf(side) == null ? "another tax" : formatRate(rateOf(side)));
  const groups = new Map();
  for (const c of changed) {
    const from = words(c.before), to = words(c.after);
    const key = from === to ? `a different amount at ${to}` : `from ${from} to ${to}`;
    groups.set(key, (groups.get(key) || 0) + 1);
  }
  return `${[...groups].map(([what, n], i) => `${count(n, `${i ? "" : "past test "}case`)} ${n === 1 ? "changes" : "change"} ${what.startsWith("a ") ? `to ${what}` : what}`).join(", ")}.`;
}

/** The retroactive preview in one line. Any affected invoice is worth a look, so only zero is neutral. */
export function retroSummary(aggregates) {
  if (!aggregates) return null;
  const { documents = 0, organizations_affected: orgs = 0 } = aggregates;
  return documents === 0
    ? { text: "No real invoices affected.", unexpected: false }
    : { text: `${count(documents, "real invoice")} of ${count(orgs, "company", "companies")} would have had a different tax. Issued invoices are not changed: each company sees its own report and decides.`, unexpected: true };
}

/** The golden-test report in one line. */
export function goldenSummary(report) {
  if (!report) return null;
  const passed = Number(report.passed) || 0, failed = Number(report.failed) || 0;
  if (failed) return { text: `${failed} of ${passed + failed} worked examples give a different answer than the law requires. Correct the pack's code, run the tests again and attach the new report.`, unexpected: true };
  return passed ? { text: `All ${count(passed, "worked example")} give the tax the law requires.`, unexpected: false }
    : { text: "The report shows no worked examples. Attach a report of a finished test run.", unexpected: true };
}
