import { useEffect, useId, useMemo, useState } from "react";
import { AlertTriangle, Plus } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  GATES, GATE_STATUSES, MODES, SUPPLY_LABELS, TRANSACTION_CLASSES, TRANSACTION_CLASS_LABELS, copiedGates, emptyGates, listClassLabel, listModeLabel, evidenceProblem, gateCount, gateTextProblem, gateExample, gateProblems,
  mandatoryGates, shortClassLabel,
} from "./gates";
import MarketPauseCard from "./MarketPauseCard";
import { CodeHash } from "./RulePackDetail";
import { CancelSchedule, PublishModal, ScheduleInfo } from "./ScheduleControls";
import { RollbackControls } from "./RollbackControls";
import {
  amendAvailability, availabilityAction, draftAvailability, getClassSupport, getEvidenceBundle, listJurisdictions,
  listMarketAvailability, listTaxTypes,
} from "./taxRegistryService";
import {
  CountryFlag, DefinitionList, DetailModal, EvidenceExport, InlineError, LoadMore, MUTED, PANEL, DECISION_REASON_MIN, ReasonModal, STRONG, TaxStatusBadge,
  TaxTable, ValidationList, VersionTimeline, apiEnum, countryName, humanize, statusText, useApprovalVerdict, useCursorList, usePeopleNames, useReferenceList,
  HideClosed, WithdrawnNote, useStepUp, useSuccessToast, useWithdraw, errorNode, CountryCell, countryOfJurisdiction } from "./shared";
import {
  ACTION_HELP, FIELD_HELP, GuideBar, GuidedField, GuideLayout, LAST_CHANGE, REJECT_START, STEP_CARDS, needsMyAction, plainError,
  useActions, useCountryChoice, useListTools, useOpenFromLink, versionDone, withHelp,
} from "./guide";
import { plainProblems } from "./plainText";
import { DraftAllModal, FillButton, FilledFrom, useGateFill } from "./GateFill";
import { InsertReference, ownReference, useGateReferences } from "./gateReferences";
import { marketItem } from "./itemLabels";
import { MarketDuties, MarketPartWarning } from "./separation";
import { MarketBatch, marketGroups } from "./MarketBatch";

import { platformRolesOf } from "../../config/roles";
/* P6 Market availability: jurisdiction × tax type × transaction class -> the
 * mode the platform supports, with launch gates 01–07 and their evidence.
 * The G1 rule (gate 05 must PASS for a provider market) and the other gate
 * rules are shown as the user edits; the backend validates them. */

const EDITABLE = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED"];
export const STEPS = ["Fill in the gates", "Validate", "Submit for approval", "Approve", "Publish"];
/** Which of the STEPS a version is on; 5 once it was published. */
export function currentStep(v) {
  if (["ACTIVE", "SUPERSEDED", "ROLLED_BACK", "SCHEDULED"].includes(v.status)) return 5;
  if (v.status === "APPROVED") return 4;
  if (v.status === "IN_APPROVAL") return 3;
  if (v.status === "VALIDATED") return 2;
  return v.status === "VALIDATION_FAILED" ? 0 : 1;
}
const NEXT = [
  { what: "Correct what the check below lists, with Amend. Then validate again.", role: "maker" },
  { what: "Validate it. Use Amend first if a gate has no evidence yet.", role: "maker" },
  { what: "Submit it for approval, with a reason.", role: "maker" },
  { what: "Check the gates and their evidence, then approve or reject it with a reason.", role: "checker" },
  { what: "Publish it, now or at a later time, with a reason.", role: "checker" },
];
const AFTER = {
  ACTIVE: "Nothing: it is live.", SCHEDULED: "Nothing: it goes live by itself at the scheduled time.", SUPERSEDED: "Nothing: a newer version replaced it.",
  ROLLED_BACK: "Nothing: it was rolled back.", REJECTED: "Nothing: it was rejected. Draft a corrected copy if it is still needed.",
  WITHDRAWN: "Nothing: it was withdrawn. Draft a new version if needed.",
};
const VERSION_DONE = versionDone("market_availability");
const DONE = (key, result) => (key === "gate07" ? "Gate 07 is filled in and marked passed. Next: Validate." : VERSION_DONE(key, result));
const opts = (values) => values.map((v) => ({ value: v, label: humanize(v) }));

/** 28 Dec 2026, item 48: the tenant wizard's plain name, with the stored code small beside it. */
/** "GB VAT · Digital services to businesses (#1)": what is open, not only its number (28 Dec 2026, item 64). */
export const availabilityLabel = (v) => `${v.jurisdiction_code} ${v.tax_type} · ${shortClassLabel(v.transaction_class)} (#${v.id})`;
export function AvailabilityTitle({ version }) {
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <CountryFlag code={countryOfJurisdiction(version.jurisdiction_code)} />
      <span>{availabilityLabel(version)}</span>
      <TaxStatusBadge status={version.status} />
    </span>
  );
}

export function ClassLabel({ value }) {
  return (
    <span>
      {TRANSACTION_CLASS_LABELS[value] || humanize(value)} <span className={`whitespace-nowrap text-xs ${MUTED}`}>{value}</span>
    </span>
  );
}

