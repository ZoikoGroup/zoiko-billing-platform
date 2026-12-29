import { useEffect, useId, useMemo, useState } from "react";
import { AlertTriangle, Plus } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  GATES, GATE_STATUSES, MODES, SUPPLY_LABELS, TRANSACTION_CLASSES, TRANSACTION_CLASS_LABELS, emptyGates, evidenceProblem, gateProblems,
  mandatoryGates, shortClassLabel,
} from "./gates";
import MarketPauseCard from "./MarketPauseCard";
import { CancelSchedule, PublishModal, ScheduleInfo } from "./ScheduleControls";
import { RollbackControls } from "./RollbackControls";
import {
  amendAvailability, availabilityAction, draftAvailability, fetchAllPages, getClassSupport, getEvidenceBundle, listJurisdictions,
  listMarketAvailability, listRulePacks, listSourceRevisions, listTaxTypes,
} from "./taxRegistryService";
import {
  ActionBar, CountryFlag, DefinitionList, DetailModal, EvidenceExport, InlineError, LoadMore, MUTED, PANEL, DECISION_REASON_MIN, ReasonModal, STRONG, TaxStatusBadge,
  TaxTable, ValidationList, VersionTimeline, apiEnum, humanize, useApprovalVerdict, useCursorList, useReferenceList,
  ShowWithdrawn, WithdrawnNote, useStepUp, useWithdraw, errorNode, CountryCell, CountryFilter, countryOfJurisdiction } from "./shared";

import { platformRolesOf } from "../../config/roles";
/* P6 Market availability: jurisdiction × tax type × transaction class -> the
 * mode the platform supports, with launch gates 01–07 and their evidence.
 * The G1 rule (gate 05 must PASS for a provider market) and the other gate
 * rules are shown as the user edits; the backend validates them. */

const STATUSES = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED", "IN_APPROVAL", "APPROVED", "ACTIVE",
                  "SUPERSEDED", "REJECTED", "WITHDRAWN"];
const EDITABLE = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED"];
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

/** Sources, rule packs and their golden reports as ready-made references; loaded once, on the first click. */
function useRegistryReferences() {
  const [state, setState] = useState({ options: null, busy: false, error: null });
  const load = async () => {
    if (state.options || state.busy) return;
    setState({ options: null, busy: true, error: null });
    try {
      const [sources, packs] = await Promise.all([fetchAllPages(listSourceRevisions), fetchAllPages(listRulePacks)]);
      const refs = [
        ...sources.map((s) => `${s.handoff_ref ? `${s.handoff_ref}: ` : "Source: "}${s.title} (rev ${s.id})`),
        ...packs.map((p) => `${p.code} v${p.version} (${humanize(p.status)})`),
        ...packs.filter((p) => p.golden_test_report).map((p) => {
          const r = p.golden_test_report;
          return `${p.code} v${p.version} golden report: ${r.passed} passed, ${r.failed} failed at ${r.commit}`;
        }),
      ];
      setState({ options: [...new Set(refs)].map((v) => ({ value: v, label: v })), busy: false, error: null });
    } catch (err) {
      setState({ options: null, busy: false, error: err?.message || "Couldn't load the registry." });
    }
  };
  return { ...state, load };
}

