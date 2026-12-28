import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Info, Plus } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  getEvidenceBundle, amendStagedRate, getStagedRateComparison, listComponents, listJurisdictions, listRateVersionsForKey,
  listSourceRevisions, listStagedRates, stageRate, stagedRateAction,
} from "./taxRegistryService";
import {
  ActionBar, CountryCell, CountryFilter, CountryFlag, DECISION_REASON_MIN, DefinitionList, DetailModal, EvidenceExport, InlineError, LoadMore, MUTED, PANEL,
  ReasonModal, STRONG, ShowWithdrawn, WithdrawnNote, useWithdraw, StepLine, TaxStatusBadge, TaxTable, ValidationList, apiEnum, countryName, countryOfJurisdiction,
  dateInWords, errorNode, formatDateTime, formatRate, formatShortDateTime, humanize, personLabel, useApprovalVerdict, useCursorList,
  usePeopleNames, useReferenceList, useStepUp, useTaxPeople, withFieldLabels,
} from "./shared";
import { RegressionPanel } from "./RegressionPanel";
import { RetroPreviewPanel } from "./RetroScreens";

import { platformRolesOf } from "../../config/roles";
/* P3 Rates and change review: staged rates through validate, regression, submit, approve (or reject) and publish, with the
 * proposal shown beside the rate it replaces and any ACTIVE version its period overlaps. Approve and publish need MFA
 * step-up and a different person from the maker.
 * 24 Dec 2026: country / component / source / last-change columns and filters; plain rates ("20%"); a step line with the
 * next action made primary; field labels in checks; the Amend form picks sources of the row's country, owners as
 * "Name (email)", superseded versions of the same key, and shows dates in words. */

const STATUSES = ["PENDING_REVIEW", "VALIDATION_FAILED", "CONFLICT_ESCALATED", "VALIDATED", "IN_APPROVAL", "APPROVED",
                  "REJECTED", "PUBLISHED", "WITHDRAWN"];
const KINDS = ["STANDARD", "REDUCED", "SUPER_REDUCED", "PARKING", "ZERO_RATED"];
const TAX_CODES = ["STANDARD", "REDUCED", "SUPER_REDUCED", "PARKING", "ZERO", "ZERO_RATED", "EXEMPT"];
const EDITABLE = ["PENDING_REVIEW", "VALIDATION_FAILED", "CONFLICT_ESCALATED", "VALIDATED"];
const opts = (values) => values.map((v) => ({ value: v, label: humanize(v) }));
export const EMPTY_RATE = "Not set — needs a value";
export const EMPTY_SEED_TEXT =
  "This rate was left empty on purpose — enter it from an official source, then submit for a second person's approval.";
export const CHANGED_SINCE_VALIDATION = "Changed since last validation — click Validate";
export const STEPS = ["Fill in", "Validate", "Run regression", "Retroactive preview", "Submit for approval", "Approve", "Publish"];
const SEED_NOTE_SPLIT = "\n\nReviewer notes:\n";

const FIELDS = ["component_id", "tax_code", "product_scope", "rate_kind", "rate_percent", "valid_from", "valid_to",
                "source_revision_id", "owner", "supersedes_rate_version_id", "reviewer_notes"];

/** "UK-01 · VAT rates (rev 6)" for a source summary ({id, handoff_ref, title}). */
export function sourceText(src, { rev = true } = {}) {
  if (!src) return null;
  const head = [src.handoff_ref, src.title].filter(Boolean).join(" · ") || `Source #${src.id}`;
  return rev && src.id ? `${head} (rev ${src.id})` : head;
}

/** A seed row's note is kept read-only; what a reviewer adds follows SEED_NOTE_SPLIT. */
export function splitNotes(notes) {
  const text = notes || "";
  if (!text.startsWith("Seeded ")) return { seed: null, mine: text };
  const at = text.indexOf(SEED_NOTE_SPLIT);
  return at < 0 ? { seed: text, mine: "" } : { seed: text.slice(0, at), mine: text.slice(at + SEED_NOTE_SPLIT.length) };
}

/** A row whose rate the seed left empty (the cited page does not state it). */
export const isEmptySeed = (row) => row?.origin === "SEED" && (row.rate_percent === null || row.rate_percent === undefined);

/** Amended since the last validation: the old check results no longer apply. */
export const changedSinceValidation = (row) =>
  Boolean(row?.updated_at) && !row?.validated_at && EDITABLE.includes(row?.status) && row?.status !== "VALIDATED";

