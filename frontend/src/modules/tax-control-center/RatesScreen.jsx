import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Info, Plus } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  getEvidenceBundle, amendStagedRate, getStagedRateComparison, listComponents, listJurisdictions, listRateVersionsForKey,
  listSourceRevisions, listStagedRates, runRegression, runRetroPreview, stageRate, stagedRateAction,
} from "./taxRegistryService";
import { getRateHints } from "./launchService";
import { rateItem } from "./itemLabels";
import {
  CountryCell, CountryFlag, DECISION_REASON_MIN, DefinitionList, DetailModal, EvidenceExport, InlineError, LoadMore, MUTED, PANEL,
  ReasonModal, STRONG, ShowWithdrawn, WithdrawnNote, useWithdraw, TaxStatusBadge, TaxTable, ValidationList, apiEnum, countryName, countryOfJurisdiction,
  dateInWords, errorNode, formatDateTime, formatRate, formatShortDate, formatShortDateTime, humanize, personLabel, useApprovalVerdict, useCursorList,
  usePeopleNames, useReferenceList, useStepUp, useSuccessToast, useTaxPeople,
} from "./shared";
import {
  ACTION_HELP, BY, FIELD_HELP, GuideBar, GuidedField, GuideLayout, REJECT_START, STEP_CARDS, needsMyAction, plainError, useActions,
  useCountryChoice, useListTools, useOpenFromLink, versionDone, withHelp,
} from "./guide";
import { plainProblems } from "./plainText";
import { RegressionPanel } from "./RegressionPanel";
import { RetroPreviewPanel } from "./RetroScreens";

import { platformRolesOf } from "../../config/roles";
/* P3 Rates and change review: staged rates through validate, regression, submit, approve (or reject) and publish, with the
 * proposal shown beside the rate it replaces and any ACTIVE version its period overlaps. Approve and publish need MFA
 * step-up and a different person from the maker.
 * 24 Dec 2026: country / component / source / last-change columns and filters; plain rates ("20%"); a step line with the
 * next action made primary; field labels in checks; the Amend form picks sources of the row's country, owners as
 * "Name (email)", superseded versions of the same key, and shows dates in words. */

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
  { what: "Fill in the rate, dates, owner and legal source.", role: "maker" },
  { what: "Validate the rate.", role: "maker" },
  { what: "Run the regression: it shows which test invoices would change.", role: "maker" },
  { what: "Run the retroactive preview: this rate changes tax for past dates.", role: "either" },
  { what: "Submit it for approval.", role: "maker" },
  { what: "Review it, then approve or reject it with a reason.", role: "checker" },
  { what: "Publish it, with a reason.", role: "checker" },
  { what: "Nothing: it is live." },
];
function nextStepText(row) {
  if (row.status === "WITHDRAWN") return { what: "Nothing: it was withdrawn. Stage a new rate if needed." };
  return row.status === "REJECTED" ? { what: "Nothing: it was rejected. Stage a new rate if needed." } : null;
}
const DONE = versionDone("staged_rate", {
  adopt: () => `Adopted. Next: Validate. ${BY.maker}`, regression: () => "Regression finished. Its result is below, and the next step is at the bottom.",
  preview: () => `Preview finished. Its result is below. Next: Submit for approval. ${BY.maker}`,
  validate: (r) => (r?.status === "VALIDATED" ? `Validated. Next: Run regression. ${BY.maker}` : ["Checked. There are problems to fix: they are listed below.", { tone: "amber" }]),
});
/** "AU-10 · A New Tax System… · Primary legal instrument · captured 29 Dec 2026" (item 152). */
export const sourceOption = (s) => [sourceText(s, { rev: false }), s.source_tier && humanize(s.source_tier),
  s.evidence_status === "CAPTURED" ? `captured${s.retrieved_at ? ` ${formatShortDate(s.retrieved_at)}` : ""}` : "evidence not captured"].filter(Boolean).join(" · ");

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

