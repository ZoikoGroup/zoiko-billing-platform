import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { AlertTriangle, Plus } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  GATES, GATE_STATUSES, MODES, SUPPLY_LABELS, TRANSACTION_CLASSES, TRANSACTION_CLASS_LABELS, emptyGates, evidenceProblem, gateProblems,
  mandatoryGates, shortClassLabel,
} from "./gates";
import MarketPauseCard from "./MarketPauseCard";
import { CancelSchedule, PublishModal, ScheduleInfo } from "./ScheduleControls";
import { RollbackControls } from "./RollbackControls";
import {
  amendAvailability, availabilityAction, draftAvailability, getClassSupport, getEvidenceBundle, getGateReferences, listJurisdictions,
  listMarketAvailability, listTaxTypes,
} from "./taxRegistryService";
import {
  CountryFlag, DefinitionList, DetailModal, EvidenceExport, InlineError, LoadMore, MUTED, PANEL, DECISION_REASON_MIN, ReasonModal, STRONG, TaxStatusBadge,
  TaxTable, ValidationList, VersionTimeline, apiEnum, countryName, formatShortDate, humanize, saveFile, useApprovalVerdict, useCursorList, usePeopleNames, useReferenceList,
  ShowWithdrawn, WithdrawnNote, useStepUp, useSuccessToast, useWithdraw, errorNode, CountryCell, countryOfJurisdiction } from "./shared";
import {
  ACTION_HELP, FIELD_HELP, GuideBar, GuidedField, GuideLayout, LAST_CHANGE, REJECT_START, STEP_CARDS, needsMyAction, plainError,
  useActions, useCountryChoice, useListTools, useOpenFromLink, versionDone, withHelp,
} from "./guide";
import { plainProblems } from "./plainText";
import { MarketDuties, MarketPartWarning } from "./separation";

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
  ROLLED_BACK: "Nothing: it was rolled back.", REJECTED: "Nothing: it was rejected. Draft a new version if needed.",
  WITHDRAWN: "Nothing: it was withdrawn. Draft a new version if needed.",
};
const DONE = versionDone("market_availability");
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

/** Item 167: what a gate's evidence can point to, for the draft's country; loaded with the form. */
function useGateReferences(country) {
  const [state, setState] = useState({ groups: null, error: null });
  const load = useCallback(() => Promise.resolve(getGateReferences(country))
    .then((d) => setState({ groups: d?.groups || [], error: null }))
    .catch((err) => setState({ groups: null, error: plainError(err, "Couldn't load the references.") })), [country]);
  useEffect(() => { load(); }, [load]);
  return { ...state, load };
}

const LINK_BUTTON = "min-h-6 text-xs font-semibold text-brand-700 underline underline-offset-2 max-sm:min-h-11 dark:text-brand-300";
const ownReference = (v) => `Market availability ${v.id}: ${v.jurisdiction_code} ${v.tax_type}, ${shortClassLabel(v.transaction_class).toLowerCase()}`;

function InsertReference({ gate, refs, existing, onPick }) {
  const [open, setOpen] = useState(false);
  const groups = [
    ...(gate.no === "07" && existing ? [{ key: "own", label: "This draft", items: [ownReference(existing)] }] : []),
    ...(refs.groups || []),
  ].filter((g) => g.items.length);
  return (
    <div className="mt-1.5 space-y-1">
      {!open ? (
        <button type="button" className={LINK_BUTTON} onClick={() => { setOpen(true); if (refs.error) refs.load(); }}>
          Insert reference<span className="sr-only"> for gate {gate.no}</span>
        </button>
      ) : refs.error ? <p role="alert" className="text-xs text-red-700 dark:text-red-300">{refs.error}</p>
        : !refs.groups ? <p className={`text-xs ${MUTED}`}>Loading the references…</p>
          : !groups.length ? <p className={`text-xs ${MUTED}`}>There is no captured source, rate, rule pack, regression run or export yet.</p>
            : (
              <select className={FORM_CONTROL_CLASS} value="" aria-label={`References for gate ${gate.no}`} onChange={(e) => { if (e.target.value) { onPick(e.target.value); setOpen(false); } }}>
                <option value="">Choose a reference…</option>
                {groups.map((g) => <optgroup key={g.key} label={g.label}>{g.items.map((v) => <option key={v} value={v}>{v}</option>)}</optgroup>)}
              </select>
            )}
      {gate.no === "06" && refs.groups && !refs.groups.find((g) => g.key === "exports")?.items.length && <ExportNow existing={existing} refs={refs} onPick={onPick} />}
      {gate.no === "07" && !existing && <p className={`text-xs ${MUTED}`}>Save the draft first to get its number. Then open it with Amend and insert it here.</p>}
    </div>
  );
}

