// The seven market launch gates (handoff §13.2) and the rules the backend
// applies when a market availability version is validated
// (policy_service.MarketAvailabilityService.errors / mandatory_gates).
// Shown to the user as they edit; the backend remains the authority.

export const GATES = [
  { key: "LEGAL_AUTHORITY_AND_USAGE_RIGHTS", no: "01", label: "Legal authority and usage rights" },
  { key: "SOURCE_PROVENANCE_AND_FRESHNESS", no: "02", label: "Source provenance and freshness" },
  { key: "RESOLUTION_AND_DETERMINATION_TESTS", no: "03", label: "Resolution and determination tested" },
  { key: "GOLDEN_TESTS_SIGNED_OFF", no: "04", label: "Golden tests signed off" },
  { key: "PROVIDER_CONTRACTS_AND_RECOVERY", no: "05", label: "Provider contract, SLA, failure and recovery" },
  { key: "UI_AND_AUDIT_EVIDENCE", no: "06", label: "UI explains states; audit evidence exportable" },
  { key: "AVAILABILITY_REGISTRY_UPDATED", no: "07", label: "Availability registry updated and visible" },
];

/* The placeholder of each gate's evidence reference (28 Dec 2026, item 49), from the market's own country (item 173): a UK act
 * is no example for Australia. A country that isn't listed gets the neutral text. */
const NEUTRAL = {
  "01": "e.g. The act that sets the tax, with its revision", "02": "e.g. Every source, with revisions and capture dates",
  "03": "e.g. Regression run 14: 0 differences", "04": "e.g. The rule pack's version: all fixtures signed",
  "05": "e.g. Provider contract no. and the recovery test date", "06": "e.g. Evidence export of rule pack 3, 28 Dec 2026",
  "07": "e.g. Market availability #1",
};
const EXAMPLES = {
  GB: { "01": "e.g. GB-LEG: VATA 1994 s.2 (UK-11a)", "02": "e.g. UK-01: VAT rates (rev 6), checked 20 Dec 2026",
        "04": "e.g. GB-VAT-DOMESTIC-SERVICES v3: 11 fixtures signed", "07": "e.g. Market availability #1, GB VAT" },
  AU: { "01": "e.g. AU-10: GST Act 1999, s 9-70 (rev 12)", "02": "e.g. AU-10 (rev 12) and AU-05 (rev 14), captured 20 Dec 2026",
        "04": "e.g. AU-GST-DOMESTIC-SERVICES v3: 9 fixtures signed", "07": "e.g. Market availability #5, AU GST" },
};
export const gateExample = (gate, jurisdiction) => EXAMPLES[String(jurisdiction || "").split("-")[0].toUpperCase()]?.[gate.no] || NEUTRAL[gate.no];

export const GATE_STATUSES = ["NOT_STARTED", "PASSED", "FAILED", "NOT_APPLICABLE"];
export const MODES = ["REFERENCE_ONLY", "TENANT_CONFIG_APPROVED", "NATIVE_RULEPACK_APPROVED", "PROVIDER_APPROVED",
                      "UNSUPPORTED", "SUSPENDED"];
export const CALCULATING_MODES = ["TENANT_CONFIG_APPROVED", "NATIVE_RULEPACK_APPROVED", "PROVIDER_APPROVED"];
export const TRANSACTION_CLASSES = ["B2B_SERVICES", "B2C_SERVICES", "B2B_DIGITAL", "B2C_DIGITAL", "B2B_GOODS", "B2C_GOODS"];

/** The plain names of the tenant wizard (backend country_setup.py, TRANSACTION_CLASS_LABELS). */
export const TRANSACTION_CLASS_LABELS = {
  B2B_SERVICES: "Services to businesses",
  B2C_SERVICES: "Services to consumers",
  B2B_DIGITAL: "Digital services (such as software or SaaS) to businesses",
  B2C_DIGITAL: "Digital services (such as software or SaaS) to consumers",
  B2B_GOODS: "Goods to businesses",
  B2C_GOODS: "Goods to consumers",
};
/** "Digital services to businesses": the plain name without its example, for titles and one-line summaries. */
export const shortClassLabel = (value) => {
  const label = TRANSACTION_CLASS_LABELS[String(value || "").toUpperCase()];
  return label ? label.replace(/ \(such as [^)]*\)/, "") : String(value || "").replace(/_/g, " ").toLowerCase();
};
/** Item 196: "Digital · B2B", for lists; the full name goes on hover (the row's own page shows it in words). */
export const listClassLabel = (value) => {
  const [who, what] = String(value || "").toUpperCase().split("_");
  return { SERVICES: "Services", DIGITAL: "Digital", GOODS: "Goods" }[what] && who ? `${{ SERVICES: "Services", DIGITAL: "Digital", GOODS: "Goods" }[what]} · ${who}` : shortClassLabel(value);
};
const LIST_MODES = { NATIVE_RULEPACK_APPROVED: "Native rule pack", TENANT_CONFIG_APPROVED: "Tenant config", PROVIDER_APPROVED: "Provider", REFERENCE_ONLY: "Reference only" };
export const listModeLabel = (value) => LIST_MODES[value] || null;
/** The last part of a class is the supply type its tax codes must have. */
export const SUPPLY_LABELS = { SERVICES: "Services", DIGITAL: "Digital services", GOODS: "Goods" };

export const EVIDENCE_MIN = 6;
const wordsOf = (text) => String(text).toLowerCase().match(/[a-z0-9]+/g) || [];