/** Under the class in the form: the active rule pack that covers it, and a warning when no published tax code fits it. */
function ClassSupport({ jurisdictionId, taxTypeId, value }) {
  const [state, setState] = useState(null);
  useEffect(() => {
    setState(null);
    if (!jurisdictionId || !taxTypeId || !value) return undefined;
    let cancelled = false;
    getClassSupport({ jurisdictionId: Number(jurisdictionId), taxTypeId: Number(taxTypeId), transactionClass: apiEnum(value) })
      .then((data) => { if (!cancelled) setState({ data }); })
      .catch(() => { if (!cancelled) setState({ failed: true }); });
    return () => { cancelled = true; };
  }, [jurisdictionId, taxTypeId, value]);
  const packs = state?.data?.rule_packs || [];
  const supply = SUPPLY_LABELS[value.split("_")[1]];
  return (
    <div className="mt-1.5 space-y-1 text-xs" aria-live="polite" data-testid="class-support">
      <p className={MUTED}>{value}</p>
      {!jurisdictionId || !taxTypeId ? <p className={MUTED}>Choose the jurisdiction and tax type to see which rule pack covers this class.</p>
        : !state ? <p className={MUTED}>Checking the rule packs…</p>
          : state.failed ? <p className={MUTED}>Couldn&apos;t check the rule packs and tax codes for this class.</p>
            : (
              <>
                <p className={STRONG}>
                  {packs.length ? `Rule pack: ${packs.map((p) => `${p.code} v${p.version} (Active)`).join(", ")} covers this class`
                    : "No active rule pack covers this class"}
                </p>
                {!state.data.has_published_code && (
                  <p className="flex items-start gap-1.5 font-medium text-amber-900 dark:text-amber-200" data-testid="no-tax-code">
                    <AlertTriangle size={14} className="mt-px shrink-0" aria-hidden="true" />
                    <span>No published tax code for {supply} yet; tenants won&apos;t be able to map products.</span>
                  </p>
                )}
              </>
            )}
    </div>
  );
}

function useAllJurisdictions(open) {
  const [items, setItems] = useState([]);
  useEffect(() => {
    if (!open || items.length) return;
    let cancelled = false;
    (async () => {
      let cursor;
      const all = [];
      for (let i = 0; i < 25; i += 1) {
        const data = await listJurisdictions({ cursor });
        all.push(...(data?.items || []));
        if (!data?.next_cursor) break;
        cursor = data.next_cursor;
      }
      if (!cancelled) setItems(all);
    })().catch(() => {});
    return () => { cancelled = true; };
  }, [open, items.length]);
  return items;
}

export function GateEditor({ mode, gates, onChange, existing = null, country, fill = null }) {
  const problems = gateProblems(mode, gates);
  const required = mandatoryGates(mode);
  const refs = useGateReferences(country);
  const update = (key, field, value) => onChange({ ...gates, [key]: { ...gates[key], [field]: value } });
  return (
    <fieldset className="space-y-3">
      <legend className={`text-sm font-bold ${STRONG}`}>Launch gates (§13.2)</legend>
      <p className={`text-xs ${MUTED}`}>
        {mode === "PROVIDER_APPROVED"
          ? "Provider market: gates 01, 02, 04 and 05 must be PASSED with evidence (gate 05 can't be waived); the others PASSED or not applicable with a note."
          : required.length
            ? "Calculating market: gates 01, 02 and 04 must be PASSED with evidence; the others PASSED or not applicable with a note."
            : "Not a calculating mode: record the gates as they stand."}
      </p>
      {fill && (
        <div className="flex flex-wrap items-center gap-2" data-testid="fill-all">
          <FillButton fill={fill} gates={gates} onChange={onChange} wanted={GATES.filter((g) => !gates[g.key]?.evidence_ref && !gates[g.key]?.notes).map((g) => g.key)}>Fill empty gates from records</FillButton>
          <span className={`text-xs ${MUTED}`}>Uses only what the app already holds. Check each one before you save.</span>
          {fill.error && <span role="alert" className="text-xs font-medium text-red-800">{fill.error}</span>}
        </div>
      )}
      {GATES.map((g) => {
        const entry = gates[g.key] || {};
        const base = `gate-${g.key}`;
        const evidence = evidenceProblem(g, entry);
        const text = gateTextProblem(g, entry, existing?.id);                // item 178
        const wrongRef = evidence || (text?.field === "evidence_ref" ? text.text : null), wrongNotes = text?.field === "notes" ? text.text : null;
        const others = problems[g.key].filter((p) => p !== evidence);
        return (
          <div key={g.key} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <p className={`mb-2 text-sm font-semibold ${STRONG}`}>
              {g.no} · {g.label}{required.includes(g.key) ? " (required)" : ""}
            </p>
            <FormGrid cols={3} dense>
              <GuidedField label="Status" htmlFor={`${base}-status`}>
                <Select id={`${base}-status`} value={entry.status} onChange={(v) => update(g.key, "status", v)}
                        options={opts(GATE_STATUSES)} placeholder="" />
              </GuidedField>
              <GuidedField label="Evidence ref" htmlFor={`${base}-ev`} help={FIELD_HELP.gate_evidence} error={wrongRef} className="lg:col-span-2">
                <input autoComplete="off" id={`${base}-ev`} className={FORM_CONTROL_CLASS} value={entry.evidence_ref || ""} placeholder={gateExample(g, country)}
                       aria-invalid={wrongRef ? true : undefined}
                       onChange={(e) => update(g.key, "evidence_ref", e.target.value)} maxLength={1000} />
                <div className="mt-1 flex flex-wrap items-start gap-x-4 gap-y-1">
                  {fill && g.no !== "07" && <FillButton fill={fill} gates={gates} onChange={onChange} wanted={[g.key]} label={`Fill gate ${g.no} from records`}>Fill from records</FillButton>}
                  <InsertReference gate={g} refs={refs} existing={existing} value={entry.evidence_ref} onPick={(v) => update(g.key, "evidence_ref", v)} />
                </div>
                <FilledFrom said={fill?.filled[g.key]} entry={entry} />
              </GuidedField>
              <GuidedField label="Notes" htmlFor={`${base}-notes`} error={wrongNotes} className="sm:col-span-2 lg:col-span-3">
                <input autoComplete="off" id={`${base}-notes`} aria-invalid={wrongNotes ? true : undefined} className={FORM_CONTROL_CLASS} value={entry.notes || ""}
                       onChange={(e) => update(g.key, "notes", e.target.value)} />
              </GuidedField>
            </FormGrid>
            {g.no === "07" && !existing && (
              <p className={`mt-2 text-xs ${MUTED}`}>Leave this gate empty. It names this market&apos;s own number and is filled in when the draft is saved.</p>
            )}
            {others.length > 0 && (
              <ul className="mt-2 list-disc pl-5 text-xs text-amber-900 dark:text-amber-200" aria-label={`Gate ${g.no} problems`}>
                {others.map((p) => <li key={p}>{p}</li>)}
              </ul>
            )}
          </div>
        );
      })}
    </fieldset>
  );
}