/**
 * Which of the 7 STEPS the row is on: 0 Fill in, 1 Validate, 2 Run regression, 3 Retroactive preview (only when the
 * rate changes tax for past dates), 4 Submit for approval, 5 Approve, 6 Publish; 7 once it is published (all done).
 * retroReady: false only when a retroactive preview is needed and not current (unknown counts as ready).
 */
export function currentStep(row, regressionCurrent, retroReady = true) {
  if (!row) return 0;
  if (row.status === "PUBLISHED") return 7;
  if (row.status === "APPROVED") return 6;
  if (row.status === "IN_APPROVAL") return 5;
  const missing = row.rate_percent == null || !row.valid_from || !row.owner || !row.source_revision_id;
  if (missing) return 0;
  if (row.status !== "VALIDATED") return 1;
  if (!regressionCurrent) return 2;
  return retroReady === false ? 3 : 4;
}

const NEXT = [
  { what: "Fill in the rate, dates, owner and legal source (Amend).", who: "A Tax Reviewer" },
  { what: "Validate the row.", who: "A Tax Reviewer" },
  { what: "Run the historical regression (Run regression, below).", who: "A Tax Reviewer or Tax Publisher" },
  { what: "Run the retroactive preview (below): this rate changes tax for past dates.", who: "A Tax Reviewer or Tax Publisher" },
  { what: "Submit it for approval.", who: "A Tax Reviewer" },
  { what: "Review it, then approve or reject it with a reason.", who: "A Tax Publisher who did not make it" },
  { what: "Publish it, with a reason.", who: "A Tax Publisher who did not make it" },
  { what: "Nothing: it is live.", who: null },
];
function nextStepText(row) {
  if (row.status === "WITHDRAWN") return { what: "Nothing: it was withdrawn. Stage a new rate if needed.", who: null };
  return row.status === "REJECTED" ? { what: "Nothing: it was rejected. Stage a new rate if needed.", who: null } : null;
}

const REASON_TITLES = { reject: "Reject this rate", approve: "Approve this rate", publish: "Publish this rate" };
const STEP_UP_ACTIONS = ["approve", "publish"];

/** The key's timeline: a published proposal shows once (as the proposal), not again as the version it became. */
export function timelineEntries(cmp, staged) {
  const own = cmp?.published_version_id ?? staged.published_rate_version_id ?? null;
  return [
    ...(cmp?.active_for_key || []).filter((v) => v.id !== own).map((v) => ({ ...v, label: `Version #${v.id}` })),
    { ...staged, label: own ? `Proposal #${staged.id}, published as version #${own}` : `Proposal #${staged.id}` },
  ];
}

/** "United Kingdom VAT · STANDARD 20%", its status and number (28 Dec 2026, item 64). */
export const rateLabel = (r) => `${r.component_code || countryName(r.country_code) || "Rate"} · ${r.tax_code} ${formatRate(r.rate_percent)} (staged rate #${r.id})`;
export function RateTitle({ rate }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {rate.country_code && <CountryFlag code={rate.country_code} />}
      <span>{rate.component_code || countryName(rate.country_code) || "Rate"} · {rate.tax_code} {formatRate(rate.rate_percent)}</span>
      <TaxStatusBadge status={rate.status} />
      <span className={`text-xs font-normal ${MUTED}`}>#{rate.id}</span>
    </span>
  );
}

function DateField({ id, label, value, onChange, required }) {
  const words = dateInWords(value);
  return (
    <Field label={label} htmlFor={id} required={required}>
      <DateInput compact id={id} className={FORM_CONTROL_CLASS} value={value} onChange={onChange} required={required}
             aria-describedby={`${id}-words`} />
      <span id={`${id}-words`} className={`mt-1 block text-xs ${MUTED}`} data-testid="date-in-words">
        {words ? `${words} (year-month-day ${value})` : "Pick the date from the legal instrument."}
      </span>
    </Field>
  );
}

