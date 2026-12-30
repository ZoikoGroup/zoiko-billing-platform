import SmartReason from "../../components/SmartReason";
import FullLabelSelect from "../../components/FullLabelSelect";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertCircle, AlertTriangle, Archive, BadgeCheck, CheckCircle2, Circle, Clock, FileEdit, HelpCircle, Info, KeyRound, Lock, MinusCircle, ShieldCheck, X, XCircle,
} from "lucide-react";

import RoleAccessNotice from "../../components/RoleAccessNotice";
import { TAX_REGISTRY_READERS } from "./access";
import { Button, Field, FORM_CONTROL_CLASS, FormModal, Modal } from "../../components/billing-ui";
import { errorReferenceFor, formatReference } from "../../service/errorReference";
import { fetchAllPages, listApprovalsInbox, listTaxPeople } from "./taxRegistryService";
import { parseInstant } from "../../utils/billing-helpers";
import useMediaQuery from "../../hooks/useMediaQuery";
import { flagUrl } from "./flags";
import { useColumnSort } from "./sorting";

/* Shared foundations of the Tax Control Center (Phase 5a): cursor lists,
 * status badges (icon + text, never colour alone), the MFA step-up prompt
 * with one retry, the maker-checker action bar, the version timeline, and
 * the no-access page. */

export const PANEL = "rounded-2xl border border-slate-200 bg-white p-4 sm:p-5 dark:border-slate-700 dark:bg-slate-900";
export const MUTED = "text-slate-600 dark:text-slate-400";
export const STRONG = "text-slate-900 dark:text-slate-100";

// ── Status badges ────────────────────────────────────────────────────────

const STATUS_STYLES = {
  ACTIVE: { icon: CheckCircle2, label: "Active", tone: "green" },
  PUBLISHED: { icon: CheckCircle2, label: "Published", tone: "green" },
  PASSED: { icon: CheckCircle2, label: "Passed", tone: "green" },
  SIGNED: { icon: CheckCircle2, label: "Signed", tone: "green" },
  CAPTURED: { icon: CheckCircle2, label: "Evidence captured", tone: "green" },
  APPROVED: { icon: BadgeCheck, label: "Approved", tone: "blue" },
  SCHEDULED: { icon: Clock, label: "Scheduled", tone: "blue" },
  REFERENCE_ONLY: { icon: Info, label: "Reference only", tone: "slate" },
  ROLLED_BACK: { icon: XCircle, label: "Rolled back", tone: "red" },
  VALIDATED: { icon: ShieldCheck, label: "Validated", tone: "blue" },
  IN_APPROVAL: { icon: Clock, label: "In approval", tone: "amber" },
  PENDING_REVIEW: { icon: FileEdit, label: "Draft", tone: "slate" },
  NOT_STARTED: { icon: Circle, label: "Not started", tone: "slate" },
  NOT_CAPTURED: { icon: Circle, label: "Evidence not captured", tone: "amber" },
  NOT_APPLICABLE: { icon: MinusCircle, label: "Not applicable", tone: "slate" },
  VALIDATION_FAILED: { icon: AlertTriangle, label: "Validation failed", tone: "red" },
  CONFLICT_ESCALATED: { icon: AlertTriangle, label: "Conflict escalated", tone: "red" },
  FAILED: { icon: XCircle, label: "Failed", tone: "red" },
  REJECTED: { icon: XCircle, label: "Rejected", tone: "red" },
  APPLIED: { icon: CheckCircle2, label: "Applied", tone: "amber" },
  SUPERSEDED: { icon: Archive, label: "Superseded", tone: "slate" },
  PAUSED: { icon: Lock, label: "Paused", tone: "red" },
  RETIRED: { icon: Archive, label: "Retired", tone: "slate" },         // a source nobody captured evidence for (item 148)
  // Tenant Settings → Taxes (Phase 5b)
  PROPOSED: { icon: Clock, label: "Proposed", tone: "amber" },
  WITHDRAWN: { icon: MinusCircle, label: "Withdrawn", tone: "slate" },
  OPEN: { icon: AlertTriangle, label: "Open", tone: "amber" },
  RESOLVED: { icon: CheckCircle2, label: "Resolved", tone: "green" },
  REVOKED: { icon: XCircle, label: "Revoked", tone: "red" },
  EXPIRED: { icon: Clock, label: "Expired", tone: "red" },
  STALE: { icon: AlertTriangle, label: "Stale", tone: "amber" },
  AMBIGUOUS: { icon: AlertTriangle, label: "Ambiguous", tone: "amber" },
  NOT_FOUND: { icon: XCircle, label: "Not found", tone: "red" },
  NOT_RESOLVED: { icon: Circle, label: "Not resolved", tone: "slate" },
  VERIFIED: { icon: BadgeCheck, label: "Verified", tone: "green" },
  UNVERIFIED: { icon: Circle, label: "Unverified", tone: "slate" },
  INVALID: { icon: XCircle, label: "Invalid", tone: "red" },
  NOT_VALID: { icon: XCircle, label: "Not valid", tone: "red" },        // R2-12: the backend's GSTIN check outcome
  UNAVAILABLE: { icon: Clock, label: "Check unavailable", tone: "amber" },
  GOVERNED: { icon: ShieldCheck, label: "Automatic tax", tone: "green", help: "Automatic (governed) tax: worked out from this company's registrations and the approved rules." },
  LEGACY_MANUAL: { icon: FileEdit, label: "Legacy manual", tone: "slate", help: "Manual tax: invoices use the tax rates you enter yourself." },
  EFFECTIVE: { icon: CheckCircle2, label: "In effect", tone: "green" },
  NOT_EFFECTIVE: { icon: XCircle, label: "Not in effect", tone: "red" },
  SUSPENDED: { icon: Lock, label: "Suspended", tone: "red" },
  // R2-2: a signed exception, never presented as certified
  GRANDFATHERED: { icon: Clock, label: "Grandfathered (not certified)", tone: "amber" },
  // Provider operations (Phase 5c)
  PENDING: { icon: Clock, label: "Pending", tone: "slate" },
  UNCERTAIN: { icon: AlertTriangle, label: "Uncertain: checking the provider", tone: "amber" },
  REMOTE_COMMITTED: { icon: Clock, label: "Committed at provider, finishing locally", tone: "amber" },
  REVIEW_REQUIRED: { icon: AlertTriangle, label: "Needs review", tone: "red" },
  DONE: { icon: CheckCircle2, label: "Done", tone: "green" },
  // Pilot readiness (item 197)
  NOT_DONE: { icon: Clock, label: "Not done", tone: "amber" },
  MET: { icon: CheckCircle2, label: "Met", tone: "green" },
  NOT_MET: { icon: Clock, label: "Not met", tone: "amber" },
  PEOPLE_REQUIRED: { icon: FileEdit, label: "A person must sign", tone: "amber" },
  VOIDED: { icon: MinusCircle, label: "Voided", tone: "slate" },
  CANCELLED: { icon: MinusCircle, label: "Cancelled: re-quote", tone: "amber" },
  CLOSED: { icon: CheckCircle2, label: "Circuit closed (normal)", tone: "green" },
  HEALTHY: { icon: CheckCircle2, label: "Healthy", tone: "green" },
  UNHEALTHY: { icon: XCircle, label: "Health check failed", tone: "red" },
  GO_LIVE_PENDING: { icon: AlertTriangle, label: "Must pass before go-live", tone: "amber" },
  UNCHECKED: { icon: Circle, label: "Not tested yet", tone: "slate" },
  ESTIMATE_ONLY: { icon: ShieldCheck, label: "Safe mode: estimate only", tone: "blue" },
  COMMIT: { icon: KeyRound, label: "Commit (issues invoices)", tone: "slate" },
  MFA_ENROLLED: { icon: ShieldCheck, label: "MFA on", tone: "green" },
  MFA_NOT_ENROLLED: { icon: Circle, label: "MFA not set up", tone: "slate" },
  // Rule-pack integrity (Phase 8 PR 1)
  INTEGRITY_MATCH: { icon: ShieldCheck, label: "Code matches approved hash", tone: "green" },
  INTEGRITY_MISMATCH: { icon: XCircle, label: "Code differs from approved hash", tone: "red" },
  INTEGRITY_CODE_MISSING: { icon: XCircle, label: "Approved code not running", tone: "red" },
  // Shadow compare (Phase 7)
  SHADOWING: { icon: Clock, label: "Shadowing", tone: "blue" },
  ENDED: { icon: Archive, label: "Ended", tone: "slate" },
  SHADOW_MATCH: { icon: CheckCircle2, label: "Matches", tone: "green" },
  SHADOW_DIFFERENT: { icon: AlertTriangle, label: "Differs", tone: "amber" },
  NOT_DETERMINED: { icon: XCircle, label: "Would be blocked: not determined", tone: "red" },
  ERROR: { icon: XCircle, label: "Compare failed", tone: "red" },
  EXIT_READY: { icon: BadgeCheck, label: "Exit threshold met (advice)", tone: "green" },
  EXIT_NOT_YET: { icon: Clock, label: "Exit threshold not met yet", tone: "slate" },
  REGRESSION_CURRENT: { icon: CheckCircle2, label: "Regression report current", tone: "green" },
  REGRESSION_MISSING: { icon: AlertTriangle, label: "Regression report needed", tone: "amber" },
  // Item 160: the retroactive preview has its own words, so it never seems to contradict the regression above it.
  PREVIEW_REVIEWED: { icon: CheckCircle2, label: "Preview reviewed", tone: "green" },
  PREVIEW_NOT_RUN: { icon: AlertTriangle, label: "Preview not run yet", tone: "amber" },
  PREVIEW_OUTDATED: { icon: AlertTriangle, label: "Preview out of date", tone: "amber" },
  // Remediation (Phase 7 PR 4)
  EXECUTED: { icon: CheckCircle2, label: "Executed", tone: "green" },
  REVERSED: { icon: Archive, label: "Reversed", tone: "slate" },
  REMEDIATED: { icon: BadgeCheck, label: "Already remediated", tone: "slate" },
};