/** Item 175: the same gates count for each sale type of a country. Only fills in this form: each market is still checked,
 *  approved and published on its own. */
function CopyGates({ markets, onCopy }) {
  const id = useId();
  const [from, setFrom] = useState("");
  const [copied, setCopied] = useState(null);
  if (!markets.length) return null;
  const source = markets.find((m) => String(m.id) === from);
  return (
    <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <label htmlFor={id} className={`mb-1 block text-sm font-semibold ${STRONG}`}>Copy gates from another market of this country</label>
      <div className="flex flex-wrap gap-2">
        <div className="min-w-0 flex-1 basis-60">
          <Select id={id} value={from} onChange={(v) => setFrom(String(v?.target ? v.target.value : v))} placeholder="Choose a market…"
                  options={markets.map((m) => ({ value: String(m.id), label: `#${m.id} ${m.jurisdiction_code} ${m.tax_type}, ${shortClassLabel(m.transaction_class).toLowerCase()} (${gateCount(m.mode, m.gates).text})` }))} />
        </div>
        <Button type="button" size="sm" disabled={!source} onClick={() => { onCopy(source); setCopied(source.id); }}>Copy gates</Button>
      </div>
      <p className={`mt-1 text-xs ${MUTED}`} role="status">
        {copied ? `Copied gates 01 to 06 from #${copied}. Check each one for this sale type. Gate 07 names the market itself, so it stays empty.`
          : "Replaces gates 01 to 06 below. This market is still validated, approved and published on its own."}
      </p>
    </div>
  );
}

/** Decided against or replaced: out of the list until asked for (item 183). */
const CLOSED = ["REJECTED", "WITHDRAWN", "SUPERSEDED", "ROLLED_BACK"];
const isClosed = (v) => CLOSED.includes(v.status);