export function RateFormModal({ open, onClose, onDone, existing, user, fillEmpty = false }) {
  const base = useId();
  const ids = Object.fromEntries(FIELDS.map((f) => [f, `${base}-${f}`]));
  const people = useTaxPeople();
  const me = personLabel(user && { first_name: user.first_name, last_name: user.last_name, email: user.email });
  const notes = splitNotes(existing?.reviewer_notes);
  const blank = { component_id: "", tax_code: "", product_scope: "GENERAL", rate_kind: "STANDARD", rate_percent: "",
                  valid_from: "", valid_to: "", source_revision_id: "", owner: me || "", supersedes_rate_version_id: "",
                  reviewer_notes: "" };
  const [form, setForm] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [versions, setVersions] = useState(null);           // null: not loaded (or no key yet)
  const components = useReferenceList(listComponents, open);
  const sources = useReferenceList(listSourceRevisions, open);
  const emptySeed = fillEmpty || isEmptySeed(existing);
  useEffect(() => {
    if (!open) return;
    setError(null);
    if (!existing) { setForm(blank); return; }
    const filled = Object.fromEntries(FIELDS.map((f) => [f, existing[f] ?? ""]));
    filled.reviewer_notes = notes.mine;                       // the seed note is shown read-only, not in the box
    filled.owner = existing.owner || me || "";
    // The seed's source does not state an empty rate: the reviewer must choose one (never a default).
    if (emptySeed) filled.source_revision_id = "";
    setForm(filled);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, existing, fillEmpty]);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e?.target ? e.target.value : e }));

  const component = components.find((c) => String(c.id) === String(form.component_id));
  const country = existing?.country_code || countryOfJurisdiction(existing?.jurisdiction_code || component?.jurisdiction_code) || null;
  // Sources of this country only; for an empty seed rate only sources with captured evidence and permitted redistribution.
  const sourceOptions = sources
    .filter((s) => !country || !s.country_code || s.country_code === country)
    .filter((s) => !emptySeed || (s.evidence_status === "CAPTURED" && s.redistribution_permission === "PERMITTED"))
    .map((s) => ({ value: s.id, label: sourceText(s, { rev: false }) + (s.evidence_status === "CAPTURED" ? "" : " (evidence not captured)") }));

  const keyComponent = form.component_id, keyCode = form.tax_code, keyScope = form.product_scope;
  useEffect(() => {
    if (!open || !keyComponent || !String(keyCode || "").trim()) { setVersions(null); return undefined; }
    let cancelled = false;
    listRateVersionsForKey({ componentId: keyComponent, taxCode: keyCode, productScope: keyScope })
      .then((r) => { if (!cancelled) setVersions(r?.items || []); })
      .catch(() => { if (!cancelled) setVersions(null); });
    return () => { cancelled = true; };
  }, [open, keyComponent, keyCode, keyScope]);

  const ownerOptions = useMemo(() => {
    const labels = (people || []).filter((p) => p.active !== false).map((p) => personLabel(p));
    if (me) labels.unshift(me);
    if (form.owner) labels.push(form.owner);
    return [...new Set(labels.filter(Boolean))].map((l) => ({ value: l, label: l }));
  }, [people, me, form.owner]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    const body = {};
    for (const f of FIELDS) {
      let v = form[f];
      if (f === "reviewer_notes") {
        const mine = String(v || "").trim();
        if (!mine) continue;                                    // nothing typed: the stored note stays as it is
        v = notes.seed ? `${notes.seed}${SEED_NOTE_SPLIT}${mine}` : mine;
      }
      if (v === "" || v == null) continue;
      body[f] = ["component_id", "source_revision_id", "supersedes_rate_version_id"].includes(f) ? Number(v)
        : f === "rate_kind" ? apiEnum(v) : v;
    }
    if (existing) for (const f of ["component_id", "tax_code", "product_scope", "rate_kind"]) delete body[f];
    try {
      const saved = existing ? await amendStagedRate(existing.id, body) : await stageRate(body);
      onDone(saved);
    } catch (err) {
      setError(err?.message || "Couldn't save the rate.");
    } finally {
      setBusy(false);
    }
  };

  const text = (key, label, props = {}) => (
    <Field label={label} htmlFor={ids[key]} required={props.required}>
      <input id={ids[key]} className={FORM_CONTROL_CLASS} value={form[key]} onChange={set(key)} {...props} />
    </Field>
  );
  const keyLine = existing
    ? `${countryName(country) || existing.jurisdiction_name || ""} (${country || existing.jurisdiction_code || "?"}) · ${existing.component_code || `component #${existing.component_id}`} · ${existing.tax_code}`
    : null;
  const activeVersions = (versions || []).filter((v) => v.status === "ACTIVE");

  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} size="lg" icon={Plus}
               title={existing ? (fillEmpty ? `Enter the rate for #${existing.id}` : `Amend staged rate #${existing.id}`) : "Stage a rate"}
               submitLabel={existing ? "Save changes" : "Stage rate"}
               description="Take the rate and its dates from the cited legal source. Saving resets review: validate it again.">
      {keyLine && <p className={`mb-3 text-sm font-semibold ${STRONG}`} data-testid="rate-form-key">{keyLine}</p>}
      <FormGrid>
        <Field label="Component" htmlFor={ids.component_id} required={!existing}>
          <Select id={ids.component_id} value={form.component_id} onChange={set("component_id")} placeholder="Choose…"
                  required={!existing} disabled={Boolean(existing)}
                  options={components.map((c) => ({ value: c.id, label: `${c.code} — ${c.name} (${c.jurisdiction_code} ${c.tax_type})` }))} />
        </Field>
        {text("tax_code", "Tax code", { required: !existing, disabled: Boolean(existing), maxLength: 50 })}
        {text("product_scope", "Product scope", { disabled: Boolean(existing), maxLength: 100 })}
        <Field label="Rate kind" htmlFor={ids.rate_kind} required>
          <Select id={ids.rate_kind} value={form.rate_kind} onChange={set("rate_kind")} options={opts(KINDS)} placeholder="" disabled={Boolean(existing)} />
        </Field>
        {text("rate_percent", "Rate %", { inputMode: "decimal", pattern: "^\\d{1,2}(\\.\\d{1,6})?$", title: "A percentage below 100, up to 6 decimals",
                                          required: emptySeed })}
        <Field label="Legal source" htmlFor={ids.source_revision_id} required
               hint={emptySeed ? "Only sources with captured evidence and permitted redistribution." : country ? `Sources for ${countryName(country)} only.` : undefined}>
          <Select id={ids.source_revision_id} value={form.source_revision_id} onChange={set("source_revision_id")}
                  placeholder="Choose a source…" required options={sourceOptions} />
        </Field>
        <DateField id={ids.valid_from} label="Valid from (local legal date)" value={form.valid_from} onChange={set("valid_from")} />
        <DateField id={ids.valid_to} label="Valid to (exclusive)" value={form.valid_to} onChange={set("valid_to")} />
        {versions && versions.length > 0 ? (
          <Field label="Supersedes version" htmlFor={ids.supersedes_rate_version_id}>
            <Select id={ids.supersedes_rate_version_id} value={form.supersedes_rate_version_id} onChange={set("supersedes_rate_version_id")}
                    placeholder={activeVersions.length ? "None (adds a period)" : "No active version to supersede"}
                    options={activeVersions.map((v) => ({
                      value: v.id, label: `#${v.id} · ${formatRate(v.rate_percent)} from ${dateInWords(v.valid_from) || v.valid_from}${v.valid_to ? ` to ${dateInWords(v.valid_to) || v.valid_to}` : ""}`,
                    }))} />
          </Field>
        ) : versions ? (
          <p className={`self-end text-sm ${MUTED}`} data-testid="first-rate-for-key">First rate for this key.</p>
        ) : null}
        <Field label="Owner" htmlFor={ids.owner} required>
          <Select id={ids.owner} value={form.owner} onChange={set("owner")} placeholder="Choose…" options={ownerOptions} required />
        </Field>
      </FormGrid>
      {notes.seed && (
        <div className="mt-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800" data-testid="seed-note">
          <p className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Seed note</p>
          <p className={STRONG}>{notes.seed}</p>
        </div>
      )}
      {text("reviewer_notes", "Reviewer notes")}
    </FormModal>
  );
}