const TONES = {
  green: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  blue: "border-sky-200 bg-sky-50 text-sky-800 dark:border-sky-800 dark:bg-sky-950 dark:text-sky-200",
  amber: "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200",
  red: "border-red-200 bg-red-50 text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-200",
  slate: "border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200",
};

/** An enum value as the API takes it: lower case (the API answers with the
 *  upper-case name, which the screens show and compare against). */
export function apiEnum(value) {
  return value ? String(value).trim().toLowerCase() : value;
}

export function humanize(value) {
  if (!value) return "—";
  const s = String(value).replace(/_/g, " ").toLowerCase().replace(/rulepack/g, "rule pack");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

/** The word on a status chip ("Draft" for PENDING_REVIEW): filters use the same words as the chips. */
export const statusText = (status) => STATUS_STYLES[status]?.label || humanize(status);

/** A status as icon + text: the meaning never depends on colour. */
export function TaxStatusBadge({ status, note, title }) {
  const meta = STATUS_STYLES[status] || STATUS_STYLES[String(status || "").toUpperCase()] || { icon: Circle, label: humanize(status), tone: "slate" };
  const Icon = meta.icon;
  return (
    <span title={title || meta.help} className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-semibold ${TONES[meta.tone]}`}>
      <Icon size={13} className="shrink-0" aria-hidden="true" />
      <span>{meta.label}{note ? ` · ${note}` : ""}</span>
    </span>
  );
}

/** 3725 -> "1 h 2 min"; null -> "—". */
export function formatAge(seconds) {
  if (seconds == null) return "—";
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s} s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h} h ${m % 60} min`;
  return `${Math.floor(h / 24)} days`;
}

/** "31 Dec 2026, 16:27": day, short month, year and 24-hour time, no seconds (local time; a server time without a zone is
 *  UTC). The one format of every Tax Control Center page (item 158). */
export function formatShortDateTime(value) {
  if (!value) return "—";
  const d = parseInstant(value);
  if (!d) return String(value);
  const date = d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
  return `${date}, ${time}`;
}

export const formatDateTime = formatShortDateTime;

/** "31 Dec 2026": a date without time. */
export function formatShortDate(value) {
  if (!value) return "—";
  const d = parseInstant(value);
  return d ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : String(value);
}

// ── Reference lists and tax-staff names (Phase 5b) ───────────────────────

/** All pages of a small reference list, loaded once per mount when `enabled`. */
export function useReferenceList(fetchPage, enabled = true) {
  const [items, setItems] = useState([]);
  const fetchRef = useRef(fetchPage);
  fetchRef.current = fetchPage;
  useEffect(() => {
    if (!enabled) return undefined;
    let cancelled = false;
    fetchAllPages((args) => fetchRef.current(args)).then((all) => { if (!cancelled) setItems(all); }).catch(() => {});
    return () => { cancelled = true; };
  }, [enabled]);
  return items;
}

let peoplePromise = null;
/** Test hook: forget the cached tax-staff names. */
export function resetPeopleCache() { peoplePromise = null; }

const ROLE_NAMES = { TAX_REVIEWER: "Tax Reviewer", TAX_PUBLISHER: "Tax Publisher" };

/**
 * `nameOf(id)` → "Mara Maker (Tax Reviewer)" for platform tax staff (the
 * /people lookup, fetched once and shared), else "user #id" until loaded or
 * when the id isn't tax staff.
 */
/** All platform tax staff ({ id, name, platform_role, active }); null while loading. */
export function useTaxPeople() {
  const [people, setPeople] = useState(null);
  useEffect(() => {
    let cancelled = false;
    if (!peoplePromise) peoplePromise = fetchAllPages(listTaxPeople).catch(() => { peoplePromise = null; return []; });
    peoplePromise.then((all) => { if (!cancelled) setPeople(all); });
    return () => { cancelled = true; };
  }, []);
  return people;
}

/** `labels` ({ id: "Name (email)" }, sent with a rule-pack version) comes first: it also names people who are no longer tax
 *  staff, so a screen that has it never shows a raw id. */
export function usePeopleNames(labels) {
  const [people, setPeople] = useState(null);
  useEffect(() => {
    let cancelled = false;
    if (!peoplePromise) peoplePromise = fetchAllPages(listTaxPeople).catch(() => { peoplePromise = null; return []; });
    peoplePromise.then((all) => { if (!cancelled) setPeople(new Map(all.map((p) => [p.id, p]))); });
    return () => { cancelled = true; };
  }, []);
  return useCallback((id) => {
    if (id == null) return null;
    if (labels?.[id]) return labels[id];
    const p = people?.get(id);
    if (p) return personLabel(p);
    return labels ? "an unknown account" : `user #${id}`;
  }, [people, labels]);
}

// ── People, countries, rates and dates (24 Dec 2026) ─────────────────────

/** "Name (email)", or just the email when the account has no name (two staff named alike stay distinguishable). */
export function personLabel(p) {
  if (!p) return null;
  if (p.label) return p.label;
  const name = (p.name || [p.first_name, p.last_name].filter(Boolean).join(" ")).trim();
  if (name && p.email && name !== p.email) return `${name} (${p.email})`;
  return p.email || name || null;
}

/** The tax role in words ("Tax Reviewer"), for lists that name who can act. */
export function taxRoleName(role) {
  return ROLE_NAMES[role] || humanize(role);
}

let regionNames = null;
/** "United Kingdom" for "GB" (the browser's own country names), or the code when unknown. */
export function countryName(code) {
  if (!code) return null;
  try {
    regionNames = regionNames || new Intl.DisplayNames(["en"], { type: "region" });
    return regionNames.of(String(code).toUpperCase()) || code;
  } catch {
    return code;
  }
}

/** A country's flag as a bundled SVG (24 Dec 2026: Windows draws flag emojis as two letters, "GB GB United Kingdom").
 * "EU" shows the EU flag. Without a flag, a small neutral badge with the code. Decorative: the name and code are always
 * next to it, so the image has an empty alt.
 * Always 20x15 (28 Dec 2026, item 40): Tailwind's `img { max-width: 100% }` made the image count as 0 wide in a table's
 * column width, so a tight Country column squeezed it to a thin red sliver. `max-w-none` and `min-w-5` stop that. */
export function CountryFlag({ code }) {
  const c = String(code || "").trim().toUpperCase();
  const url = flagUrl(c);
  if (url) {
    return <img src={url} alt="" width={20} height={15} data-flag={c}
      className="inline-block h-[15px] w-5 min-w-5 max-w-none shrink-0 rounded-[2px] object-cover ring-1 ring-slate-300 dark:ring-white/20" />;
  }
  return (
    <span aria-hidden="true" data-flag-fallback={c}
      className="inline-flex h-[15px] w-5 min-w-5 shrink-0 items-center justify-center rounded-[2px] bg-slate-200 text-[9px] font-semibold text-slate-600 dark:bg-white/10 dark:text-slate-300">
      {c.slice(0, 2) || "?"}
    </span>
  );
}

/** The country of a jurisdiction code: "GB" for "GB", "CA" for "CA-ON". */
export function countryOfJurisdiction(code) {
  const m = /^([A-Za-z]{2})(?:-|$)/.exec(String(code || ""));
  return m ? m[1].toUpperCase() : null;
}

/** [flag] United Kingdom, then "GB" small and muted. One component for every screen that shows a country. */
export function CountryCell({ code, name, sub }) {
  if (!code) return <span className={MUTED}>No country</span>;
  const c = String(code).toUpperCase();
  return (
    <span className="inline-flex items-start gap-2 whitespace-nowrap py-0.5">
      <span className="mt-[3px] shrink-0"><CountryFlag code={c} /></span>
      <span>
        <span className="font-medium">{name || countryName(c)}</span>{" "}
        <span className={`text-xs ${MUTED}`}>{c}</span>
        {sub && <span className={`block max-w-[10rem] whitespace-normal break-words text-xs ${MUTED}`}>{sub}</span>}
      </span>
    </span>
  );
}

/** A Country filter (codes from the rows or a reference list), sorted by name. */
export function CountryFilter({ value, onChange, codes, id }) {
  const unique = [...new Set((codes || []).filter(Boolean).map((c) => String(c).toUpperCase()))]
    .sort((a, b) => String(countryName(a)).localeCompare(String(countryName(b))));
  return (
    <label className="w-full min-w-0 text-sm lg:w-56" htmlFor={id}>
      <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Country</span>
      <FullLabelSelect id={id} className={FORM_CONTROL_CLASS} value={value} onChange={(e) => onChange(e.target.value)} aria-label="Filter by country">
        <option value="">All countries</option>
        {/* A native <select> cannot show images: "United Kingdom (GB)", no emoji (Windows shows those as letters). */}
        {unique.map((c) => <option key={c} value={c}>{countryName(c) === c ? c : `${countryName(c)} (${c})`}</option>)}
      </FullLabelSelect>
    </label>
  );
}

/** "20%" not "20.000000%"; null or empty → `empty`. */
// One rate formatter for the whole app (and the backend's tax/rate_format.py): "20%", never "2E+1%" or "20.000000%".
export { formatRate } from "../../utils/rateFormat";

export { dateInWords } from "../../utils/dateText";

// Field names in server checks → the labels the form uses.
const FIELD_LABELS = [
  ["rate_percent", "Rate %"], ["tax_code", "Tax code"], ["valid_from", "Valid from"], ["valid_to", "Valid to"],
  ["owner", "Owner"], ["component_id", "Component"], ["product_scope", "Product scope"], ["rate_kind", "Rate kind"],
  ["source_revision_id", "Legal source"], ["supersedes_rate_version_id", "Supersedes version"], ["reviewer_notes", "Reviewer notes"],
];
/** "rate_percent is required." → "Rate % is required." */
export function withFieldLabels(text) {
  let out = String(text ?? "");
  for (const [code, label] of FIELD_LABELS) out = out.replace(new RegExp(`\\b${code}\\b`, "g"), label);
  return out;
}

/** The server's message plus "Reference: <id>" when it sent one; null when there is no error (FormModal shows nothing). */
export function ErrorText({ message }) {
  const ref = errorReferenceFor(message);
  return (
    <span>
      {message}
      {ref && <span className="mt-1 block text-xs opacity-80" data-testid="error-reference">{formatReference(ref)}</span>}
    </span>
  );
}
export function errorNode(message) {
  return message ? <ErrorText message={message} /> : null;
}

/** A simple step line: done steps ticked, the current one highlighted (aria-current="step"). `skipped` (indexes) lists
 *  steps behind the current one that were not done, so they are never shown as ticked. */
/** `button(i)`: the props that make each step a button (guide.jsx opens a card from it). */
export function StepLine({ steps, current, label = "Progress", skipped = [], button }) {
  const Chip = button ? "button" : "span";
  return (
    <ol className="flex flex-wrap items-center gap-x-1 gap-y-2 text-sm" aria-label={label}>
      {steps.map((s, i) => {
        const passed = i < current && skipped.includes(i);
        const done = i < current && !passed;
        const now = i === current;
        return (
          <li key={s} className="flex items-center gap-1" aria-current={now ? "step" : undefined}>
            <Chip {...(button ? { type: "button", ...button(i) } : {})} className={`inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-left font-medium max-sm:min-h-9 ${button ? "cursor-help focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 focus-visible:ring-offset-2" : ""} ${
              now ? "bg-blue-700 text-white" : done ? "bg-emerald-50 text-emerald-800 ring-1 ring-inset ring-emerald-200" : `bg-slate-100 ${MUTED}`}`}>
              {done && <CheckCircle2 size={14} aria-hidden="true" />}
              <span>{s}</span>
              {done && <span className="sr-only">(done)</span>}
              {now && <span className="sr-only">(current step)</span>}
              {passed && <span className="text-xs font-normal">(not done)</span>}
            </Chip>
            {i < steps.length - 1 && <span aria-hidden="true" className={MUTED}>→</span>}
          </li>
        );
      })}
    </ol>
  );
}

// ── Cursor lists (B3) ────────────────────────────────────────────────────

/**
 * Loads the first page of a B3 list and follows next_cursor on "Load more".
 * `fetchPage({ cursor })` returns `{ items, next_cursor }`. `deps` reload
 * from the first page (filters). `all`: follow next_cursor to the end by itself, for a list that is searched and counted on
 * the screen (a count over half a list would be wrong); after an error "Load more" is offered as usual.
 */
export function useCursorList(fetchPage, deps = [], { all = false } = {}) {
  const [items, setItems] = useState([]);
  const [nextCursor, setNextCursor] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const fetchRef = useRef(fetchPage);
  fetchRef.current = fetchPage;
  const generation = useRef(0);

  const load = useCallback(async (cursor) => {
    const gen = cursor ? generation.current : ++generation.current;
    setLoading(true);
    setError(null);
    try {
      const data = await fetchRef.current({ cursor: cursor || undefined });
      if (gen !== generation.current) return;
      const page = data?.items || [];
      setItems((prev) => (cursor ? [...prev, ...page] : page));
      setNextCursor(data?.next_cursor || null);
    } catch (err) {
      if (gen === generation.current) setError(err?.message || "Couldn't load this list.");
    } finally {
      if (gen === generation.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(null);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  useEffect(() => {
    if (all && nextCursor && !loading && !error) load(nextCursor);
  }, [all, nextCursor, loading, error, load]);

  return {
    items, loading, error, hasMore: Boolean(nextCursor),
    loadMore: () => nextCursor && load(nextCursor),
    reload: () => load(null),
  };
}

export function LoadMore({ list, noun = "items" }) {
  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-2">
      <p className={`text-xs ${MUTED}`} aria-live="polite">
        Showing {list.items.length} {noun}{list.hasMore ? " — more available" : ""}
      </p>
      {list.hasMore && (
        <Button size="sm" onClick={list.loadMore} loading={list.loading}>
          Load more
        </Button>
      )}
    </div>
  );
}

export function InlineError({ message, reference }) {
  if (!message) return null;
  // R3-15: the safe message plus the request's correlation id ("Reference: <id>") when the server sent one.
  const ref = reference || errorReferenceFor(message);
  return (
    <div role="alert" className="mb-3 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800 dark:border-red-800 dark:bg-red-950 dark:text-red-200">
      <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <span>
        {message}
        {ref && <span className="mt-1 block text-xs opacity-80" data-testid="error-reference">{formatReference(ref)}</span>}
      </span>
    </div>
  );
}

// ── MFA step-up: prompt, then retry the action once ──────────────────────

export const STEP_UP_ERROR = "TAX_REGISTRY_STEP_UP_REQUIRED";

const TAX_STEP_UP_TEXT = "Approving and publishing tax registry changes needs a fresh authenticator code.";

function StepUpModal({ open, onCancel, onSubmit, busy, error, description = TAX_STEP_UP_TEXT }) {
  const [useRecovery, setUseRecovery] = useState(false);
  const [value, setValue] = useState("");
  const inputId = useId();
  const errorId = `${inputId}-error`;
  return (
    <FormModal
      open={open}
      onClose={onCancel}
      onSubmit={() => onSubmit(useRecovery ? { recovery_code: value.trim() } : { code: value.trim() })}
      title="Confirm with MFA"
      description={description}
      icon={KeyRound}
      busy={busy}
      error={errorNode(error)}
      errorId={errorId}
      submitLabel="Confirm"
    >
      <Field label={useRecovery ? "Recovery code" : "Authenticator code"} htmlFor={inputId} required>
        <input
          id={inputId}
          className={FORM_CONTROL_CLASS}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          inputMode={useRecovery ? "text" : "numeric"}
          autoComplete="one-time-code"
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          minLength={6}
          maxLength={useRecovery ? 20 : 8}
          required
          autoFocus
        />
      </Field>
      <button
        type="button"
        className="text-sm font-medium text-brand-700 underline underline-offset-2 dark:text-brand-300"
        onClick={() => setUseRecovery((v) => !v)}
      >
        {useRecovery ? "Use an authenticator code instead" : "Use a recovery code instead"}
      </button>
    </FormModal>
  );
}

/**
 * `run(action, body)` calls `action(body)`. If the backend answers
 * TAX_REGISTRY_STEP_UP_REQUIRED, it prompts for a code and retries the
 * action once with it. Resolves with the action's result, or null when the
 * user cancels; other errors reject.
 */
/** `description` explains what the code confirms (default: tax registry approvals). */
export function useStepUp(description) {
  const [pending, setPending] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const promptSeq = useRef(0);

  const run = useCallback(async (action, body = {}) => {
    try {
      return await action(body);
    } catch (err) {
      if (err?.code !== STEP_UP_ERROR) throw err;
      return new Promise((resolve, reject) => {
        setError(null);
        promptSeq.current += 1;
        setPending({ id: promptSeq.current, action, body, resolve, reject });
      });
    }
  }, []);

  const submit = async (factor) => {
    if (!pending) return;
    setBusy(true);
    setError(null);
    try {
      const result = await pending.action({ ...pending.body, ...factor });
      pending.resolve(result);
      setPending(null);
    } catch (err) {
      // A wrong code is shown in the prompt; the user may try another code.
      setError(err?.message || "Step-up failed.");
    } finally {
      setBusy(false);
    }
  };

  const cancel = () => {
    if (busy) return;
    pending?.resolve(null);
    setPending(null);
  };

  // A new key per prompt gives the modal fresh state each time it opens (no reset-on-open effect that could
  // run after the user has typed and leave the required input empty).
  const modal = <StepUpModal key={pending ? pending.id : "closed"} open={Boolean(pending)} onCancel={cancel} onSubmit={submit} busy={busy} error={error} description={description} />;
  return { run, modal };
}

// ── The backend's approve verdict for one version ────────────────────────

/**
 * For a version IN_APPROVAL, the inbox's can_approve / reason_if_not for
 * the current user (the backend's own maker-checker answer). Pages through
 * the inbox for that kind until the item is found. `fallback` is used for
 * other statuses (e.g. publish after approval).
 */
export function useApprovalVerdict(kind, version, fallbackReason) {
  const [verdict, setVerdict] = useState(null);
  const id = version?.id;
  const inApproval = version?.status === "IN_APPROVAL";
  useEffect(() => {
    let cancelled = false;
    setVerdict(null);
    if (!inApproval || id == null) return undefined;
    (async () => {
      let cursor;
      for (let page = 0; page < 20; page += 1) {
        const data = await listApprovalsInbox({ kind, cursor });
        const hit = (data?.items || []).find((i) => i.id === id);
        if (hit) {
          if (!cancelled) setVerdict({ canApprove: hit.can_approve, reason: hit.reason_if_not });
          return;
        }
        if (!data?.next_cursor) break;
        cursor = data.next_cursor;
      }
      if (!cancelled) setVerdict({ canApprove: !fallbackReason, reason: fallbackReason });
    })().catch(() => { if (!cancelled) setVerdict({ canApprove: !fallbackReason, reason: fallbackReason }); });
    return () => { cancelled = true; };
  }, [kind, id, inApproval, fallbackReason]);
  if (!inApproval) return { canApprove: !fallbackReason, reason: fallbackReason, loading: false };
  return verdict ? { ...verdict, loading: false } : { canApprove: false, reason: null, loading: true };
}

// ── Reason prompt (submit / reject need a reason) ────────────────────────

/** Approve, reject and publish of a tax change need a reason of at least this many characters (the backend says 400). */
export const DECISION_REASON_MIN = 10;

/** `initial`: the text it opens with (a suggestion to edit, or what was typed before an error). `mustAdd`: the suggestion is only a start ("Please correct: ") and is refused unchanged. `optional`: the reason may be left empty, but one that is given still needs `minLength` characters. */
/** Item 180: which item a dialog is for, in the same words everywhere (itemLabels.js). */
export function DialogItem({ item }) {
  return item ? <p data-testid="dialog-item" className={`break-words rounded-lg bg-slate-100 px-3 py-2 text-sm font-semibold dark:bg-slate-800 ${STRONG}`}>{item}</p> : null;
}

export function ReasonModal({ open, item, title, description, submitLabel, busy, error, onCancel, onSubmit, minLength = 1,
                              optional = false, initial = "", mustAdd = false, hint, help = null, children }) {
  const [reason, setReason] = useState(initial);
  const [short, setShort] = useState(null);
  const id = useId();
  // eslint-disable-next-line react-hooks/exhaustive-deps -- only when it opens: never over what is being typed
  useEffect(() => { if (open) { setReason(initial); setShort(null); } }, [open]);
  const submit = () => {
    const text = reason.trim();
    if (mustAdd && text === initial.trim()) { setShort("Say what is wrong and what to correct: the person who asked reads this."); return; }
    if (text.length < minLength && (text || !optional)) {
      setShort(`Enter a reason of at least ${minLength} characters${optional ? ", or leave it empty" : ""}.`);
      return;
    }
    onSubmit(text);
  };
  return (
    <FormModal open={open} onClose={onCancel} onSubmit={submit} title={title}
               description={description} busy={busy} error={short || errorNode(error)} submitLabel={submitLabel}>
      <DialogItem item={item} />
      {children}
      <Field label={optional ? "Reason (optional)" : "Reason"} htmlFor={id} required={!optional}
             hint={`${hint ? `${hint} ` : ""}Recorded in the approval record and the audit log${minLength > 1 ? ` (at least ${minLength} characters)` : ""}.`}>
        <textarea autoComplete="off" id={id} className={FORM_CONTROL_CLASS} rows={3} value={reason} minLength={minLength}
                  onChange={(e) => setReason(e.target.value)} required={!optional} />
        <SmartReason ask={open ? help : null} value={reason} onPick={setReason} />
      </Field>
    </FormModal>
  );
}

// ── Withdraw a draft nobody submitted (28 Dec 2026, item 47) ─────────────

/**
 * The "Withdraw draft" action and its reason prompt, the same for rates, tax-code sets, market availability and rule
 * packs. The person who drafted it and any Tax Reviewer may do it; the backend checks both that and that the version was
 * never submitted. `onWithdraw(reason)` makes the call; `actions` (guide.jsx useActions) opens it again when that fails. Returns { action, modal }: an ActionBar action and an element.
 */
export function useWithdraw({ version, item, editable, canWrite, user, noun, onWithdraw, actions }) {
  const [asking, setAsking] = useState(false);
  const retry = actions?.withdrawRetry;
  const close = () => { setAsking(false); if (retry) actions.stopAsking(); };
  const mine = user?.id != null && user.id === version.created_by_user_id;
  const hidden = !editable.includes(version.status) || Boolean(version.submitted_at) || !(canWrite || mine);
  return {
    action: { key: "withdraw", label: "Withdraw draft", hidden,
      help: "Closes this draft. The record is kept, but it can't be reopened.", onClick: () => setAsking(true) },
    modal: (
      <ReasonModal item={item} open={asking || Boolean(retry)} busy={false} error={retry?.error || null} initial={retry?.initial || ""} minLength={DECISION_REASON_MIN} title={`Withdraw this ${noun}`}
                   submitLabel="Withdraw draft"
                   description="Nothing is deleted: it stays on record as Withdrawn, with your name and reason, and leaves the list. It can't be reopened."
                   onCancel={close} onSubmit={(reason) => { close(); onWithdraw(reason); }} />
    ),
  };
}

/** Who withdrew this version, when and why. */
export function WithdrawnNote({ version }) {
  if (version.status !== "WITHDRAWN") return null;
  const w = version.withdrawal;
  return (
    <div data-testid="withdrawn-note" className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100">
      <p className="font-semibold">Withdrawn{w ? ` by ${w.by}${w.at ? ` · ${formatShortDateTime(w.at)}` : ""}` : ""}</p>
      {w?.reason && <p>Reason: {w.reason}</p>}
      <p className="text-xs">It was never submitted. This version is read-only.</p>
    </div>
  );
}

/** Item 183: rejected, withdrawn, superseded and rolled-back versions are out of the way until they are asked for. */
export function HideClosed({ checked, onChange }) {
  return (
    <label className={`flex min-h-[2.75rem] items-center gap-2 whitespace-nowrap text-sm ${STRONG}`} title="Closed: rejected, withdrawn, superseded or rolled back.">
      <input type="checkbox" className="h-4 w-4" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      Hide closed
    </label>
  );
}

export function ShowWithdrawn({ checked, onChange }) {
  return (
    <label className={`flex min-h-[2.75rem] items-center gap-2 whitespace-nowrap text-sm ${STRONG}`}>
      <input type="checkbox" className="h-4 w-4" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      Show withdrawn
    </label>
  );
}

// ── Emergency approvals: one click, with an optional reason (24 Dec 2026) ──

/** A reason box for a rollback / activation-cancellation approval: optional, at least 10 characters when given. */
export function OptionalReasonInput({ value, onChange, label = "Reason (optional)" }) {
  const id = useId();
  return (
    <label htmlFor={id} className="block min-w-0 flex-1 text-xs">
      <span className={`mb-1 block font-semibold ${MUTED}`}>{label}</span>
      <input autoComplete="off" id={id} className={FORM_CONTROL_CLASS} value={value} maxLength={2000}
             placeholder={`Why, in ${DECISION_REASON_MIN}+ characters (kept in the audit log)`}
             onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

/** {} when empty, { reason } when long enough; throws the message to show otherwise. */
export function optionalReasonBody(value) {
  const text = String(value || "").trim();
  if (!text) return {};
  if (text.length < DECISION_REASON_MIN) {
    throw new Error(`A reason must be at least ${DECISION_REASON_MIN} characters (or leave it empty).`);
  }
  return { reason: text };
}

// ── Maker-checker action bar ─────────────────────────────────────────────

/**
 * actions: [{ key, label, onClick, variant, disabled, reason, hidden, help }].
 * help: one line saying what happens and whether it can be undone: the button's tooltip, and a list under the buttons for
 * touch and keyboard (item 145). fill: full-width buttons (a phone's footer).
 * A disabled action shows why, as text tied to the button (never only a
 * greyed-out control). The backend enforces the same rules.
 */
export function ActionBar({ actions, busyKey, fill = false, highlight = false, footer = false }) {
  const visible = actions.filter((a) => !a.hidden);
  if (!visible.length) return null;
  return (
    <div className="space-y-2">
      <div className={`flex flex-wrap gap-2 ${footer && !fill ? "justify-end" : ""}`}>
        {visible.map((a) => (
          <Button
            key={a.key}
            variant={a.variant || (footer && a.key === "reject" ? "danger" : "secondary")}
            size={footer ? "md" : "sm"}
            title={a.help}
            data-main={a.variant === "primary" || undefined}
            className={`${fill ? "min-h-11 flex-1" : ""} ${highlight && a.variant === "primary" ? "ring-4 ring-amber-400 ring-offset-2" : ""}`}
            onClick={a.onClick}
            disabled={Boolean(a.reason) || a.disabled}
            loading={busyKey === a.key}
            aria-describedby={a.reason ? `why-${a.key}` : undefined}
          >
            {a.label}
          </Button>
        ))}
      </div>
      {visible.filter((a) => a.reason).map((a) => (
        <p key={a.key} id={`why-${a.key}`} className={`flex items-start gap-1.5 text-xs ${MUTED}`}>
          <Lock size={13} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>{a.reason.startsWith(a.label) ? a.reason : <><strong>{a.label} unavailable:</strong> {a.reason}</>}</span>
        </p>
      ))}
      {visible.some((a) => a.help) && (
        <details className="text-xs">
          <summary className={`inline-flex min-h-6 cursor-pointer items-center gap-1 rounded font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${MUTED}`}>
            <HelpCircle size={14} aria-hidden="true" />What {visible.length === 1 ? "does this button" : "do these buttons"} do?
          </summary>
          <dl className="mt-1 space-y-1">
            {visible.filter((a) => a.help).map((a) => (
              <div key={a.key}><dt className={`inline font-semibold ${STRONG}`}>{a.label}: </dt><dd className={`inline ${MUTED}`}>{a.help}</dd></div>
            ))}
          </dl>
        </details>
      )}
    </div>
  );
}

// ── Version timeline (history) ───────────────────────────────────────────

/** The version's lifecycle from its own timestamps and people. */
export function VersionTimeline({ version }) {
  const nameOf = usePeopleNames(version.people);
  const entries = [
    ["Drafted", version.created_at, version.created_by_user_id ?? version.maker_user_id],
    ["Submitted for approval", version.submitted_at, version.maker_user_id],
    ["Approved", version.approved_at, version.checker_user_id],
    ["Published", version.published_at, version.publisher_user_id],
    ["Superseded", version.superseded_at, null],
  ].filter(([, at]) => at);
  if (version.status === "REJECTED") entries.push(["Rejected", null, version.checker_user_id]);
  const withdrawn = version.status === "WITHDRAWN" ? version.withdrawal : null;
  return (
    <ol className="space-y-2" aria-label="Version history">
      {entries.map(([label, at, who]) => (
        <li key={label} className="flex flex-wrap items-baseline gap-x-2 text-sm">
          <span className={`font-semibold ${STRONG}`}>{label}</span>
          <span className={MUTED}>{formatDateTime(at)}{who != null ? ` · ${nameOf(who)}` : ""}</span>
        </li>
      ))}
      {withdrawn && (
        <li className="flex flex-wrap items-baseline gap-x-2 text-sm">
          <span className={`font-semibold ${STRONG}`}>Withdrawn</span>
          <span className={MUTED}>{formatDateTime(withdrawn.at)} · {withdrawn.by}: {withdrawn.reason}</span>
        </li>
      )}
      {version.rejection_reason && (
        <li className={`text-sm ${MUTED}`}>Reason: {version.rejection_reason}</li>
      )}
      {version.predecessor_id && (
        <li className={`text-sm ${MUTED}`}>Replaces version #{version.predecessor_id}</li>
      )}
    </ol>
  );
}

/** A one-line result above the details: neutral when it is what the change is meant to do, amber when someone should look. */
export function ResultSummary({ summary, testId = "result-summary" }) {
  if (!summary) return null;
  const Icon = summary.unexpected ? AlertTriangle : Info;
  return (
    <p data-testid={testId} data-unexpected={summary.unexpected || undefined} className={`flex items-start gap-2 rounded-lg border p-3 text-sm font-medium ${TONES[summary.unexpected ? "amber" : "slate"]}`}>
      <Icon size={16} className="mt-0.5 shrink-0" aria-hidden="true" /><span className="min-w-0">{summary.text}</span>
    </p>
  );
}

export function ValidationList({ title, items, tone = "red" }) {
  if (!items?.length) return null;
  const color = tone === "red" ? "text-red-800 dark:text-red-200" : "text-amber-900 dark:text-amber-200";
  return (
    <div>
      <p className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>{title}</p>
      <ul className={`mt-1 list-disc space-y-1 pl-5 text-sm ${color}`}>
        {items.map((e) => <li key={e}>{e}</li>)}
      </ul>
    </div>
  );
}

// ── Audit-evidence bundle export (Phase 5c, launch gate 06) ──────────────

/** Save text as a downloaded file (CSV reports, evidence bundles). */
export function saveFile(name, text, type) {
  if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") return;
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/**
 * Downloads the sealed audit-evidence bundle for one record: JSON (the
 * machine-checkable bundle with its own SHA-256) or a printable HTML
 * summary. The backend audits every export and decides who may export.
 */
export function EvidenceExport({ fetchBundle, filename, noun = "record" }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [sha, setSha] = useState(null);
  const run = async (format) => {
    setBusy(format);
    setError(null);
    try {
      const body = await fetchBundle(format);
      if (format === "json") {
        setSha(body?.bundle_sha256 || null);
        saveFile(`${filename}.json`, JSON.stringify(body, null, 2), "application/json");
      } else {
        saveFile(`${filename}.html`, String(body ?? ""), "text/html");
      }
    } catch (err) {
      setError(err?.message || "The export failed.");
    } finally {
      setBusy(null);
    }
  };
  return (
    <div className="space-y-1" role="group" aria-label={`Audit evidence for this ${noun}`}>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="secondary" loading={busy === "json"} disabled={Boolean(busy)} onClick={() => run("json")}>
          Export evidence (JSON)
        </Button>
        <Button size="sm" variant="secondary" loading={busy === "html"} disabled={Boolean(busy)} onClick={() => run("html")}>
          Printable summary
        </Button>
      </div>
      {sha && <p className={`text-xs ${MUTED}`}>Bundle SHA-256: <code className="break-all">{sha}</code></p>}
      <InlineError message={error} />
    </div>
  );
}

// ── Detail drawer and no-access page ─────────────────────────────────────

/** `size="drawer"` for long details; `label` names the dialog when the title is more than text. */
export function DetailModal({ open, onClose, title, label, description, size = "lg", children }) {
  return (
    <Modal open={open} onClose={onClose} title={title} description={description} size={size} ariaLabel={label || title}>
      {/* relative: screen-reader-only text stays inside the scrolling body instead of stretching the dialog */}
      <div className="relative space-y-5">{children}</div>
    </Modal>
  );
}

export function DefinitionList({ rows, columns = 2 }) {
  return (
    <dl className={`grid grid-cols-1 content-start gap-x-6 gap-y-2 ${columns === 2 ? "sm:grid-cols-2" : ""}`}>
      {rows.filter(Boolean).map(([term, value]) => (
        <div key={term} className="min-w-0">
          <dt className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>{term}</dt>
          <dd className={`break-words text-sm ${STRONG}`}>{value ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function NoAccess() {
  return <RoleAccessNotice title="the Tax Control Center" roles={TAX_REGISTRY_READERS} />;
}

// ── Success toast ────────────────────────────────────────────────────────

const TOAST_MS = 8000;
/** `show("Approved. Next: Publish.", { to, label })` (the link is optional) and the element to render. The live region is always there, so it is announced; render
 *  it inside the open dialog, because assistive technology ignores what is outside one. */
export function useSuccessToast(testId = "success-toast") {
  const [toast, setToast] = useState(null);
  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(null), TOAST_MS);
    return () => clearTimeout(t);
  }, [toast]);
  const element = (
    <div role="status" aria-live="polite" data-testid={testId}
      className="pointer-events-none fixed inset-x-0 bottom-28 z-[120] flex justify-center px-4 lg:left-auto lg:right-0 lg:w-[1040px]">
      {toast && (
        <div className={`pointer-events-auto flex items-center gap-2 rounded-xl py-2 ${toast.link?.tone === "amber" ? "bg-amber-900" : "bg-emerald-800"} pl-4 pr-2 text-sm font-semibold text-white shadow-lg`}>
          {toast.link?.tone === "amber" ? <AlertTriangle size={18} className="shrink-0" aria-hidden="true" /> : <CheckCircle2 size={18} className="shrink-0" aria-hidden="true" />}
          <span>{toast.text}{toast.link?.to && <>{" "}<Link to={toast.link.to} className="whitespace-nowrap underline underline-offset-2">{toast.link.label}</Link></>}</span>
          <button type="button" aria-label="Dismiss message" onClick={() => setToast(null)}
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg hover:bg-white/15 focus:outline-none focus-visible:ring-2 focus-visible:ring-white">
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      )}
    </div>
  );
  return { show: useCallback((text, link) => setToast({ text, link }), []), element };
}

// Beside the menu, a 1024 to 1279px window leaves 630 to 890px for a list: too little for eight columns.
const BELOW_XL = "(max-width: 1279.98px)";
// From 1280 to 1439px a list has 950 to 1110px: columns marked `low` are left out (item 185). They are in the opened item.
const BELOW_WIDE = "(max-width: 1439.98px)";
/** The Country column never gets narrower than a flag, a long name and its code. */
export const COUNTRY_COLUMN = "min-w-[9.5rem]";
const columnClass = (c) => `${c.right ? "text-right" : ""} ${c.key === "country" ? COUNTRY_COLUMN : ""} ${c.nowrap ? "whitespace-nowrap" : ""}`;

/** One card per row, for screens too narrow for the columns. A column with `heading` goes on the card's first line. */
function RowCards({ caption, columns, rows, onOpen, openLabel, dim, sort }) {
  const value = (c, row) => (c.render ? c.render(row) : row[c.key] ?? "—");
  const cards = (
    <ul className="space-y-3" aria-label={caption}>
      {rows.map((row) => (
        <li key={row.key ?? row.id} className={`rounded-xl border border-slate-200 p-3 dark:border-slate-700 ${dim?.(row) ? "bg-slate-100 dark:bg-slate-800" : ""}`}>
          <div className="flex items-start justify-between gap-3">
            <div className={`min-w-0 break-words text-sm ${STRONG}`}>{columns.filter((c) => c.heading).map((c) => <div key={c.key}>{value(c, row)}</div>)}</div>
            {onOpen && <Button size="sm" className="shrink-0 max-sm:min-h-11" onClick={() => onOpen(row)} aria-label={openLabel(row)}>Open</Button>}
          </div>
          <dl className="mt-2 grid gap-x-4 gap-y-2 sm:grid-cols-2">
            {columns.filter((c) => !c.heading).map((c) => (
              <div key={c.key} className="min-w-0">
                <dt className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>{c.label}</dt>
                <dd className={`break-words text-sm ${STRONG}`}>{value(c, row)}</dd>
              </div>
            ))}
          </dl>
        </li>
      ))}
    </ul>
  );
  const sortable = sort ? columns.filter((c) => c.sort) : [];
  if (!sortable.length) return cards;
  // Cards have no headings: the same buttons, folded away.
  return (
    <>
      <details className="mb-3 text-sm">
        <summary className={`inline-flex min-h-11 cursor-pointer items-center rounded font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${STRONG}`}>
          Sorted by: {sort.column ? <>&nbsp;{sort.column.label} <SortArrow direction={sort.direction(sort.column)} /></> : <>&nbsp;usual order</>}
        </summary>
        <div className="flex flex-wrap gap-2 pt-1" role="group" aria-label={`Sort ${caption}`}>
          {sortable.map((c) => (
            <button key={c.key} type="button" aria-pressed={sort.column === c} onClick={() => sort.toggle(c.key)}
              className={`inline-flex min-h-11 items-center gap-1 rounded-full border px-3 text-xs font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${
                sort.column === c ? "border-blue-700 text-blue-800 dark:text-blue-200" : `border-slate-300 dark:border-slate-600 ${STRONG}`}`}>
              {c.label}<SortArrow direction={sort.direction(c)} />
            </button>
          ))}
        </div>
      </details>
      {cards}
    </>
  );
}

const SortArrow = ({ direction }) => (direction === "none" ? null : (
  <><span aria-hidden="true" className="text-[10px]">{direction === "ascending" ? "▲" : "▼"}</span><span className="sr-only">, {direction}</span></>
));

/** A heading that sorts by its column (item 159). */
function SortHeading({ column, sort, className }) {
  const direction = sort.direction(column);
  return (
    <th scope="col" aria-sort={direction} className={className}>
      <button type="button" onClick={() => sort.toggle(column.key)}
        className={`-mx-1 inline-flex min-h-6 items-center gap-1 rounded px-1 text-left font-semibold uppercase tracking-wider hover:text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 dark:hover:text-white ${direction === "none" ? "" : STRONG}`}>
        {column.label}{direction !== "none" && <span aria-hidden="true" className="text-[10px]">{direction === "ascending" ? "▲" : "▼"}</span>}
      </button>
    </th>
  );
}

/** A simple accessible table: caption for screen readers, rows clickable via a button. Column options: `nowrap`, `low` (left out from 1280 to 1439px; `render` gets true as its second argument then), and with
 *  `cards` (stacked cards below 1280px, tighter cells above it) `heading`. "Open" stays at the right edge while the rest
 *  scrolls. `dim(row)` greys a row out (a retired source). `sortName`: the headings of columns with `sort` are clickable, and
 *  the choice is kept under this name (see sorting.js). */
export function TaxTable({ caption, columns: all, rows: unsorted, onOpen, empty = "Nothing here yet.", cards = false, dim, sortName }) {
  const narrow = useMediaQuery(BELOW_XL);
  const tight = useMediaQuery(BELOW_WIDE);
  const columns = tight && !narrow ? all.filter((c) => !c.low) : all;          // cards have room for every column
  const sort = useColumnSort(sortName, all, unsorted);
  const rows = sort.rows;
  const openLabel = (row) => `Open ${row.title || `#${row.id}`}`;
  if (!rows.length) return <p className={`py-6 text-center text-sm ${MUTED}`}>{empty}</p>;
  const cell = cards ? "px-1.5 py-2" : "px-3 py-2";
  // The shadow says that columns go on behind it when a list is still wider than its place.
  const pinned = `!sticky right-0 bg-white shadow-[-8px_0_8px_-8px_rgba(15,23,42,0.25)] dark:bg-slate-900 ${cards ? "py-2" : cell}`;
  if (cards && narrow) return <RowCards caption={caption} columns={columns} rows={rows} onOpen={onOpen} openLabel={openLabel} dim={dim} sort={sortName ? sort : null} />;
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`${caption} (scrollable)`}>
      <table className={`w-full min-w-[640px] text-left ${cards ? "text-[13px]" : "text-sm"}`}>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className={`border-b border-slate-200 text-xs uppercase tracking-wider dark:border-slate-700 ${MUTED}`}>
            {columns.map((c) => (sortName && c.sort
              ? <SortHeading key={c.key} column={c} sort={sort} className={`${cell} ${columnClass(c)}`} />
              : <th key={c.key} scope="col" className={`${cell} font-semibold ${columnClass(c)}`}>{c.label}</th>))}
            {onOpen && <th scope="col" className={pinned}><span className="sr-only">Open</span></th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key ?? row.id} className={`border-b border-slate-100 dark:border-slate-800 ${dim?.(row) ? "bg-slate-100 dark:bg-slate-800" : ""}`}>
              {columns.map((c) => (
                <td key={c.key} className={`${cell} align-top ${STRONG} ${columnClass(c)}`}>{c.render ? c.render(row, tight) : row[c.key] ?? "—"}</td>
              ))}
              {onOpen && (
                <td className={`${pinned} text-right align-top`}>
                  <Button size="sm" onClick={() => onOpen(row)} aria-label={openLabel(row)}>
                    Open
                  </Button>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