/** `copyOf`: a rejected version to start a new draft from (item 181). Nothing links the two, and the old one is not touched. */
function AvailabilityFormModal({ open, existing, copyOf, markets = [], onClose, onDone }) {
  const jurisdictions = useAllJurisdictions(open && !existing && !copyOf);
  const taxTypes = useReferenceList(listTaxTypes, open && !existing && !copyOf);
  const base = useId();
  const blank = { jurisdiction_id: "", tax_type_id: "", transaction_class: "B2B_SERVICES", mode: "REFERENCE_ONLY",
                  tenant_config_permitted: false, notes: "", gates: emptyGates() };
  const [form, setForm] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const fixed = existing || copyOf;                         // whose country, tax and class these are
  const place = fixed?.jurisdiction_id ?? form.jurisdiction_id;
  const siblings = markets.filter((m) => m.id !== existing?.id && place && String(m.jurisdiction_id) === String(place) && !["REJECTED", "WITHDRAWN"].includes(m.status)
    && GATES.some((g) => m.gates?.[g.key]?.evidence_ref));
  useEffect(() => {
    if (!open) return;
    setError(null);
    setForm(existing ? { ...blank, ...existing, gates: { ...emptyGates(), ...(existing.gates || {}) }, notes: existing.notes || "" }
      : copyOf ? { ...blank, jurisdiction_id: copyOf.jurisdiction_id, tax_type_id: copyOf.tax_type_id, transaction_class: copyOf.transaction_class, mode: copyOf.mode,
                   tenant_config_permitted: Boolean(copyOf.tenant_config_permitted), gates: copiedGates(copyOf.gates) }
        : blank);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, existing, copyOf]);
  const fill = useGateFill({ jurisdiction_id: place, tax_type_id: fixed?.tax_type_id ?? form.tax_type_id, transaction_class: fixed?.transaction_class ?? form.transaction_class,
    mode: form.mode, version_id: existing?.id });
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e?.target ? (e.target.type === "checkbox" ? e.target.checked : e.target.value) : e }));

  const submit = async () => {
    const wrong = GATES.filter((g) => evidenceProblem(g, form.gates[g.key]));
    if (wrong.length) {
      setError(`Correct the evidence ref of gate ${wrong.map((g) => g.no).join(", ")} first.`);
      document.getElementById(`gate-${wrong[0].key}-ev`)?.focus();
      return;
    }
    const left = GATES.map((g) => [g, gateTextProblem(g, form.gates[g.key], existing?.id)]).filter(([, p]) => p);
    if (left.length) {
      setError(`Correct gate ${left.map(([g]) => g.no).join(", ")} first: ${left[0][1].text}`);
      document.getElementById(`gate-${left[0][0].key}-${left[0][1].field === "notes" ? "notes" : "ev"}`)?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    // The backend keeps what isn't sent: a text that was emptied here goes as null, or the old one would stay.
    const text = (k, v, field) => (v[field] ? { [field]: v[field] } : existing?.gates?.[k]?.[field] ? { [field]: null } : {});
    const gates = Object.fromEntries(Object.entries(form.gates).map(([k, v]) => [k, { status: v.status, ...text(k, v, "evidence_ref"), ...text(k, v, "notes") }]));
    const common = { mode: apiEnum(form.mode), tenant_config_permitted: Boolean(form.tenant_config_permitted), gates,
                     ...(form.notes ? { notes: form.notes } : {}) };
    try {
      const saved = existing
        ? await amendAvailability(existing.id, common)
        : await draftAvailability({ ...common, fill_own_number: true, jurisdiction_id: Number(form.jurisdiction_id),
                                    tax_type_id: Number(form.tax_type_id), transaction_class: apiEnum(form.transaction_class) });
      onDone(saved);
    } catch (err) {
      setError(plainError(err, "Couldn't save the availability version."));
    } finally {
      setBusy(false);
    }
  };

  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} size="lg" icon={Plus}
               title={existing ? `Amend availability #${existing.id}` : copyOf ? `Draft a corrected copy of #${copyOf.id}` : "Draft market availability"}
               submitLabel={existing ? "Save changes" : "Save draft"}
               description="A draft changes nothing until it is validated, approved by a second person and published.">
      {copyOf && (
        <div data-testid="copy-of" className="rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm dark:border-blue-800 dark:bg-blue-950">
          <p className={`font-semibold ${STRONG}`}>Copied from {marketItem(copyOf)}</p>
          {copyOf.rejection_reason && <p className={`break-words ${STRONG}`}>Why it was rejected: {copyOf.rejection_reason}</p>}
          <p className={MUTED}>Correct what the reason says, then save. Gate 07 is empty: the new draft gets its own number. #{copyOf.id} stays rejected.</p>
        </div>
      )}
      <FormGrid>
        <GuidedField label="Jurisdiction" htmlFor={`${base}-j`} required help="The country, or the state or province, whose tax this is.">
          {fixed ? (
            <input autoComplete="off" id={`${base}-j`} className={FORM_CONTROL_CLASS} value={fixed.jurisdiction_code || fixed.jurisdiction_id} disabled />
          ) : (
            <Select id={`${base}-j`} value={form.jurisdiction_id} onChange={set("jurisdiction_id")} required placeholder="Choose…"
                    options={jurisdictions.map((j) => ({ value: j.id, label: `${j.code} — ${j.name}` }))} />
          )}
        </GuidedField>
        <GuidedField label="Tax type" htmlFor={`${base}-t`} required help="The tax, such as VAT or GST.">
          {fixed ? (
            <input autoComplete="off" id={`${base}-t`} className={FORM_CONTROL_CLASS} value={fixed.tax_type || fixed.tax_type_id} disabled />
          ) : (
            <Select id={`${base}-t`} value={form.tax_type_id} onChange={set("tax_type_id")} required placeholder="Choose…"
                    options={taxTypes.map((t) => ({ value: t.id, label: `${t.code} — ${t.name}` }))} />
          )}
        </GuidedField>
        <GuidedField label="Transaction class" htmlFor={`${base}-c`} required help="What is sold and to whom. Each class is opened separately.">
          <Select id={`${base}-c`} value={form.transaction_class} onChange={set("transaction_class")}
                  options={TRANSACTION_CLASSES.map((v) => ({ value: v, label: TRANSACTION_CLASS_LABELS[v] }))}
                  placeholder="" disabled={Boolean(fixed)} />
          <ClassSupport jurisdictionId={form.jurisdiction_id} taxTypeId={form.tax_type_id} value={form.transaction_class} />
        </GuidedField>
        <GuidedField label="Mode" htmlFor={`${base}-m`} required help={FIELD_HELP.mode}>
          <Select id={`${base}-m`} value={form.mode} onChange={set("mode")} options={opts(MODES)} placeholder="" />
        </GuidedField>
      </FormGrid>
      <label className={`flex items-center gap-2 text-sm ${STRONG}`}>
        <input type="checkbox" checked={Boolean(form.tenant_config_permitted)} onChange={set("tenant_config_permitted")} />
        Tenants may configure their own approved rate here (needs gate 01 PASSED)
      </label>
      <CopyGates key={place || "none"} markets={siblings} onCopy={(m) => setForm((f) => ({ ...f, gates: copiedGates(m.gates) }))} />
      <GateEditor fill={fill} existing={existing} country={fixed?.jurisdiction_code || jurisdictions.find((j) => String(j.id) === String(form.jurisdiction_id))?.code} mode={form.mode} gates={form.gates} onChange={(gates) => setForm((f) => ({ ...f, gates }))} />
      <GuidedField label="Notes" htmlFor={`${base}-n`}>
        <textarea autoComplete="off" id={`${base}-n`} rows={2} className={FORM_CONTROL_CLASS} value={form.notes} onChange={set("notes")} />
      </GuidedField>
    </FormModal>
  );
}