/** Why this is not a reference, or null. The gate's own name, whole or in part, says nothing about where the evidence is.
 *  The backend applies the same rule when the version is validated and submitted (draft_hygiene.evidence_problem). */
export function evidenceProblem(gate, entry) {
  const ref = String(entry?.evidence_ref || "").trim();
  if (!ref) return entry?.status === "PASSED" ? "Passed needs an evidence reference." : null;
  if (ref.length < EVIDENCE_MIN) return `The evidence reference must be at least ${EVIDENCE_MIN} characters.`;
  const name = new Set([...wordsOf(gate.label), ...wordsOf(gate.key)]);
  return wordsOf(ref).every((w) => name.has(w))
    ? "This repeats the gate's name. Say where the evidence is: a source, a rule pack or a test report." : null;
}

/** Item 178: what is left of a template, such as "#<number>" or "<class>", or null. The backend refuses it when the version is
 *  validated and submitted (gate_sources.template_text); "<10%" and "<https://…>" are no templates. */
export function templateText(text) {
  return String(text || "").match(/<(?!https?:|mailto:)(?:[\p{L}_][^<>\n]{0,60}|\s*(?:\.{2,}|…)\s*)>|#\s*<[^<>\s]{0,40}>?/iu)?.[0]?.trim() || null;
}

/** Why a gate's text can't stay, while a draft is filled in: { field, text } or null. `marketId` is known once it is saved. */
export function gateTextProblem(gate, entry, marketId) {
  for (const field of ["evidence_ref", "notes"]) {
    const left = templateText(entry?.[field]);
    if (left) return { field, text: `Replace the template text ${left} with the real value.` };
  }
  const evidence = String(entry?.evidence_ref || "").trim();
  if (gate.no !== "07" || !marketId || !evidence || entry?.status === "NOT_APPLICABLE") return null;
  const named = [...evidence.matchAll(/\bmarket\s+availability\b\s*(?:version\b\s*|no\.?\s*|number\b\s*)?#?\s*(\d+)/gi)].map((m) => Number(m[1]));
  if (named.includes(Number(marketId)) || (!named.length && new RegExp(`#\\s*${Number(marketId)}(?!\\d)`).test(evidence))) return null;
  return { field: "evidence_ref", text: named.length ? `This names market availability #${named[0]}, but this market is #${marketId}.`
    : `Name this market's own number: Market availability #${marketId}.` };
}

const MANDATORY = ["LEGAL_AUTHORITY_AND_USAGE_RIGHTS", "SOURCE_PROVENANCE_AND_FRESHNESS", "GOLDEN_TESTS_SIGNED_OFF"];

/** Gates that must be PASSED for this mode (G1: gate 05 for provider markets). */
export function mandatoryGates(mode) {
  if (!CALCULATING_MODES.includes(mode)) return [];
  return mode === "PROVIDER_APPROVED" ? [...MANDATORY, "PROVIDER_CONTRACTS_AND_RECOVERY"] : MANDATORY;
}

/**
 * Item 177: "6 of 6 required · 1 not applicable". A gate marked not applicable isn't waited for, unless the mode says it must
 * be PASSED (gate 05 of a provider market): then it still counts as missing.
 */
export function gateCount(mode, gates) {
  const must = mandatoryGates(mode);
  const is = (g, status) => (gates?.[g.key]?.status || "NOT_STARTED") === status;
  const skipped = GATES.filter((g) => is(g, "NOT_APPLICABLE") && !must.includes(g.key)).length;
  const passed = GATES.filter((g) => is(g, "PASSED")).length;
  const required = GATES.length - skipped;
  return { passed, required, skipped, text: `${passed} of ${required} required${skipped ? ` · ${skipped} not applicable` : ""}` };
}

/** Item 175: another market's gates for a new one. Gate 07 names the market itself, so it always starts empty. */
export function copiedGates(gates) {
  const blank = emptyGates();
  return Object.fromEntries(GATES.map((g) => [g.key, g.no === "07" ? blank[g.key] : { ...blank[g.key], ...(gates?.[g.key] || {}) }]));
}

export function emptyGates() {
  return Object.fromEntries(GATES.map((g) => [g.key, { status: "NOT_STARTED", evidence_ref: "", notes: "" }]));
}

/**
 * Per gate, what the backend will say about it for this mode:
 * { [gateKey]: [problem, ...] }. Empty arrays mean the gate is fine.
 * `checkText: false` leaves out what a reference says: that is checked only until a version is submitted.
 */
export function gateProblems(mode, gates, { checkText = true } = {}) {
  const required = mandatoryGates(mode);
  const calculating = CALCULATING_MODES.includes(mode);
  const out = {};
  for (const g of GATES) {
    const entry = gates?.[g.key] || {};
    const problems = [];
    const status = entry.status || "NOT_STARTED";
    const evidence = evidenceProblem(g, entry);
    if (evidence && (checkText || !String(entry.evidence_ref || "").trim())) problems.push(evidence);
    if (status === "NOT_APPLICABLE" && !String(entry.notes || "").trim()) problems.push("Not applicable needs a note saying why.");
    if (required.includes(g.key) && status !== "PASSED") {
      problems.push(g.key === "PROVIDER_CONTRACTS_AND_RECOVERY"
        ? "A provider market requires this gate PASSED; it can't be marked not applicable."
        : `A ${mode} market requires this gate PASSED.`);
    } else if (calculating && !required.includes(g.key) && !["PASSED", "NOT_APPLICABLE"].includes(status)) {
      problems.push("A calculating market requires this gate PASSED or not applicable.");
    }
    out[g.key] = problems;
  }
  return out;
}
