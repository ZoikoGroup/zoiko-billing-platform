import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// Item 380: every box that asks for a reason offers a suggestion. This test finds the boxes in the source itself, so a new one
// without a <SmartReason> (or, for a shared dialog, without `help`) fails here until it has one or is listed below with the reason why not.

const files = (dir) => readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? files(join(dir, e.name)) : [join(dir, e.name).replace(/\\/g, "/")]));
const SOURCES = files("src").filter((f) => f.endsWith(".jsx") && !/\.test\.|\/test\//.test(f)).map((f) => [f.slice(4), readFileSync(f, "utf8").replace(/\r\n/g, "\n")]);
const REJECTION = "a rejection is the person's own words";
const PUBLIC = "a customer's own words on a public page, without a login";

/** "file: what is typed into" -> why there is no suggestion. Only these. */
const NO_SUGGESTION = {
  "modules/approvals/DecisionDialog.jsx: override": "a documented justification for closing over differences: the approver's own judgement, with MFA",
  "modules/billing/payments/refund-detail.jsx: rejectReason": REJECTION,
  "modules/billing/quotations/quotation-detail.jsx: rejectReason": REJECTION,
  "modules/super-admin/Plane1BillingPage.jsx: rejectQuoteReason": REJECTION,
  "modules/super-admin/RoleChangeReviewDialog.jsx: reason": REJECTION,
  "modules/tax-control-center/CertificationScreen.jsx: rationale": "a release signatory's own statement why a gate does not apply",
  "modules/tax-control-center/CertificationScreen.jsx: notes": "a gate that failed or is blocked: the signatory's own words, as a rejection",
  "modules/tax-control-center/shared.jsx: value": "OptionalReasonInput itself: each screen that uses it adds the suggestion, and is checked here",
  "pages/PublicEstimatePage.jsx: reason": PUBLIC,
  "pages/PublicPlatformQuotePage.jsx: rejectReason": PUBLIC,
};
/** Uses of the shared dialogs that only reject. Every other use has `help`. */
const REJECTS_ONLY = /title=(?:"|\{`|\{[^}]*\? `)(?:Reject|Decline)|submitLabel="(?:Reject|Decline)|REJECT_START|confirmLabel="Reject|confirmLabel="Withdraw invitation/;
const DIALOGS = ["ReasonModal", "DecisionReasonDialog", "StaffReasonDialog"];

/** The whole element that starts at `at`, also when it has braces and arrows in it. */
function element(text, at) {
  let depth = 0;
  for (let i = at; i < text.length; i += 1) {
    if (text[i] === "{") depth += 1;
    else if (text[i] === "}") depth -= 1;
    else if (text[i] === ">" && depth === 0) return text.slice(at, i + 1);
  }
  return text.slice(at);
}
const labelBefore = (text, at) => {
  const before = text.slice(Math.max(0, at - 320), at);
  const from = Math.max(before.lastIndexOf("<label"), before.lastIndexOf("<Field"), before.lastIndexOf("<GuidedField"));
  return from < 0 ? "" : before.slice(from);
};

export function reasonBoxes(text) {
  return [...text.matchAll(/<(?:textarea|input|Textarea|TextArea|Input|TextField|OptionalReasonInput)\b/g)].flatMap((m) => {
    const el = element(text, m.index);
    if (/type="(?:radio|checkbox|date|file|number|hidden|search)"/.test(el)) return [];
    if (!/reason|justif|rationale|\bwhy\b/i.test(el + labelBefore(text, m.index))) return [];
    return [(/value=\{([^}]*)\}/.exec(el)?.[1] || "?").replace(/ \|\| ""| \?\? ""/, "").trim()];
  });
}

describe("every reason box offers a suggestion", () => {
  const boxes = SOURCES.flatMap(([file, text]) => reasonBoxes(text).map((value) => ({ file, value, text, key: `${file}: ${value}` })));

  it("finds the boxes, and each has a suggestion or a listed reason why not", () => {
    expect(boxes.length).toBeGreaterThan(80);
    const missing = boxes.filter((b) => !NO_SUGGESTION[b.key] && ![...b.text.matchAll(/<SmartReason\b/g)]
      .some((m) => element(b.text, m.index).replace(/\s+/g, " ").includes(`value={${b.value}`)));
    expect(missing.map((b) => b.key)).toEqual([]);
  });

  it("lists no exception that is gone", () => {
    const now = new Set(boxes.map((b) => b.key));
    expect(Object.keys(NO_SUGGESTION).filter((k) => !now.has(k))).toEqual([]);
  });

  it("gives every shared reason dialog a suggestion, except where it only rejects", () => {
    const uses = SOURCES.flatMap(([file, text]) => DIALOGS.flatMap((d) => [...text.matchAll(new RegExp(`<${d}\\b`, "g"))].map((m) => [file, element(text, m.index)])));
    expect(uses.length).toBeGreaterThan(35);
    expect(uses.filter(([, el]) => !/\bhelp=\{/.test(el) && !REJECTS_ONLY.test(el)).map(([file, el]) => `${file}: ${el.slice(0, 160)}`)).toEqual([]);
  });

  it("asks only for suggestions the server knows, and uses every one it has", () => {
    const server = readFileSync("../backend/app/modules/tax/reason_help_rest.py", "utf8");
    const known = [...server.matchAll(/@_add\((TENANT|STAFF), "([a-z_]+):([a-z_]+)"/g)].map(([, table, action, type]) => ({ staff: table === "STAFF", action, type }));
    expect(known.length).toBeGreaterThan(50);
    const all = SOURCES.map(([, text]) => text).join("\n");
    const asked = (k) => new RegExp(`\\{ ${k.staff ? "staff: true, " : ""}action: "${k.action}", type: "${k.type}"`).test(all);
    expect(known.filter((k) => !asked(k)).map((k) => `${k.action}:${k.type}`)).toEqual([]);
    const other = ["reason_help.py", "reason_help_more.py", "reason_help_rest.py"].map((f) => readFileSync(`../backend/app/modules/tax/${f}`, "utf8")).join("\n");
    const used = [...all.matchAll(/action: "([a-z_]+)", type: "([a-z_]+)"/g)].map(([, a, t]) => `${a}:${t}`);
    expect([...new Set(used)].filter((k) => !other.includes(`"${k}"`) && !k.startsWith("approve:") && !k.endsWith(":rollout"))).toEqual([]);
  });

  it("would catch a new box without one", () => {
    expect(reasonBoxes('<label>Why</label><textarea value={text} onChange={(e) => setText(e.target.value)} />')).toEqual(["text"]);
  });
});