/** The market, the class and the mode of one version (also shown to the approver in the inbox). */
export function AvailabilityFacts({ version }) {
  return (
    <DefinitionList rows={[
      ["Market", `${version.jurisdiction_code} · ${version.tax_type}`],
      ["Transaction class", <ClassLabel key="c" value={version.transaction_class} />],
      ["Mode", humanize(version.mode)], ["Status", <TaxStatusBadge key="s" status={version.status} />],
      ["Tenant-configured rates", version.tenant_config_permitted ? "Permitted" : "Not permitted"],
      ["Notes", version.notes],
    ]} />
  );
}

/** Item 194: a gate's text, wrapped, with each long hash as its first and last 8 characters and a copy button. */
function GateText({ label, text }) {
  const parts = String(text).split(/\b([0-9a-f]{40,128})\b/i);
  return (
    <p className={`mt-1 break-words text-xs [overflow-wrap:anywhere] ${MUTED}`}>
      <span className="font-semibold">{label}:</span>{" "}
      {parts.map((p, i) => (i % 2 ? <CodeHash key={i} hash={p} label={`hash in ${label.toLowerCase()}`} ends /> : p))}
    </p>
  );
}

/** Item 230: the market rests on an older evidence of its source while the newest one has none yet. Information only. */
export function SourceFallbacks({ version }) {
  return (version.source_fallbacks || []).map((f) => (
    <p key={`${f.gate}-${f.message}`} data-testid="source-fallback" className="mt-1 flex items-start gap-1.5 rounded-lg bg-amber-50 p-2 text-xs font-medium text-amber-950 dark:bg-amber-950 dark:text-amber-100">
      <AlertTriangle size={14} className="mt-px shrink-0" aria-hidden="true" />
      <span className="min-w-0 break-words">Gate {GATES.find((g) => g.key === f.gate)?.no || f.gate}: {f.message}</span>
    </p>
  ));
}