function SourceLink({ source }) {
  return (
    <Link to={`/super-admin/tax/sources?source=${source.id}`} className="text-blue-700 underline hover:text-blue-800 dark:text-blue-300">
      {sourceText(source)}
    </Link>
  );
}

function RateCard({ title, rate, note }) {
  const source = rate?.source;
  return (
    <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <p className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>{title}</p>
      {rate ? (
        <DefinitionList rows={[
          ["Rate", formatRate(rate.rate_percent)], ["Kind", humanize(rate.rate_kind)],
          ["Valid from", rate.valid_from ? dateInWords(rate.valid_from) || rate.valid_from : "Not set"],
          ["Valid to", rate.valid_to ? dateInWords(rate.valid_to) || rate.valid_to : "Open-ended"],
          ["Status", <TaxStatusBadge key="s" status={rate.status} />],
          ["Source", source?.title ? <SourceLink key="src" source={source} />
            : source?.citation ? `${source.authority || ""} — ${source.citation}` : "Not set"],
        ]} />
      ) : (
        <p className={`mt-2 text-sm ${MUTED}`}>{note}</p>
      )}
    </div>
  );
}

/** "This is the active rate — version #1, published 24 Dec 2026, 10:00 by Chen Publisher (chen@…)" (24 Dec 2026). */
export function activeRateText(pv) {
  if (!pv) return null;
  const when = pv.published_at ? ` ${formatShortDateTime(pv.published_at)}` : "";
  const by = pv.published_by_label ? ` by ${pv.published_by_label}` : "";
  return `This is the active rate — version #${pv.id}, published${when}${by}`;
}