function DateField({ id, label, value, onChange, required, help }) {
  const words = dateInWords(value);
  return (
    <GuidedField label={label} htmlFor={id} required={required} help={help}>
      <DateInput compact id={id} className={FORM_CONTROL_CLASS} value={value} onChange={onChange} required={required}
             aria-describedby={`${id}-words`} />
      <span id={`${id}-words`} className={`mt-1 block text-xs ${MUTED}`} data-testid="date-in-words">
        {words ? `${words} (year-month-day ${value})` : "Pick the date from the legal instrument."}
      </span>
    </GuidedField>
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
  // A retired source stays only when this rate already cites it.
  const sourceOptions = sources
    .filter((s) => !s.retirement || String(s.id) === String(form.source_revision_id))
    .filter((s) => !country || !s.country_code || s.country_code === country)
    .filter((s) => !emptySeed || (s.evidence_status === "CAPTURED" && s.redistribution_permission === "PERMITTED"))
    .map((s) => ({ value: s.id, label: sourceOption(s) }));

  // Item 241: what the chosen source says about place, date and page. The rate itself is always typed by the maker.
  const [hints, setHints] = useState(null);
  const chooseSource = async (e) => {
    const id = e?.target ? e.target.value : e;
    setForm((f) => ({ ...f, source_revision_id: id }));
    setHints(null);
    if (!id) return;
    try {
      const h = await getRateHints(id);
      setHints({ ...h, for: String(id) });
      setForm((f) => (String(f.source_revision_id) !== String(id) ? f : { ...f, component_id: f.component_id || (!existing && h.component_id) || "", valid_from: f.valid_from || h.valid_from || "" }));
    } catch { /* only help: the fields stay as they are */ }
  };
  useEffect(() => { if (!open) setHints(null); }, [open]);
  const said = hints && hints.for === String(form.source_revision_id) ? hints : null;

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
      setError(plainError(err, "Couldn't save the rate."));
    } finally {
      setBusy(false);
    }
  };

  const text = (key, label, props = {}) => (
    <GuidedField label={label} htmlFor={ids[key]} required={props.required} help={FIELD_HELP[key]}>
      <input autoComplete="off" id={ids[key]} className={FORM_CONTROL_CLASS} value={form[key]} onChange={set(key)} {...props} />
      {key === "rate_percent" && said && <p data-testid="rate-page" className={`mt-1 text-xs font-medium ${STRONG}`}>{said.place ? `See ${said.reference || said.title}, ${said.place}` : `See ${[said.reference, said.citation || said.title].filter(Boolean).join(", ")}`}. Type the rate as it is written there.</p>}
    </GuidedField>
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
        <GuidedField label="Component" htmlFor={ids.component_id} required={!existing} help={FIELD_HELP.component}>
          <Select id={ids.component_id} value={form.component_id} onChange={set("component_id")} placeholder="Choose…"
                  required={!existing} disabled={Boolean(existing)}
                  options={components.map((c) => ({ value: c.id, label: `${c.code} — ${c.name} (${c.jurisdiction_code} ${c.tax_type})` }))} />
        </GuidedField>
        {text("tax_code", "Tax code", { required: !existing, disabled: Boolean(existing), maxLength: 50 })}
        {text("product_scope", "Product scope", { disabled: Boolean(existing), maxLength: 100 })}
        <GuidedField label="Rate kind" htmlFor={ids.rate_kind} required help={FIELD_HELP.rate_kind}>
          <Select id={ids.rate_kind} value={form.rate_kind} onChange={set("rate_kind")} options={opts(KINDS)} placeholder="" disabled={Boolean(existing)} />
        </GuidedField>
        {text("rate_percent", "Rate %", { inputMode: "decimal", pattern: "^\\d{1,2}(\\.\\d{1,6})?$", title: "A percentage below 100, up to 6 decimals",
                                          required: emptySeed })}
        <GuidedField label="Legal source" htmlFor={ids.source_revision_id} required help={FIELD_HELP.legal_source} className="sm:col-span-2"
               hint={emptySeed ? "Only sources with captured evidence and permitted redistribution." : country ? `Sources for ${countryName(country)} only.` : undefined}>
          <Select id={ids.source_revision_id} value={form.source_revision_id} onChange={chooseSource}
                  placeholder="Choose a source…" required options={sourceOptions} />
          {said && (
            <p role="status" data-testid="rate-hints" className={`mt-1 text-xs ${MUTED}`}>
              {[said.jurisdiction && `Jurisdiction on the source: ${said.jurisdiction.name}`, said.valid_from && `date on the source: ${dateInWords(said.valid_from) || said.valid_from}`].filter(Boolean).join(", ")}
              {said.valid_from && String(form.valid_from) === said.valid_from ? " (filled in below; check it)" : ""}{said.date_note ? ` ${said.date_note}` : ""}
            </p>
          )}
        </GuidedField>
        <DateField id={ids.valid_from} help={FIELD_HELP.valid_from} label="Valid from (local legal date)" value={form.valid_from} onChange={set("valid_from")} />
        <DateField id={ids.valid_to} help={FIELD_HELP.valid_to} label="Valid to (exclusive)" value={form.valid_to} onChange={set("valid_to")} />
        {versions && versions.length > 0 ? (
          <GuidedField label="Supersedes version" htmlFor={ids.supersedes_rate_version_id} help={FIELD_HELP.supersedes}>
            <Select id={ids.supersedes_rate_version_id} value={form.supersedes_rate_version_id} onChange={set("supersedes_rate_version_id")}
                    placeholder={activeVersions.length ? "None (adds a period)" : "No active version to supersede"}
                    options={activeVersions.map((v) => ({
                      value: v.id, label: `#${v.id} · ${formatRate(v.rate_percent)} from ${dateInWords(v.valid_from) || v.valid_from}${v.valid_to ? ` to ${dateInWords(v.valid_to) || v.valid_to}` : ""}`,
                    }))} />
          </GuidedField>
        ) : versions ? (
          <p className={`self-end text-sm ${MUTED}`} data-testid="first-rate-for-key">First rate for this key.</p>
        ) : null}
        <GuidedField label="Owner" htmlFor={ids.owner} required help={FIELD_HELP.owner} hint="The person accountable for this rate.">
          <Select id={ids.owner} value={form.owner} onChange={set("owner")} placeholder="Choose…" options={ownerOptions} required />
        </GuidedField>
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

export function RateDetail({ staged, user, onChanged, onEdit, onFill, highlight = 0 }) {
  const [cmp, setCmp] = useState(null);
  const [regression, setRegression] = useState({ current: false, report: null });
  const [retro, setRetro] = useState({ ready: null, preview: null });
  const [runs, setRuns] = useState({ regression: 0, preview: 0 });
  const toast = useSuccessToast();
  const actions = useActions({ onDone: (r, key) => (key in runs ? setRuns((n) => ({ ...n, [key]: n[key] + 1 })) : onChanged()), done: DONE, toast });
  const { act, asking: reasonFor, setError } = actions;
  const stepUp = useStepUp();
  const nameOf = usePeopleNames();
  const verdict = useApprovalVerdict("staged_rate", staged, approveBlockedReason(user, staged));
  const onRegression = useCallback((current, report) => setRegression({ current, report }), []);
  const onRetro = useCallback((ready, preview) => setRetro({ ready, preview }), []);

  const load = () => getStagedRateComparison(staged.id).then(setCmp).catch((err) => setError(err?.message));
  // Reload after any change to the row (an Amend keeps the status but changes updated_at).
  useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [staged.id, staged.status, staged.updated_at]);

  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const canApprove = canApproveTaxRegistry(platformRolesOf(user));
  const s = staged.status;
  const publishReason = approveBlockedReason(user, staged);
  const step = currentStep(staged, regression.current, retro.ready);
  const stale = changedSinceValidation(staged);
  const next = nextStepText(staged) || NEXT[step];
  const withdraw = useWithdraw({ version: staged, kind: "staged_rate", item: rateItem(staged), editable: EDITABLE, canWrite, user, noun: "staged rate", actions,
    onWithdraw: (reason) => act("withdraw", () => stagedRateAction(staged.id, "withdraw", { reason }), reason) });
  const primary = (k) => (["edit", "validate", "regression", "preview", "submit", "approve", "publish"][step] === k ? "primary" : "secondary");
  const by = (id) => (id == null ? null : nameOf(id));
  const done = {
    0: { by: by(staged.created_by_user_id) || "the seed", at: staged.created_at }, 1: staged.validated_at && { at: staged.validated_at },
    2: regression.current && regression.report && { at: regression.report.generated_at }, 3: retro.preview && { at: retro.preview.created_at },
    4: staged.submitted_at && { by: by(staged.maker_user_id), at: staged.submitted_at }, 5: staged.approved_at && { by: by(staged.checker_user_id), at: staged.approved_at },
    6: staged.published_at && { by: by(staged.publisher_user_id), at: staged.published_at },
  };
  // The preview is a step only for a rate that changes the past.
  const skipped = step > 3 && !retro.preview ? [3] : [];
  const tax = staged.tax_type || cmp?.component?.tax_type || "";

  return (
    <GuideLayout footerTestId="rate-footer">
      <GuideBar cards={STEP_CARDS.rate} error={actions.error} testId="rate-actions" steps={STEPS} current={step} skipped={skipped} done={done} label="Steps for this rate" next={next} version={staged} user={user}
        ended={["REJECTED", "WITHDRAWN"].includes(s)} highlight={highlight} busyKey={actions.busy} actions={withHelp("rate", [
          { key: "edit", label: isEmptySeed(staged) ? "Enter the rate" : "Amend", variant: primary("edit"),
            hidden: !canWrite || !EDITABLE.includes(s), onClick: isEmptySeed(staged) ? onFill : onEdit },
          { key: "adopt", label: "Adopt AI proposal", hidden: !canWrite || staged.origin !== "AI_PROPOSAL" || staged.adopted_at,
            onClick: () => act("adopt", () => stagedRateAction(staged.id, "adopt")) },
          { key: "validate", label: "Validate", variant: primary("validate"), hidden: !canWrite || !EDITABLE.includes(s),
            onClick: () => act("validate", () => stagedRateAction(staged.id, "validate")) },
          { key: "regression", label: "Run regression", variant: primary("regression"), hidden: !canWrite || step !== 2,
            onClick: () => act("regression", () => runRegression("rate", staged.id)) },
          { key: "preview", label: "Run preview", variant: primary("preview"), hidden: !(canWrite || canApprove) || step !== 3,
            onClick: () => act("preview", () => runRetroPreview("rate", staged.id)) },
          { key: "submit", label: "Submit for approval", variant: primary("submit"), hidden: !canWrite || s !== "VALIDATED",
            onClick: () => actions.ask("submit") },
          { key: "approve", label: "Approve", variant: primary("approve"), hidden: !canApprove || s !== "IN_APPROVAL",
            reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading,
            onClick: () => actions.ask("approve") },
          { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL", onClick: () => actions.ask("reject", { text: REJECT_START, mustAdd: true }) },
          { key: "publish", label: "Publish", variant: primary("publish"), hidden: !canApprove || s !== "APPROVED", reason: publishReason,
            onClick: () => actions.ask("publish") },
          withdraw.action,
        ])} />
      <WithdrawnNote version={staged} />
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
          <ValidationList title="Errors" items={plainProblems(cmp.errors)} />
          <ValidationList title="Conflicts (escalate to the tax lead)" items={plainProblems(cmp.conflicts)} />
          <ValidationList title="Warnings" items={plainProblems(cmp.warnings)} tone="amber" />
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
        {...actions.dialog} help={["submit", "approve", "publish"].includes(reasonFor) ? { staff: true, action: reasonFor, type: "staged_rate", ids: [staged.id] } : null} item={rateItem(staged)} busy={false}
        minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
        title={REASON_TITLES[reasonFor] || "Submit for approval"}
        description={STEP_UP_ACTIONS.includes(reasonFor)
          ? `Check the rate, dates, source, evidence, regression run and retroactive preview on this page first. This needs MFA. ${ACTION_HELP.rate[reasonFor]}`
          : ACTION_HELP.rate[reasonFor]}
        submitLabel={{ reject: "Reject", approve: "Approve", publish: "Publish" }[reasonFor] || "Submit"}
        onCancel={actions.stopAsking}
        onSubmit={(reason) => { const action = reasonFor; actions.stopAsking();
          act(action, () => (STEP_UP_ACTIONS.includes(action)
            ? stepUp.run((body) => stagedRateAction(staged.id, action, { reason, ...body }))
            : stagedRateAction(staged.id, action, { reason })), reason); }}
      />
      {withdraw.modal}
      {s !== "WITHDRAWN" && <RegressionPanel kind="rate" id={staged.id} user={user} onStatus={onRegression} rate={staged.rate_percent} tax={tax}
                                         reloadKey={runs.regression} hideRun={step === 2} closed={["PUBLISHED", "REJECTED"].includes(s)} />}
      {!["PUBLISHED", "WITHDRAWN"].includes(s) && <RetroPreviewPanel kind="rate" id={staged.id} user={user} onStatus={onRetro} regression={regression.current ? regression.report : null}
                                                                       reloadKey={runs.preview} hideRun={step === 3} />}
      <EvidenceExport noun="rate" filename={`tax-evidence-rate-${staged.id}`}
                      fetchBundle={(format) => getEvidenceBundle("rate", staged.id, format)} />
      {stepUp.modal}
      {toast.element}
    </GuideLayout>
  );
}

const byCountryThenCode = (a, b) =>
  String(a.country_code || "~").localeCompare(String(b.country_code || "~"))
  || String(a.jurisdiction_code || "").localeCompare(String(b.jurisdiction_code || ""))
  || String(a.tax_code || "").localeCompare(String(b.tax_code || ""))
  || (a.id - b.id);

export default function RatesScreen({ user }) {
  const [country, setCountry] = useCountryChoice();
  const [taxCode, setTaxCode] = useState("");
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const list = useCursorList(({ cursor }) => listStagedRates({ country, taxCode,
    includeWithdrawn: showWithdrawn, cursor }), [country, taxCode, showWithdrawn], { all: true });
  const jurisdictions = useReferenceList(listJurisdictions, true);
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const [saves, setSaves] = useState(0);                     // goes up after a save: the next step's button is highlighted
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  useOpenFromLink(list.items, setOpen, (id) => getStagedRateComparison(id).then((c) => c.staged));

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

  const tools = useListTools({
    items: rows, noun: "staged rates", country, setCountry, countryCodes, countryOf: (r) => r.country_code,
    searchText: (r) => `#${r.id} ${r.country_name || countryName(r.country_code) || ""} ${r.jurisdiction_code || ""} ${r.component_code || ""} ${r.component_name || ""} ${r.tax_code} ${r.tax_code_name || ""} ${formatRate(r.rate_percent)} ${sourceText(r.source) || ""} ${humanize(r.origin)} ${lastChange(r)}`,
    needsMe: needsMyAction(user),
    extra: (
      <label className="min-w-0 text-sm lg:w-44">
        <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Tax code</span>
        <Select value={taxCode} onChange={setTaxCode} options={opts(codeOptions)} placeholder="All tax codes" aria-label="Filter by tax code" />
      </label>
    ),
    more: <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />,
  });

  const columns = [
    { key: "country", label: "Country", heading: true, sort: "text", sortValue: (r) => (r.country_code ? r.country_name || countryName(r.country_code) : null), render: (r) => (
      <CountryCell code={r.country_code} name={r.country_name}
                   sub={r.jurisdiction_code && r.jurisdiction_code !== r.country_code ? `${r.jurisdiction_name} (${r.jurisdiction_code})` : null} />
    ) },
    { key: "component", label: "Component", low: true, sort: "text", sortValue: (r) => r.component_code || `#${r.component_id}`, render: (r) => (
      <span className="block max-w-[9rem] break-words"><span className="whitespace-nowrap">{r.component_code || `#${r.component_id}`}</span>{r.component_name && <span className={`block text-xs ${MUTED}`}>{r.component_name}</span>}</span>
    ) },
    { key: "tax_code", label: "Tax code", heading: true, sort: "text", render: (r) => (
      <span className="block max-w-[8rem] break-words"><span className="font-semibold">{r.tax_code}</span>{r.tax_code_name && <span className={`block text-xs ${MUTED}`}>{r.tax_code_name}</span>}</span>
    ) },
    // Item 17: one short word in the table, the full text as a tooltip (and for screen readers).
    { key: "rate_percent", label: "Rate", heading: true, sort: "number", render: (r) => (r.rate_percent == null
      ? <span className="whitespace-nowrap font-medium text-amber-800 dark:text-amber-300" title={EMPTY_RATE}>Not set<span className="sr-only"> — needs a value</span></span>
      : <span className="whitespace-nowrap">{formatRate(r.rate_percent)}</span>) },
    { key: "valid_from", label: "Effective from", sort: "date", render: (r) => (r.valid_from ? dateInWords(r.valid_from) || r.valid_from : <span className={MUTED}>Not set</span>) },
    { key: "source", label: "Source", sort: "text", sortValue: (r) => sourceText(r.source, { rev: false }), render: (r) => (r.source
      ? <span className="line-clamp-2 max-w-[16rem] break-words" title={sourceText(r.source, { rev: false })}>{sourceText(r.source, { rev: false })}</span>
      : <span className={MUTED}>Not set</span>) },
    { key: "origin", label: "Origin", low: true, sort: "text", render: (r) => humanize(r.origin) },
    { key: "status", label: "Status", sort: "status", render: (r) => <TaxStatusBadge status={r.status} /> },
    // Item 17: who on one line (cut with a tooltip), when on the next ("24 Dec 2026, 10:00"): two lines at most.
    { key: "last_change", label: "Last change", sort: "date", sortValue: (r) => r.last_change?.at, render: (r) => {
      const who = r.last_change?.by || (r.origin === "SEED" ? "Seed (system)" : r.last_change ? "System" : "—");
      return (
        <span className="block max-w-[10.5rem] text-xs" title={lastChange(r)}>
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
        {canWrite && <Button variant="primary" size="sm" icon={Plus} className="max-sm:min-h-11" title="Starts a proposal for a new rate. Nothing goes live until a second person approves it."
                             onClick={() => setForm({ existing: null })}>Stage rate</Button>}
      </div>
      <InlineError message={list.error} />
      {tools.toolbar}
      <TaxTable caption="Staged rates" sortName="rates" columns={columns} rows={tools.rows} onOpen={setOpen} cards
                empty={list.loading ? "Loading…" : tools.active || taxCode ? "No staged rates match these filters." : "No staged rates."} />
      <LoadMore list={list} noun="staged rates" />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer" title={open && <RateTitle rate={open} />}
                   label={open ? rateLabel(open) : ""}
                   description={open ? `${open.country_code ? `${countryName(open.country_code)} (${open.country_code}) · ` : ""}${open.component_code ? `${open.component_code} · ` : ""}${open.tax_code} · ${formatRate(open.rate_percent)}` : ""}>
        {open && <RateDetail key={open.id} staged={open} user={user} onChanged={refreshOpen} highlight={saves}
                             onEdit={() => setForm({ existing: open })} onFill={() => setForm({ existing: open, fillEmpty: true })} />}
      </DetailModal>
      <RateFormModal open={Boolean(form)} existing={form?.existing} fillEmpty={Boolean(form?.fillEmpty)} user={user}
                     onClose={() => setForm(null)}
                     onDone={(saved) => { setForm(null); if (saved?.id) { setOpen(open ? { ...open, ...saved } : saved); setSaves((n) => n + 1); } list.reload(); }} />
    </section>
  );
}