/** Gate 06 wants proof that evidence can be exported: do it from here, and refer to that export. */
function ExportNow({ existing, refs, onPick }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  if (!existing) return <p className={`text-xs ${MUTED}`}>There is no evidence export yet. Save the draft first, then export its evidence here with Amend.</p>;
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const bundle = await getEvidenceBundle("market_availability", existing.id, "json");
      saveFile(`tax-evidence-market_availability-${existing.id}.json`, JSON.stringify(bundle, null, 2), "application/json");
      onPick(`Evidence export of market availability ${existing.id}, ${formatShortDate(bundle?.generated_at || new Date().toISOString())}, SHA-256 ${String(bundle?.bundle_sha256 || "").slice(0, 12)}`);
      refs.load();
    } catch (err) { setError(plainError(err, "The export failed.")); } finally { setBusy(false); }
  };
  return (
    <div className="text-xs">
      <span className={MUTED}>There is no evidence export yet. </span>
      <button type="button" className={LINK_BUTTON} disabled={busy} title="Downloads this draft's evidence, records the export and fills in the reference." onClick={run}>{busy ? "Exporting…" : "Export evidence now"}</button>
      {error && <p role="alert" className="text-red-700 dark:text-red-300">{error}</p>}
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

export function GateEditor({ mode, gates, onChange, existing = null, country }) {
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
      {GATES.map((g) => {
        const entry = gates[g.key] || {};
        const base = `gate-${g.key}`;
        const evidence = evidenceProblem(g, entry);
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
              <GuidedField label="Evidence ref" htmlFor={`${base}-ev`} help={FIELD_HELP.gate_evidence} error={evidence} className="lg:col-span-2">
                <input id={`${base}-ev`} className={FORM_CONTROL_CLASS} value={entry.evidence_ref || ""} placeholder={g.example}
                       aria-invalid={evidence ? true : undefined}
                       onChange={(e) => update(g.key, "evidence_ref", e.target.value)} maxLength={1000} />
                <InsertReference gate={g} refs={refs} existing={existing} onPick={(v) => update(g.key, "evidence_ref", v)} />
              </GuidedField>
              <GuidedField label="Notes" htmlFor={`${base}-notes`} className="sm:col-span-2 lg:col-span-3">
                <input id={`${base}-notes`} className={FORM_CONTROL_CLASS} value={entry.notes || ""}
                       onChange={(e) => update(g.key, "notes", e.target.value)} />
              </GuidedField>
            </FormGrid>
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

function AvailabilityFormModal({ open, existing, onClose, onDone }) {
  const jurisdictions = useAllJurisdictions(open && !existing);
  const taxTypes = useReferenceList(listTaxTypes, open && !existing);
  const base = useId();
  const blank = { jurisdiction_id: "", tax_type_id: "", transaction_class: "B2B_SERVICES", mode: "REFERENCE_ONLY",
                  tenant_config_permitted: false, notes: "", gates: emptyGates() };
  const [form, setForm] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!open) return;
    setError(null);
    setForm(existing ? { ...blank, ...existing, gates: { ...emptyGates(), ...(existing.gates || {}) }, notes: existing.notes || "" } : blank);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, existing]);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e?.target ? (e.target.type === "checkbox" ? e.target.checked : e.target.value) : e }));

  const submit = async () => {
    const wrong = GATES.filter((g) => evidenceProblem(g, form.gates[g.key]));
    if (wrong.length) {
      setError(`Correct the evidence ref of gate ${wrong.map((g) => g.no).join(", ")} first.`);
      document.getElementById(`gate-${wrong[0].key}-ev`)?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    const gates = Object.fromEntries(Object.entries(form.gates).map(([k, v]) => [k, {
      status: v.status, ...(v.evidence_ref ? { evidence_ref: v.evidence_ref } : {}), ...(v.notes ? { notes: v.notes } : {}),
    }]));
    const common = { mode: apiEnum(form.mode), tenant_config_permitted: Boolean(form.tenant_config_permitted), gates,
                     ...(form.notes ? { notes: form.notes } : {}) };
    try {
      const saved = existing
        ? await amendAvailability(existing.id, common)
        : await draftAvailability({ ...common, jurisdiction_id: Number(form.jurisdiction_id),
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
               title={existing ? `Amend availability #${existing.id}` : "Draft market availability"}
               submitLabel={existing ? "Save changes" : "Save draft"}
               description="A draft changes nothing until it is validated, approved by a second person and published.">
      <FormGrid>
        <GuidedField label="Jurisdiction" htmlFor={`${base}-j`} required help="The country, or the state or province, whose tax this is.">
          {existing ? (
            <input id={`${base}-j`} className={FORM_CONTROL_CLASS} value={existing.jurisdiction_code || existing.jurisdiction_id} disabled />
          ) : (
            <Select id={`${base}-j`} value={form.jurisdiction_id} onChange={set("jurisdiction_id")} required placeholder="Choose…"
                    options={jurisdictions.map((j) => ({ value: j.id, label: `${j.code} — ${j.name}` }))} />
          )}
        </GuidedField>
        <GuidedField label="Tax type" htmlFor={`${base}-t`} required help="The tax, such as VAT or GST.">
          {existing ? (
            <input id={`${base}-t`} className={FORM_CONTROL_CLASS} value={existing.tax_type || existing.tax_type_id} disabled />
          ) : (
            <Select id={`${base}-t`} value={form.tax_type_id} onChange={set("tax_type_id")} required placeholder="Choose…"
                    options={taxTypes.map((t) => ({ value: t.id, label: `${t.code} — ${t.name}` }))} />
          )}
        </GuidedField>
        <GuidedField label="Transaction class" htmlFor={`${base}-c`} required help="What is sold and to whom. Each class is opened separately.">
          <Select id={`${base}-c`} value={form.transaction_class} onChange={set("transaction_class")}
                  options={TRANSACTION_CLASSES.map((v) => ({ value: v, label: TRANSACTION_CLASS_LABELS[v] }))}
                  placeholder="" disabled={Boolean(existing)} />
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
      <GateEditor existing={existing} country={existing?.jurisdiction_code || jurisdictions.find((j) => String(j.id) === String(form.jurisdiction_id))?.code} mode={form.mode} gates={form.gates} onChange={(gates) => setForm((f) => ({ ...f, gates }))} />
      <GuidedField label="Notes" htmlFor={`${base}-n`}>
        <textarea id={`${base}-n`} rows={2} className={FORM_CONTROL_CLASS} value={form.notes} onChange={set("notes")} />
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

/** Every launch gate with its evidence. What a reference says is judged only while the version can still be changed. */
export function GateList({ version }) {
  const problems = useMemo(() => gateProblems(version.mode, version.gates || {},
    { checkText: EDITABLE.includes(version.status) }), [version]);
  return (
    <div>
      <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>Launch gates</h3>
      {version.mode === "PROVIDER_APPROVED" && (
        <p className={`mb-2 text-xs ${MUTED}`}>Provider market: gate 05 must be PASSED with evidence (rule G1).</p>
      )}
      <ul className="space-y-2">
        {GATES.map((g) => {
          const entry = version.gates?.[g.key] || {};
          return (
            <li key={g.key} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className={`text-sm font-semibold ${STRONG}`}>{g.no} · {g.label}</span>
                <TaxStatusBadge status={entry.status || "NOT_STARTED"} />
              </div>
              <p className={`mt-1 text-xs ${MUTED}`}>
                Evidence: {entry.evidence_ref || "—"}{entry.notes ? ` · Notes: ${entry.notes}` : ""}
              </p>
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

function AvailabilityDetail({ version, user, onChanged, onEdit, highlight }) {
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
  const withdraw = useWithdraw({ version, editable: EDITABLE, canWrite, user, noun: "availability version", actions,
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
          withdraw.action,
        ])} />
      <WithdrawnNote version={version} />
      <ValidationList title="Validation errors: correct these with Amend" items={plainProblems(version.validation_errors)} />
      <AvailabilityFacts version={version} />
      <MarketDuties version={version} />
      <ScheduleInfo version={version} />
      <CancelSchedule version={version} kind="market_availability" user={user} stepUp={stepUp} onChanged={onChanged} />
      <RollbackControls kind="market_availability" version={version} user={user} stepUp={stepUp} onChanged={onChanged} />
      <GateList version={version} />
      <div>
        <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>History</h3>
        <VersionTimeline version={version} />
      </div>
      {withdraw.modal}
      <PublishModal open={Boolean(publishing)} initial={publishing?.form} version={version} noun="availability version" busy={false} error={publishing?.error}
                    onCancel={() => setPublishing(null)}
                    onSubmit={(when, form) => { setPublishing(null);
                      act("publish", () => stepUp.run((body) => availabilityAction(version.id, "publish", { ...when, ...body }))
                        .catch((err) => { setPublishing({ form, error: plainError(err) }); return null; })); }}>
        <MarketPartWarning versionId={version.id} />
      </PublishModal>
      <ReasonModal {...actions.dialog} busy={false}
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

export default function MarketAvailabilityScreen({ user }) {
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const list = useCursorList(({ cursor }) => listMarketAvailability({
    includeWithdrawn: showWithdrawn, cursor }), [showWithdrawn], { all: true });
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const [saves, setSaves] = useState(0);
  const [country, setCountry] = useCountryChoice();
  useOpenFromLink(list.items, setOpen);
  const gatesPassed = (r) => GATES.filter((g) => r.gates?.[g.key]?.status === "PASSED").length;
  const tools = useListTools({
    items: list.items, noun: "versions", country, setCountry, countryOf: (r) => countryOfJurisdiction(r.jurisdiction_code), needsMe: needsMyAction(user),
    searchText: (r) => `#${r.id} ${r.jurisdiction_code} ${countryName(countryOfJurisdiction(r.jurisdiction_code)) || ""} ${r.tax_type} ${TRANSACTION_CLASS_LABELS[r.transaction_class] || ""} ${r.transaction_class} ${humanize(r.mode)}`,
    more: <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />,
  });

  const columns = [
    { key: "id", label: "#", sort: "number", heading: true, render: (r) => `#${r.id}` },
    { key: "country", label: "Country", heading: true, sort: "text", sortValue: (r) => countryName(countryOfJurisdiction(r.jurisdiction_code)), render: (r) => (
      <CountryCell code={countryOfJurisdiction(r.jurisdiction_code)}
                   sub={r.jurisdiction_code && r.jurisdiction_code !== countryOfJurisdiction(r.jurisdiction_code) ? r.jurisdiction_code : null} />
    ) },
    { key: "market", label: "Market", nowrap: true, sort: "text", sortValue: (r) => `${r.jurisdiction_code} ${r.tax_type}`, render: (r) => `${r.jurisdiction_code} · ${r.tax_type}` },
    { key: "transaction_class", label: "Class", sort: "text", sortValue: (r) => TRANSACTION_CLASS_LABELS[r.transaction_class] || r.transaction_class, render: (r) => <span className="block min-w-[12rem]"><ClassLabel value={r.transaction_class} /></span> },
    { key: "mode", label: "Mode", sort: "text", sortValue: (r) => humanize(r.mode), render: (r) => humanize(r.mode) },
    { key: "gates", label: "Gates passed", sort: "number", sortValue: gatesPassed, render: (r) => `${gatesPassed(r)} of 7` },
    { key: "status", label: "Status", sort: "status", render: (r) => <TaxStatusBadge status={r.status} /> },
    LAST_CHANGE,
  ];

  return (
    <div className="space-y-4">
    <MarketPauseCard user={user} onChanged={list.reload} />
    <section className={PANEL} aria-labelledby="availability-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="availability-title" className={`text-lg font-bold ${STRONG}`}>Market availability</h2>
          <p className={`text-sm ${MUTED}`}>Nothing calculates tax in a market until all seven gates pass and a second person publishes it.</p>
        </div>
        {canWrite && <Button variant="primary" size="sm" icon={Plus} className="max-sm:min-h-11" title="Starts a new version. Nothing changes until a second person approves it."
                             onClick={() => setForm({ existing: null })}>Draft availability</Button>}
      </div>
      <InlineError message={list.error} />
      {tools.toolbar}
      <TaxTable caption="Market availability versions" sortName="availability" columns={columns} rows={tools.rows} onOpen={setOpen} cards
                empty={list.loading ? "Loading…" : tools.active ? "No availability versions match these filters." : "No availability versions."} />
      <LoadMore list={list} noun="versions" />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer"
                   title={open && <AvailabilityTitle version={open} />} label={open ? availabilityLabel(open) : ""}>
        {open && <AvailabilityDetail key={open.id} highlight={saves} version={open} user={user} onEdit={() => setForm({ existing: open })}
                                     onChanged={(updated) => { setOpen(updated); list.reload(); }} />}
      </DetailModal>
      <AvailabilityFormModal open={Boolean(form)} existing={form?.existing} onClose={() => setForm(null)}
                             onDone={(saved) => { setForm(null); if (saved?.id) { setOpen(saved); setSaves((n) => n + 1); } list.reload(); }} />
    </section>
    </div>
  );
}