function PublishedCard({ pv, replaced }) {
  return (
    <div className="rounded-xl border border-green-200 bg-green-50/60 p-3 dark:border-green-500/30 dark:bg-green-500/10" data-testid="published-card">
      <p className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Current</p>
      <p className="mt-2 text-sm font-medium text-green-900 dark:text-green-100">{activeRateText(pv)}</p>
      {pv.status && pv.status !== "ACTIVE" && <p className="mt-1"><TaxStatusBadge status={pv.status} /></p>}
      {replaced && (
        <p className={`mt-2 text-xs ${MUTED}`}>
          It replaced version #{replaced.id} ({formatRate(replaced.rate_percent)} from {dateInWords(replaced.valid_from) || replaced.valid_from}).
        </p>
      )}
    </div>
  );
}

/** "Mara Maker (mara@…) · 24 Dec 2026, 10:00", "Seed (system)" for a row nobody has touched. */
export function lastChange(row) {
  const c = row.last_change;
  if (!c) return row.origin === "SEED" ? "Seed (system)" : "—";
  return `${c.by || (row.origin === "SEED" ? "Seed (system)" : "System")}${c.at ? ` · ${formatDateTime(c.at)}` : ""}`;
}

export function RateDetail({ staged, user, onChanged, onEdit, onFill }) {
  const [cmp, setCmp] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [reasonFor, setReasonFor] = useState(null);
  const [regressionCurrent, setRegressionCurrent] = useState(false);
  const [retroReady, setRetroReady] = useState(null);
  const stepUp = useStepUp();
  const nameOf = usePeopleNames();
  const verdict = useApprovalVerdict("staged_rate", staged, approveBlockedReason(user, staged));
  const onRegression = useCallback((current) => setRegressionCurrent(current), []);
  const onRetro = useCallback((ready) => setRetroReady(ready), []);

  const load = () => getStagedRateComparison(staged.id).then(setCmp).catch((err) => setError(err?.message));
  // Reload after any change to the row (an Amend keeps the status but changes updated_at).
  useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [staged.id, staged.status, staged.updated_at]);

  const act = async (key, fn) => {
    setBusy(key);
    setError(null);
    try {
      const result = await fn();
      if (result) onChanged();
    } catch (err) {
      setError(err?.message || "The action failed.");
    } finally {
      setBusy(null);
    }
  };
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const canApprove = canApproveTaxRegistry(platformRolesOf(user));
  const s = staged.status;
  const publishReason = approveBlockedReason(user, staged);
  const step = currentStep(staged, regressionCurrent, retroReady);
  const stale = changedSinceValidation(staged);
  const next = nextStepText(staged) || NEXT[step];
  const withdraw = useWithdraw({ version: staged, editable: EDITABLE, canWrite, user, noun: "staged rate",
    onWithdraw: (reason) => act("withdraw", () => stagedRateAction(staged.id, "withdraw", { reason })) });
  const primary = (k) => (["edit", "validate", null, null, "submit", "approve", "publish"][step] === k ? "primary" : "secondary");

  return (
    <>
      <InlineError message={error} />
      <WithdrawnNote version={staged} />
      <div className="sticky top-0 z-10 -mx-1 space-y-3 bg-white px-1 pb-3 dark:bg-slate-900" data-testid="rate-actions">
        {!["REJECTED", "WITHDRAWN"].includes(s) && <StepLine steps={STEPS} current={step} label="Steps for this rate" />}
        {next && (
          <p className={`text-sm ${STRONG}`} data-testid="next-step">
            <span className="font-semibold">Next:</span> {next.what}{next.who ? ` ${next.who} can do this.` : ""}
          </p>
        )}
        <ActionBar busyKey={busy} actions={[
          { key: "edit", label: isEmptySeed(staged) ? "Enter the rate" : "Amend", variant: primary("edit"),
            hidden: !canWrite || !EDITABLE.includes(s), onClick: isEmptySeed(staged) ? onFill : onEdit },
          { key: "adopt", label: "Adopt AI proposal", hidden: !canWrite || staged.origin !== "AI_PROPOSAL" || staged.adopted_at,
            onClick: () => act("adopt", () => stagedRateAction(staged.id, "adopt")) },
          { key: "validate", label: "Validate", variant: primary("validate"), hidden: !canWrite || !EDITABLE.includes(s),
            onClick: () => act("validate", () => stagedRateAction(staged.id, "validate")) },
          { key: "submit", label: "Submit for approval", variant: primary("submit"), hidden: !canWrite || s !== "VALIDATED",
            onClick: () => setReasonFor("submit") },
          { key: "approve", label: "Approve", variant: primary("approve"), hidden: !canApprove || s !== "IN_APPROVAL",
            reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading,
            onClick: () => setReasonFor("approve") },
          { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL", onClick: () => setReasonFor("reject") },
          { key: "publish", label: "Publish", variant: primary("publish"), hidden: !canApprove || s !== "APPROVED", reason: publishReason,
            onClick: () => setReasonFor("publish") },
          withdraw.action,
        ]} />
      </div>
      {isEmptySeed(staged) && (
        <div role="note" className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="empty-seed">
          <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>{EMPTY_SEED_TEXT}</span>
        </div>
      )}
      <DefinitionList rows={[
        ["Country", <CountryCell key="c" code={staged.country_code} name={staged.country_name}
                                 sub={staged.jurisdiction_code && staged.jurisdiction_code !== staged.country_code ? `${staged.jurisdiction_name} (${staged.jurisdiction_code})` : null} />],
        ["Component", staged.component_code ? `${staged.component_code} — ${staged.component_name}` : `#${staged.component_id}`],
        ["Tax code", `${staged.tax_code}${staged.tax_code_name ? ` — ${staged.tax_code_name}` : ""} · scope ${staged.product_scope}`],
        ["Rate", formatRate(staged.rate_percent)],
        ["Effective from", staged.valid_from ? dateInWords(staged.valid_from) || staged.valid_from : "Not set"],
        ["Source", staged.source ? <SourceLink key="s" source={staged.source} /> : "Not set"],
        ["Origin", humanize(staged.origin)],
        ["Status", <TaxStatusBadge key="st" status={s} />],
        ["Owner", staged.owner || "Not set"],
        ["Last change by", lastChange(staged)],
      ]} />
      <div className="grid gap-3 md:grid-cols-2" aria-label="Old and new side by side">
        {s === "PUBLISHED" && cmp?.published_version ? (
          <PublishedCard pv={cmp.published_version} replaced={cmp.superseded} />
        ) : (
          <RateCard title="Current (replaced or overlapped)"
                    rate={cmp?.superseded || cmp?.overlapping_active?.[0]}
                    note={cmp ? "No ACTIVE rate for this key yet: this would be the first." : "Loading…"} />
        )}
        <RateCard title="Proposed" rate={{ ...staged, status: s }} />
      </div>
      {stale ? (
        <p role="status" className="rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm font-medium text-blue-900" data-testid="changed-since-validation">
          {CHANGED_SINCE_VALIDATION}
        </p>
      ) : cmp && (
        <>
          <ValidationList title="Errors" items={(cmp.errors || []).map(withFieldLabels)} />
          <ValidationList title="Conflicts (escalate to the tax lead)" items={(cmp.conflicts || []).map(withFieldLabels)} />
          <ValidationList title="Warnings" items={(cmp.warnings || []).map(withFieldLabels)} tone="amber" />
        </>
      )}
      {cmp?.active_for_key?.length > 0 && (
        <div>
          <p className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Timeline for this key</p>
          <ol className="mt-1 space-y-1 text-sm">
            {timelineEntries(cmp, staged)
              .sort((a, b) => String(a.valid_from).localeCompare(String(b.valid_from)))
              .map((v) => (
                <li key={v.label} className={STRONG}>
                  <strong>{v.valid_from ? dateInWords(v.valid_from) || v.valid_from : "no start date"}</strong> → {v.valid_to ? dateInWords(v.valid_to) || v.valid_to : "open"}: {formatRate(v.rate_percent)} ({v.label})
                </li>
              ))}
          </ol>
        </div>
      )}
      <DefinitionList rows={[
        ["Drafted", `${formatDateTime(staged.created_at)}${staged.created_by_user_id ? ` · ${nameOf(staged.created_by_user_id)}` : " · seed"}`],
        ["Validated", staged.validated_at ? formatDateTime(staged.validated_at) : "Not yet"],
        staged.escalated_at && ["Escalated", `${formatDateTime(staged.escalated_at)}: ${staged.escalation_reason}`],
        staged.adopted_at && ["Adopted (AI proposal)", `${formatDateTime(staged.adopted_at)} · ${nameOf(staged.adopted_by_user_id)}`],
        staged.published_rate_version_id && ["Published as version", `#${staged.published_rate_version_id}`],
        ["Reviewer notes", staged.reviewer_notes || "None"],
      ]} />
      <ReasonModal
        open={Boolean(reasonFor)} busy={busy === reasonFor} error={null}
        minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
        title={REASON_TITLES[reasonFor] || "Submit for approval"}
        description={STEP_UP_ACTIONS.includes(reasonFor)
          ? "Check the rate, dates, source, evidence, regression run and retroactive preview on this page first. This needs MFA."
          : undefined}
        submitLabel={{ reject: "Reject", approve: "Approve", publish: "Publish" }[reasonFor] || "Submit"}
        onCancel={() => setReasonFor(null)}
        onSubmit={(reason) => { const action = reasonFor; setReasonFor(null);
          act(action, () => (STEP_UP_ACTIONS.includes(action)
            ? stepUp.run((body) => stagedRateAction(staged.id, action, { reason, ...body }))
            : stagedRateAction(staged.id, action, { reason }))); }}
      />
      {withdraw.modal}
      {s !== "WITHDRAWN" && <RegressionPanel kind="rate" id={staged.id} user={user} onStatus={onRegression} />}
      {!["PUBLISHED", "WITHDRAWN"].includes(s) && <RetroPreviewPanel kind="rate" id={staged.id} user={user} onStatus={onRetro} />}
      <EvidenceExport noun="rate" filename={`tax-evidence-rate-${staged.id}`}
                      fetchBundle={(format) => getEvidenceBundle("rate", staged.id, format)} />
      {stepUp.modal}
    </>
  );
}