/** Every launch gate with its evidence. What a reference says is judged only while the version can still be changed. */
export function GateList({ version }) {
  const problems = useMemo(() => gateProblems(version.mode, version.gates || {},
    { checkText: EDITABLE.includes(version.status) }), [version]);
  return (
    <div>
      <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>Launch gates <span className={`font-normal ${MUTED}`} data-testid="gate-count">{gateCount(version.mode, version.gates).text}</span></h3>
      {version.mode === "PROVIDER_APPROVED" && (
        <p className={`mb-2 text-xs ${MUTED}`}>Provider market: gate 05 must be PASSED with evidence (rule G1).</p>
      )}
      <SourceFallbacks version={version} />
      <ul className="mt-2 space-y-2">
        {GATES.map((g) => {
          const entry = version.gates?.[g.key] || {};
          return (
            <li key={g.key} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className={`text-sm font-semibold ${STRONG}`}>{g.no} · {g.label}</span>
                <TaxStatusBadge status={entry.status || "NOT_STARTED"} />
              </div>
              <GateText label="Evidence" text={entry.evidence_ref || "—"} />
              {entry.notes && <GateText label="Notes" text={entry.notes} />}
              {(version.gate_warnings || []).filter((w) => w.gate === g.key).map((w) => (
                <p key={w.message} data-testid={`gate-warning-${g.no}`} className="mt-1 flex items-start gap-1.5 text-xs font-medium text-amber-900 dark:text-amber-200">
                  <AlertTriangle size={14} className="mt-px shrink-0" aria-hidden="true" />
                  <span className="min-w-0 break-words">This gate {w.message}. {w.refused && EDITABLE.includes(version.status) ? w.message.startsWith("cites") ? "The market can't be validated until you choose another source with Amend." : "The market can't be validated until you correct this with Amend." : "Check it before you go on."}</span>
                </p>
              ))}
              {problems[g.key].length > 0 && (
                <p className="mt-1 text-xs text-amber-900 dark:text-amber-200">{problems[g.key].join(" ")}</p>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

const GATE_07 = GATES.find((g) => g.no === "07").key;
/** Nothing written in gate 07 yet, and nobody said it doesn't apply or failed. */
const gate07Open = (version) => { const g = version.gates?.[GATE_07] || {}; return !g.evidence_ref && ["NOT_STARTED", "PASSED", undefined].includes(g.status); };

function AvailabilityDetail({ version, user, onChanged, onEdit, onCopy, highlight }) {
  const toast = useSuccessToast();
  const actions = useActions({ onDone: (r) => onChanged(r), done: DONE, toast });
  const { act, asking: reasonFor } = actions;
  const nameOf = usePeopleNames();
  const [publishing, setPublishing] = useState(null);        // null, or what was typed before an error
  const stepUp = useStepUp();
  const fallback = approveBlockedReason(user, version);
  const verdict = useApprovalVerdict("market_availability", version, fallback);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const canApprove = canApproveTaxRegistry(platformRolesOf(user));
  const s = version.status;

  const step = currentStep(version);
  const next = AFTER[s] ? { what: AFTER[s] } : NEXT[step];
  const primary = (n) => (step === n ? "primary" : "secondary");
  const by = (id) => (id == null ? "the system" : nameOf(id));
  const done = {
    0: { by: by(version.created_by_user_id), at: version.created_at }, 1: version.validated_at && { at: version.validated_at },
    2: version.submitted_at && { by: by(version.maker_user_id), at: version.submitted_at },
    3: version.approved_at && { by: by(version.checker_user_id), at: version.approved_at },
    4: version.published_at && { by: by(version.publisher_user_id), at: version.published_at },
  };
  const withdraw = useWithdraw({ version, kind: "market_availability", item: marketItem(version), editable: EDITABLE, canWrite, user, noun: "availability version", actions,
    onWithdraw: (reason) => act("withdraw", () => availabilityAction(version.id, "withdraw", { reason }), reason) });

  return (
    <GuideLayout footerTestId="availability-footer">
      <GuideBar cards={STEP_CARDS.availability} error={actions.error} testId="availability-actions" steps={STEPS} current={step} done={done} label="Steps for this market" next={next} version={version} user={user}
        ended={["REJECTED", "WITHDRAWN"].includes(s)} highlight={highlight} busyKey={actions.busy} actions={withHelp("availability", [
          { key: "edit", label: "Amend", variant: primary(0), hidden: !canWrite || !EDITABLE.includes(s), onClick: onEdit },
          { key: "validate", label: "Validate", variant: primary(1), hidden: !canWrite || !EDITABLE.includes(s),
            onClick: () => act("validate", () => availabilityAction(version.id, "validate")) },
          { key: "submit", label: "Submit for approval", variant: primary(2), hidden: !canWrite || s !== "VALIDATED",
            onClick: () => actions.ask("submit") },
          { key: "approve", label: "Approve", variant: primary(3), hidden: !canApprove || s !== "IN_APPROVAL",
            reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading,
            onClick: () => actions.ask("approve") },
          { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL", onClick: () => actions.ask("reject", { text: REJECT_START, mustAdd: true }) },
          { key: "publish", label: "Publish", variant: primary(4), hidden: !canApprove || s !== "APPROVED", reason: fallback,
            onClick: () => setPublishing({}) },
          { key: "copy", label: "Draft a corrected copy", variant: "primary", hidden: !canWrite || s !== "REJECTED", onClick: onCopy },
          withdraw.action,
        ])} />
      <WithdrawnNote version={version} />
      <ValidationList title="Validation errors: correct these with Amend" items={plainProblems(version.validation_errors)} />
      <AvailabilityFacts version={version} />
      <MarketDuties version={version} />
      <ScheduleInfo version={version} />
      <CancelSchedule version={version} kind="market_availability" user={user} stepUp={stepUp} onChanged={onChanged} />
      <RollbackControls kind="market_availability" version={version} user={user} stepUp={stepUp} onChanged={onChanged} />
      {canWrite && EDITABLE.includes(s) && gate07Open(version) && (
        <div data-testid="fill-gate-07" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm dark:border-blue-800 dark:bg-blue-950">
          <p className={`min-w-0 flex-1 basis-60 break-words ${STRONG}`}>Gate 07 needs this market&apos;s own number. It now has one: <strong>{ownReference(version)}</strong>.</p>
          <Button size="sm" loading={actions.busy === "gate07"} title="Marks gate 07 passed with this market's number as its evidence. You can change it with Amend."
                  onClick={() => act("gate07", () => amendAvailability(version.id, { gates: { [GATE_07]: { status: "PASSED", evidence_ref: ownReference(version) } } }))}>Mark gate 07 passed with it</Button>
        </div>
      )}
      <GateList version={version} />
      <div>
        <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>History</h3>
        <VersionTimeline version={version} />
      </div>
      {withdraw.modal}
      <PublishModal kind="market_availability" item={marketItem(version)} open={Boolean(publishing)} initial={publishing?.form} version={version} noun="availability version" busy={false} error={publishing?.error}
                    onCancel={() => setPublishing(null)}
                    onSubmit={(when, form) => { setPublishing(null);
                      act("publish", () => stepUp.run((body) => availabilityAction(version.id, "publish", { ...when, ...body }))
                        .catch((err) => { setPublishing({ form, error: plainError(err) }); return null; })); }}>
        <MarketPartWarning versionId={version.id} />
      </PublishModal>
      <ReasonModal {...actions.dialog} help={["submit", "approve", "publish"].includes(reasonFor) ? { staff: true, action: reasonFor, type: "market_availability", ids: [version.id] } : null} item={marketItem(version)} busy={false}
                   minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
                   title={{ reject: "Reject this availability version", approve: "Approve this availability version" }[reasonFor] || "Submit for approval"}
                   description={reasonFor === "approve" ? `Check the mode and every gate on this page first. Approving needs MFA. ${ACTION_HELP.availability.approve}` : ACTION_HELP.availability[reasonFor]}
                   submitLabel={{ reject: "Reject", approve: "Approve" }[reasonFor] || "Submit"} onCancel={actions.stopAsking}
                   onSubmit={(reason) => { const action = reasonFor; actions.stopAsking();
                     act(action, () => (action === "approve"
                       ? stepUp.run((body) => availabilityAction(version.id, "approve", { reason, ...body }))
                       : availabilityAction(version.id, action, { reason })), reason); }}>
        {reasonFor === "approve" && <MarketPartWarning versionId={version.id} />}
      </ReasonModal>
      <EvidenceExport noun="market availability" filename={`tax-evidence-market_availability-${version.id}`}
                      fetchBundle={(format) => getEvidenceBundle("market_availability", version.id, format)} />
      {stepUp.modal}
      {toast.element}
    </GuideLayout>
  );
}

/** Item 183: how many versions count per country, and how far they are. Closed ones never count. */
function CountrySummary({ versions, country }) {
  const byCountry = new Map();
  for (const v of versions) {
    const code = countryOfJurisdiction(v.jurisdiction_code);
    if (country && code !== country) continue;
    const statuses = byCountry.get(code) || byCountry.set(code, new Map()).get(code);
    statuses.set(v.status, (statuses.get(v.status) || 0) + 1);
  }
  if (!byCountry.size) return null;
  return (
    <ul aria-label="Current versions by country" className="mb-4 flex flex-wrap gap-x-6 gap-y-2">
      {[...byCountry].sort(([a], [b]) => (countryName(a) || "").localeCompare(countryName(b) || "")).map(([code, statuses]) => {
        const n = [...statuses.values()].reduce((a, b) => a + b, 0);
        return (
          <li key={code} data-testid={`country-summary-${code}`} className={`flex flex-wrap items-center gap-x-2 text-sm ${STRONG}`}>
            <CountryFlag code={code} /><span className="font-semibold">{countryName(code) || code}</span>
            <span className={MUTED}>{n} current: {[...statuses].map(([s, k]) => `${k} ${statusText(s).toLowerCase()}`).join(", ")}</span>
          </li>
        );
      })}
    </ul>
  );
}

export default function MarketAvailabilityScreen({ user }) {
  const [hideClosed, setHideClosed] = useState(true);
  const list = useCursorList(({ cursor }) => listMarketAvailability({
    includeWithdrawn: !hideClosed, cursor }), [hideClosed], { all: true });
  const current = list.items.filter((v) => !isClosed(v));
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const [saves, setSaves] = useState(0);
  const [batchNotice, setBatchNotice] = useState(null);
  const [draftingAll, setDraftingAll] = useState(false);         // item 240
  const [country, setCountry] = useCountryChoice();
  useOpenFromLink(list.items, setOpen);
  const gatesPassed = (r) => { const c = gateCount(r.mode, r.gates); return c.passed / c.required; };
  const tools = useListTools({
    items: hideClosed ? current : list.items, noun: "versions", country, countryCodes: list.items.map((r) => countryOfJurisdiction(r.jurisdiction_code)), setCountry, countryOf: (r) => countryOfJurisdiction(r.jurisdiction_code), needsMe: needsMyAction(user),
    searchText: (r) => `#${r.id} ${r.jurisdiction_code} ${countryName(countryOfJurisdiction(r.jurisdiction_code)) || ""} ${r.tax_type} ${TRANSACTION_CLASS_LABELS[r.transaction_class] || ""} ${r.transaction_class} ${humanize(r.mode)}`,
    more: <HideClosed checked={hideClosed} onChange={setHideClosed} />,
  });

  const columns = [
    { key: "id", label: "#", sort: "number", heading: true, render: (r) => `#${r.id}` },
    { key: "country", label: "Country", heading: true, sort: "text", sortValue: (r) => countryName(countryOfJurisdiction(r.jurisdiction_code)), render: (r) => (
      <CountryCell code={countryOfJurisdiction(r.jurisdiction_code)}
                   sub={r.jurisdiction_code && r.jurisdiction_code !== countryOfJurisdiction(r.jurisdiction_code) ? r.jurisdiction_code : null} />
    ) },
    { key: "market", label: "Market", nowrap: true, sort: "text", sortValue: (r) => `${r.jurisdiction_code} ${r.tax_type}`, render: (r) => `${r.jurisdiction_code} · ${r.tax_type}` },
    { key: "transaction_class", label: "Class", sort: "text", sortValue: (r) => TRANSACTION_CLASS_LABELS[r.transaction_class] || r.transaction_class, nowrap: true,
      render: (r) => <span title={`${TRANSACTION_CLASS_LABELS[r.transaction_class] || humanize(r.transaction_class)} (${r.transaction_class})`}>{listClassLabel(r.transaction_class)}</span> },
    { key: "mode", label: "Mode", sort: "text", sortValue: (r) => humanize(r.mode), nowrap: true, render: (r) => <span title={humanize(r.mode)}>{listModeLabel(r.mode) || humanize(r.mode)}</span> },
    { key: "gates", label: "Gates passed", sort: "number", sortValue: gatesPassed, render: (r) => gateCount(r.mode, r.gates).text },
    { key: "status", label: "Status", sort: "status", render: (r) => <TaxStatusBadge status={r.status} /> },
    { ...LAST_CHANGE, low: true },
  ];

  return (
    <div className="space-y-4">
    <MarketPauseCard user={user} onChanged={list.reload} />
    <section className={PANEL} aria-labelledby="availability-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="availability-title" className={`text-lg font-bold ${STRONG}`}>Market availability</h2>
          <p className={`text-sm ${MUTED}`}>Nothing calculates tax in a market until every required gate has passed and a second person publishes it.</p>
        </div>
        {canWrite && (
          <div className="flex flex-wrap gap-2">
            {country && <Button size="sm" className="max-sm:min-h-11" title="One draft per sale type, filled in from the records. None is submitted." onClick={() => setDraftingAll(true)}>Draft all sale types for {countryName(country) || country}</Button>}
            <Button variant="primary" size="sm" icon={Plus} className="max-sm:min-h-11" title="Starts a new version. Nothing changes until a second person approves it."
                    onClick={() => setForm({ existing: null })}>Draft availability</Button>
          </div>
        )}
      </div>
      <InlineError message={list.error} />
      {batchNotice && <p role="status" className="mb-3 rounded-lg bg-emerald-50 p-3 text-sm font-medium text-emerald-900">{batchNotice}</p>}
      {canApproveTaxRegistry(platformRolesOf(user)) && marketGroups(current.filter((v) => v.status === "APPROVED" && !approveBlockedReason(user, v)),
        { country: (v) => countryOfJurisdiction(v.jurisdiction_code), tax: (v) => `${v.jurisdiction_code} ${v.tax_type}` }).map((g) => (
        <MarketBatch key={g.key} group={g} actions={["publish"]} waitingWord="are approved and wait to be published" labelOf={marketItem}
          contentOf={(v) => <><MarketPartWarning versionId={v.id} /><AvailabilityFacts version={v} /><SourceFallbacks version={v} /></>}
          onDone={(text) => { setBatchNotice(text); list.reload(); }} />
      ))}
      <CountrySummary versions={current} country={country} />
      {tools.toolbar}
      <TaxTable dim={isClosed} caption="Market availability versions" sortName="availability" columns={columns} rows={tools.rows} onOpen={setOpen} cards
                empty={list.loading ? "Loading…" : tools.active ? "No availability versions match these filters." : "No availability versions."} />
      <LoadMore list={list} noun="versions" />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer"
                   title={open && <AvailabilityTitle version={open} />} label={open ? availabilityLabel(open) : ""}>
        {open && <AvailabilityDetail key={open.id} highlight={saves} version={open} user={user} onEdit={() => setForm({ existing: open })} onCopy={() => setForm({ copyOf: open })}
                                     onChanged={(updated) => { setOpen(updated); list.reload(); }} />}
      </DetailModal>
      {draftingAll && <DraftAllModal country={country} name={countryName(country) || country} onClose={() => setDraftingAll(false)}
        onDone={(rows) => { setDraftingAll(false); setBatchNotice(`${rows.length} draft${rows.length === 1 ? "" : "s"} created: ${rows.map((r) => `#${r.id}`).join(", ")}. Next: check and validate each one.`); list.reload(); }} />}
      <AvailabilityFormModal open={Boolean(form)} existing={form?.existing} copyOf={form?.copyOf} markets={list.items} onClose={() => setForm(null)}
                             onDone={(saved) => { setForm(null); if (saved?.id) { setOpen(saved); setSaves((n) => n + 1); } list.reload(); }} />
    </section>
    </div>
  );
}