function PickFromRegistry({ gate, refs, onPick }) {
  const [open, setOpen] = useState(false);
  if (!open) {
    return (
      <button type="button" className="mt-1.5 min-h-[1.5rem] text-xs font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300"
              aria-label={`Pick the evidence of gate ${gate.no} from the registry`} onClick={() => { setOpen(true); refs.load(); }}>
        Pick from registry
      </button>
    );
  }
  if (refs.error) return <p role="alert" className="mt-1.5 text-xs text-red-700">{refs.error}</p>;
  if (!refs.options) return <p className={`mt-1.5 text-xs ${MUTED}`}>Loading the registry…</p>;
  if (!refs.options.length) return <p className={`mt-1.5 text-xs ${MUTED}`}>The registry has no source or rule pack yet.</p>;
  return (
    <Select className="mt-1.5" value="" options={refs.options} placeholder="Choose a source, rule pack or report…"
            aria-label={`Registry references for gate ${gate.no}`} onChange={(v) => { if (v) { onPick(v); setOpen(false); } }} />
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

export function GateEditor({ mode, gates, onChange }) {
  const problems = gateProblems(mode, gates);
  const required = mandatoryGates(mode);
  const refs = useRegistryReferences();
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
              <Field label="Status" htmlFor={`${base}-status`}>
                <Select id={`${base}-status`} value={entry.status} onChange={(v) => update(g.key, "status", v)}
                        options={opts(GATE_STATUSES)} placeholder="" />
              </Field>
              <Field label="Evidence ref" htmlFor={`${base}-ev`} error={evidence} className="lg:col-span-2">
                <input id={`${base}-ev`} className={FORM_CONTROL_CLASS} value={entry.evidence_ref || ""} placeholder={g.example}
                       aria-invalid={evidence ? true : undefined}
                       onChange={(e) => update(g.key, "evidence_ref", e.target.value)} maxLength={1000} />
                <PickFromRegistry gate={g} refs={refs} onPick={(v) => update(g.key, "evidence_ref", v)} />
              </Field>
              <Field label="Notes" htmlFor={`${base}-notes`} className="sm:col-span-2 lg:col-span-3">
                <input id={`${base}-notes`} className={FORM_CONTROL_CLASS} value={entry.notes || ""}
                       onChange={(e) => update(g.key, "notes", e.target.value)} />
              </Field>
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
      setError(err?.message || "Couldn't save the availability version.");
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
        <Field label="Jurisdiction" htmlFor={`${base}-j`} required>
          {existing ? (
            <input id={`${base}-j`} className={FORM_CONTROL_CLASS} value={existing.jurisdiction_code || existing.jurisdiction_id} disabled />
          ) : (
            <Select id={`${base}-j`} value={form.jurisdiction_id} onChange={set("jurisdiction_id")} required placeholder="Choose…"
                    options={jurisdictions.map((j) => ({ value: j.id, label: `${j.code} — ${j.name}` }))} />
          )}
        </Field>
        <Field label="Tax type" htmlFor={`${base}-t`} required>
          {existing ? (
            <input id={`${base}-t`} className={FORM_CONTROL_CLASS} value={existing.tax_type || existing.tax_type_id} disabled />
          ) : (
            <Select id={`${base}-t`} value={form.tax_type_id} onChange={set("tax_type_id")} required placeholder="Choose…"
                    options={taxTypes.map((t) => ({ value: t.id, label: `${t.code} — ${t.name}` }))} />
          )}
        </Field>
        <Field label="Transaction class" htmlFor={`${base}-c`} required>
          <Select id={`${base}-c`} value={form.transaction_class} onChange={set("transaction_class")}
                  options={TRANSACTION_CLASSES.map((v) => ({ value: v, label: TRANSACTION_CLASS_LABELS[v] }))}
                  placeholder="" disabled={Boolean(existing)} />
          <ClassSupport jurisdictionId={form.jurisdiction_id} taxTypeId={form.tax_type_id} value={form.transaction_class} />
        </Field>
        <Field label="Mode" htmlFor={`${base}-m`} required>
          <Select id={`${base}-m`} value={form.mode} onChange={set("mode")} options={opts(MODES)} placeholder="" />
        </Field>
      </FormGrid>
      <label className={`flex items-center gap-2 text-sm ${STRONG}`}>
        <input type="checkbox" checked={Boolean(form.tenant_config_permitted)} onChange={set("tenant_config_permitted")} />
        Tenants may configure their own approved rate here (needs gate 01 PASSED)
      </label>
      <GateEditor mode={form.mode} gates={form.gates} onChange={(gates) => setForm((f) => ({ ...f, gates }))} />
      <Field label="Notes" htmlFor={`${base}-n`}>
        <textarea id={`${base}-n`} rows={2} className={FORM_CONTROL_CLASS} value={form.notes} onChange={set("notes")} />
      </Field>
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

function AvailabilityDetail({ version, user, onChanged, onEdit }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [reasonFor, setReasonFor] = useState(null);
  const [publishing, setPublishing] = useState(false);
  const stepUp = useStepUp();
  const fallback = approveBlockedReason(user, version);
  const verdict = useApprovalVerdict("market_availability", version, fallback);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const canApprove = canApproveTaxRegistry(platformRolesOf(user));
  const s = version.status;

  const act = async (key, fn) => {
    setBusy(key);
    setError(null);
    try {
      const result = await fn();
      if (result) onChanged(result);
    } catch (err) {
      setError(err?.message || "The action failed.");
    } finally {
      setBusy(null);
    }
  };
  const withdraw = useWithdraw({ version, editable: EDITABLE, canWrite, user, noun: "availability version",
    onWithdraw: (reason) => act("withdraw", () => availabilityAction(version.id, "withdraw", { reason })) });

  return (
    <>
      <InlineError message={error} />
      <WithdrawnNote version={version} />
      <AvailabilityFacts version={version} />
      <ValidationList title="Validation errors" items={version.validation_errors} />
      <ScheduleInfo version={version} />
      <CancelSchedule version={version} kind="market_availability" user={user} stepUp={stepUp} onChanged={onChanged} />
      <RollbackControls kind="market_availability" version={version} user={user} stepUp={stepUp} onChanged={onChanged} />
      <GateList version={version} />
      <div>
        <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>History</h3>
        <VersionTimeline version={version} />
      </div>
      <ActionBar busyKey={busy} actions={[
        { key: "edit", label: "Amend", hidden: !canWrite || !EDITABLE.includes(s), onClick: onEdit },
        { key: "validate", label: "Validate", hidden: !canWrite || !EDITABLE.includes(s),
          onClick: () => act("validate", () => availabilityAction(version.id, "validate")) },
        { key: "submit", label: "Submit for approval", variant: "primary", hidden: !canWrite || s !== "VALIDATED",
          onClick: () => setReasonFor("submit") },
        { key: "approve", label: "Approve", variant: "primary", hidden: !canApprove || s !== "IN_APPROVAL",
          reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading,
          onClick: () => setReasonFor("approve") },
        { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL", onClick: () => setReasonFor("reject") },
        { key: "publish", label: "Publish", variant: "primary", hidden: !canApprove || s !== "APPROVED", reason: fallback,
          onClick: () => setPublishing(true) },
        withdraw.action,
      ]} />
      {withdraw.modal}
      <PublishModal open={publishing} version={version} noun="availability version" busy={false} error={null}
                    onCancel={() => setPublishing(false)}
                    onSubmit={(when) => { setPublishing(false);
                      act("publish", () => stepUp.run((body) => availabilityAction(version.id, "publish", { ...when, ...body }))); }} />
      <ReasonModal open={Boolean(reasonFor)} busy={false} error={null}
                   minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
                   title={{ reject: "Reject this availability version", approve: "Approve this availability version" }[reasonFor] || "Submit for approval"}
                   description={reasonFor === "approve" ? "Check the details, the regression run and the retroactive preview on this page first. Approving needs MFA." : undefined}
                   submitLabel={{ reject: "Reject", approve: "Approve" }[reasonFor] || "Submit"} onCancel={() => setReasonFor(null)}
                   onSubmit={(reason) => { const action = reasonFor; setReasonFor(null);
                     act(action, () => (action === "approve"
                       ? stepUp.run((body) => availabilityAction(version.id, "approve", { reason, ...body }))
                       : availabilityAction(version.id, action, { reason }))); }} />
      <EvidenceExport noun="market availability" filename={`tax-evidence-market_availability-${version.id}`}
                      fetchBundle={(format) => getEvidenceBundle("market_availability", version.id, format)} />
      {stepUp.modal}
    </>
  );
}

export default function MarketAvailabilityScreen({ user }) {
  const [status, setStatus] = useState("");
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const list = useCursorList(({ cursor }) => listMarketAvailability({ status: apiEnum(status) || undefined,
    includeWithdrawn: showWithdrawn, cursor }), [status, showWithdrawn]);
  const [open, setOpen] = useState(null);
  const [form, setForm] = useState(null);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const [country, setCountry] = useState("");
  const countryId = useId();
  const rows = useMemo(() => list.items.filter((r) => !country || countryOfJurisdiction(r.jurisdiction_code) === country), [list.items, country]);

  const columns = [
    { key: "id", label: "#" },
    { key: "country", label: "Country", render: (r) => (
      <CountryCell code={countryOfJurisdiction(r.jurisdiction_code)}
                   sub={r.jurisdiction_code && r.jurisdiction_code !== countryOfJurisdiction(r.jurisdiction_code) ? r.jurisdiction_code : null} />
    ) },
    { key: "market", label: "Market", render: (r) => `${r.jurisdiction_code} · ${r.tax_type}` },
    { key: "transaction_class", label: "Class", render: (r) => <span className="block min-w-[12rem]"><ClassLabel value={r.transaction_class} /></span> },
    { key: "mode", label: "Mode", render: (r) => humanize(r.mode) },
    { key: "gates", label: "Gates passed", render: (r) => `${GATES.filter((g) => r.gates?.[g.key]?.status === "PASSED").length} of 7` },
    { key: "status", label: "Status", render: (r) => <TaxStatusBadge status={r.status} /> },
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
        <div className="flex flex-wrap items-end gap-2">
          <CountryFilter id={countryId} value={country} onChange={setCountry} codes={list.items.map((r) => countryOfJurisdiction(r.jurisdiction_code))} />
          <label className="w-48 text-sm">
            <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Status</span>
            <Select value={status} onChange={setStatus} options={opts(STATUSES)} placeholder="All statuses" aria-label="Filter by status" />
          </label>
          <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />
          {canWrite && <Button variant="primary" size="sm" icon={Plus} onClick={() => setForm({ existing: null })}>Draft availability</Button>}
        </div>
      </div>
      <InlineError message={list.error} />
      <TaxTable caption="Market availability versions" columns={columns} rows={rows} onOpen={setOpen}
                empty={country ? "No availability versions for this country (in the rows loaded)." : "No availability versions."} />
      <LoadMore list={list} noun="versions" />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer"
                   title={open && <AvailabilityTitle version={open} />} label={open ? availabilityLabel(open) : ""}>
        {open && <AvailabilityDetail version={open} user={user} onEdit={() => setForm({ existing: open })}
                                     onChanged={(updated) => { setOpen(updated); list.reload(); }} />}
      </DetailModal>
      <AvailabilityFormModal open={Boolean(form)} existing={form?.existing} onClose={() => setForm(null)}
                             onDone={(saved) => { setForm(null); if (open) setOpen(saved); list.reload(); }} />
    </section>
    </div>
  );
}