const byCountryThenCode = (a, b) =>
  String(a.country_code || "~").localeCompare(String(b.country_code || "~"))
  || String(a.jurisdiction_code || "").localeCompare(String(b.jurisdiction_code || ""))
  || String(a.tax_code || "").localeCompare(String(b.tax_code || ""))
  || (a.id - b.id);

export default function RatesScreen({ user }) {
  const [status, setStatus] = useState("");
  const [country, setCountry] = useState("");
  const [taxCode, setTaxCode] = useState("");
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const list = useCursorList(({ cursor }) => listStagedRates({ status: apiEnum(status) || undefined, country, taxCode,
    includeWithdrawn: showWithdrawn, cursor }), [status, country, taxCode, showWithdrawn]);
  const jurisdictions = useReferenceList(listJurisdictions, true);
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const baseId = useId();

  const refreshOpen = async () => {
    list.reload();
    if (!open) return;
    try {
      const cmp = await getStagedRateComparison(open.id);
      setOpen(cmp.staged);
    } catch { setOpen(null); }
  };

  const rows = useMemo(() => [...list.items].sort(byCountryThenCode)
    .map((r) => ({ ...r, title: `${r.country_code || r.jurisdiction_code || ""} ${r.tax_code} #${r.id}`.trim() })), [list.items]);
  const countryCodes = [...jurisdictions.map((j) => j.country_code || countryOfJurisdiction(j.code)), ...list.items.map((r) => r.country_code), country];
  const codeOptions = [...new Set([...TAX_CODES, ...list.items.map((r) => r.tax_code), taxCode].filter(Boolean))];

  const columns = [
    { key: "country", label: "Country", render: (r) => (
      <CountryCell code={r.country_code} name={r.country_name}
                   sub={r.jurisdiction_code && r.jurisdiction_code !== r.country_code ? `${r.jurisdiction_name} (${r.jurisdiction_code})` : null} />
    ) },
    { key: "component", label: "Component", render: (r) => (
      <span className="whitespace-nowrap">{r.component_code || `#${r.component_id}`}{r.component_name && <span className={`block text-xs ${MUTED}`}>{r.component_name}</span>}</span>
    ) },
    { key: "tax_code", label: "Tax code", render: (r) => (
      <span className="whitespace-nowrap"><span className="font-semibold">{r.tax_code}</span>{r.tax_code_name && <span className={`block text-xs ${MUTED}`}>{r.tax_code_name}</span>}</span>
    ) },
    // Item 17: one short word in the table, the full text as a tooltip (and for screen readers).
    { key: "rate_percent", label: "Rate", render: (r) => (r.rate_percent == null
      ? <span className="whitespace-nowrap font-medium text-amber-800 dark:text-amber-300" title={EMPTY_RATE}>Not set<span className="sr-only"> — needs a value</span></span>
      : <span className="whitespace-nowrap">{formatRate(r.rate_percent)}</span>) },
    { key: "valid_from", label: "Effective from", render: (r) => (r.valid_from ? dateInWords(r.valid_from) || r.valid_from : <span className={MUTED}>Not set</span>) },
    { key: "source", label: "Source", render: (r) => (r.source
      ? <span className="block max-w-[16rem] truncate" title={sourceText(r.source, { rev: false })}>{sourceText(r.source, { rev: false })}</span>
      : <span className={MUTED}>Not set</span>) },
    { key: "origin", label: "Origin", render: (r) => humanize(r.origin) },
    { key: "status", label: "Status", render: (r) => <TaxStatusBadge status={r.status} /> },
    // Item 17: who on one line (cut with a tooltip), when on the next ("24 Dec 2026, 10:00"): two lines at most.
    { key: "last_change", label: "Last change by", render: (r) => {
      const who = r.last_change?.by || (r.origin === "SEED" ? "Seed (system)" : r.last_change ? "System" : "—");
      return (
        <span className="block max-w-[14rem] text-xs" title={lastChange(r)}>
          <span className="block truncate">{who}</span>
          {r.last_change?.at && <span className={`block whitespace-nowrap ${MUTED}`}>{formatShortDateTime(r.last_change.at)}</span>}
        </span>
      );
    } },
  ];

  return (
    <section className={PANEL} aria-labelledby="rates-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="rates-title" className={`text-lg font-bold ${STRONG}`}>Rates and change review</h2>
          <p className={`text-sm ${MUTED}`}>A staged rate is never live until it is approved by a second person and published.</p>
        </div>
        <div className="flex flex-wrap items-end gap-2">
          <CountryFilter id={`${baseId}-country`} value={country} onChange={setCountry} codes={countryCodes} />
          <label className="w-44 text-sm">
            <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Tax code</span>
            <Select value={taxCode} onChange={setTaxCode} options={opts(codeOptions)} placeholder="All tax codes" aria-label="Filter by tax code" />
          </label>
          <label className="w-48 text-sm">
            <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Status</span>
            <Select value={status} onChange={setStatus} options={opts(STATUSES)} placeholder="All statuses" aria-label="Filter by status" />
          </label>
          <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />
          {canWrite && <Button variant="primary" size="sm" icon={Plus} onClick={() => setForm({ existing: null })}>Stage rate</Button>}
        </div>
      </div>
      <InlineError message={list.error} />
      <TaxTable caption="Staged rates" columns={columns} rows={rows} onOpen={setOpen}
                empty={country || taxCode || status ? "No staged rates match these filters." : "No staged rates."} />
      <LoadMore list={list} noun="staged rates" />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer" title={open && <RateTitle rate={open} />}
                   label={open ? rateLabel(open) : ""}
                   description={open ? `${open.country_code ? `${countryName(open.country_code)} (${open.country_code}) · ` : ""}${open.component_code ? `${open.component_code} · ` : ""}${open.tax_code} · ${formatRate(open.rate_percent)}` : ""}>
        {open && <RateDetail staged={open} user={user} onChanged={refreshOpen}
                             onEdit={() => setForm({ existing: open })} onFill={() => setForm({ existing: open, fillEmpty: true })} />}
      </DetailModal>
      <RateFormModal open={Boolean(form)} existing={form?.existing} fillEmpty={Boolean(form?.fillEmpty)} user={user}
                     onClose={() => setForm(null)}
                     onDone={(saved) => { setForm(null); if (open) setOpen({ ...open, ...saved }); list.reload(); }} />
    </section>
  );
}
