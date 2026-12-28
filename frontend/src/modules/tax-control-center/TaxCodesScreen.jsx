import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Lock, Plus } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { platformRolesOf } from "../../config/roles";
import { approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  draftTaxCodeSet, fetchAllPages, getEvidenceBundle, listTaxCodeSets, removeTaxCode, taxCodeSetAction, upsertTaxCode,
} from "./taxRegistryService";
import {
  ActionBar, DECISION_REASON_MIN, DefinitionList, DetailModal, EvidenceExport, InlineError, MUTED, PANEL, ReasonModal,
  STRONG, StepLine, TaxStatusBadge, TaxTable, ValidationList, VersionTimeline, apiEnum, errorNode, formatShortDateTime,
  ShowWithdrawn, WithdrawnNote, humanize, useApprovalVerdict, usePeopleNames, useStepUp, useWithdraw,
} from "./shared";

/* P5 Tax codes: draft a tax-code set, add codes, validate, submit; a different Tax Publisher approves and publishes it.
 * There is ONE platform set, ZB-TC: tenants and the tax engine read only its published version (active_code_set in the
 * backend), so the name is fixed here. A code has no country and no source: the seller's rule pack and the published
 * rate decide the tax, and the legal source is held on the rate. */

export const PLATFORM_SET = "ZB-TC";
const EDITABLE = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED"];
const OPEN = [...EDITABLE, "IN_APPROVAL", "APPROVED"];
export const STEPS = ["Add codes", "Validate", "Submit for approval", "Approve", "Publish"];
const SUPPLY_TYPES = [
  { value: "SERVICES", label: "Services" },
  { value: "DIGITAL", label: "Digital services (for example SaaS)" },
  { value: "GOODS", label: "Goods" },
];
/** registry_product_scope: which published rate a rule pack looks up. */
export const RATE_BANDS = [
  { value: "GENERAL", label: "General (standard rate)" },
  { value: "REDUCED", label: "Reduced rate" },
  { value: "ZERO_RATED", label: "Zero rate" },
  { value: "EXEMPT", label: "Exempt" },
];
const bandLabel = (v) => RATE_BANDS.find((b) => b.value === v)?.label || humanize(v);

const NEXT = [
  { what: "Add at least one tax code.", who: "A Tax Reviewer" },
  { what: "Validate the set.", who: "A Tax Reviewer" },
  { what: "Submit it for approval, with a reason.", who: "A Tax Reviewer" },
  { what: "Check the codes, then approve or reject the set with a reason.", who: "A Tax Publisher who did not make it" },
  { what: "Publish it, with a reason. Tenants can use the codes only after this.", who: "A Tax Publisher who did not make it" },
];

/** Which of the 5 STEPS a set is on; 5 once it has been published. */
export function currentStep(set) {
  if (["ACTIVE", "SUPERSEDED", "ROLLED_BACK"].includes(set.status)) return 5;
  if (set.status === "APPROVED") return 4;
  if (set.status === "IN_APPROVAL") return 3;
  if (set.status === "VALIDATED") return 2;
  return set.codes?.length && set.status !== "VALIDATION_FAILED" ? 1 : 0;
}

const CONTENT = ["name", "description", "parent_code", "supply_category", "registry_product_scope"];

/** "ZB-TC v3", its status and how many codes it has (28 Dec 2026, item 64). */
export function SetTitle({ set }) {
  const n = (set.codes || []).length;
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <span>{set.code} v{set.version}</span>
      <TaxStatusBadge status={set.status} />
      <span className={`text-xs font-normal ${MUTED}`}>{n} code{n === 1 ? "" : "s"}</span>
    </span>
  );
}

/** What publishing `set` would change against the published set: { added, changed, removed } (codes). */
export function codeChanges(set, published) {
  const before = new Map((published?.codes || []).map((c) => [c.code, c]));
  const after = new Set(set.codes.map((c) => c.code));
  return {
    added: set.codes.filter((c) => !before.has(c.code)).map((c) => c.code),
    changed: set.codes.filter((c) => before.has(c.code)
      && CONTENT.some((k) => (before.get(c.code)[k] || null) !== (c[k] || null))).map((c) => c.code),
    removed: [...before.keys()].filter((code) => !after.has(code)),
  };
}

/** Codes that stop being offered: said in red wherever the set is approved or published. */
export function RemovedWarning({ codes }) {
  if (!codes?.length) return null;
  return (
    <p data-testid="removed-warning" className="flex items-start gap-2 rounded-lg border border-red-300 bg-red-50 p-3 text-sm font-semibold text-red-900 dark:border-red-700 dark:bg-red-950 dark:text-red-100">
      <AlertTriangle size={16} className="mt-0.5 shrink-0" aria-hidden="true" />
      <span>Removes {codes.join(", ")}. Tenants can no longer choose a removed code once this is published.</span>
    </p>
  );
}

/** What publishing this set changes for tenants: always shown, in the panel and to the approver (28 Dec 2026, item 46). */
export function SetComparison({ set, published }) {
  if (published && published.id === set.id) {
    return <p data-testid="code-changes" className={`text-sm ${MUTED}`}>This is the published version: tenants use these codes now.</p>;
  }
  const changes = codeChanges(set, published);
  const list = (codes) => codes.join(", ") || "none";
  return (
    <div className="space-y-2">
      <div data-testid="code-changes" className={`rounded-lg border border-slate-200 p-3 text-sm dark:border-slate-700 ${STRONG}`}>
        {published ? (
          <>
            <p className="font-semibold">Compared with the published version (v{published.version})</p>
            <p>Added: {list(changes.added)} · Changed: {list(changes.changed)} · Removed: {list(changes.removed)}</p>
          </>
        ) : <p className="font-semibold">First version: nothing published yet.</p>}
      </div>
      {OPEN.includes(set.status) && <RemovedWarning codes={changes.removed} />}
    </div>
  );
}

export function CodesTable({ set, onEdit, onRemove, busy }) {
  if (!set.codes.length) return <p className={`text-sm ${MUTED}`}>No codes in this set yet.</p>;
  const heads = ["Code", "Label", "Supply type", "Rate band", "Parent", ...(onEdit ? ["Actions"] : [])];
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`Codes in ${set.code} v${set.version}`}>
      <table className="min-w-full text-left text-sm">
        <caption className="sr-only">Codes in {set.code} v{set.version}</caption>
        <thead>
          <tr className={`border-b border-slate-200 text-xs uppercase dark:border-slate-700 ${MUTED}`}>
            {heads.map((h) => <th key={h} scope="col" className="px-2 py-1 font-semibold">{h}</th>)}
          </tr>
        </thead>
        <tbody>
          {set.codes.map((c) => (
            <tr key={c.id} className="border-b border-slate-100 dark:border-slate-800">
              <td className={`px-2 py-1 font-semibold ${STRONG}`}>{c.code}</td>
              <td className={`px-2 py-1 ${STRONG}`}>
                {c.name}{c.description && <span className={`block text-xs ${MUTED}`}>{c.description}</span>}
              </td>
              <td className={`px-2 py-1 ${STRONG}`}>{humanize(c.supply_category)}</td>
              <td className={`px-2 py-1 ${STRONG}`}>{bandLabel(c.registry_product_scope)}</td>
              <td className={`px-2 py-1 ${MUTED}`}>{c.parent_code || "—"}</td>
              {onEdit && (
                <td className="whitespace-nowrap px-2 py-1">
                  <span className="flex gap-2">
                    <Button size="sm" aria-label={`Edit ${c.code}`} onClick={() => onEdit(c)}>Edit</Button>
                    <Button size="sm" aria-label={`Remove ${c.code}`} loading={busy === `remove-${c.code}`}
                            onClick={() => onRemove(c)}>Remove</Button>
                  </span>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function DraftSetModal({ open, onClose, onDone, sets }) {
  const notesId = useId();
  const [notes, setNotes] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => { if (open) { setNotes(""); setError(null); } }, [open]);
  const mine = sets.filter((s) => s.code === PLATFORM_SET);
  const next = Math.max(0, ...mine.map((s) => Number(s.version) || 0)) + 1;
  const published = mine.find((s) => s.status === "ACTIVE");
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(await draftTaxCodeSet({ code: PLATFORM_SET, ...(notes.trim() ? { notes: notes.trim() } : {}) }));
    } catch (err) {
      setError(err?.message || "Couldn't draft the set.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)}
               title="Draft tax-code set" submitLabel="Draft set" icon={Plus}
               description="A draft is invisible to tenants until a second person approves and publishes it.">
      <DefinitionList rows={[
        ["Set name", PLATFORM_SET],
        ["Version", `v${next} (given by the system)`],
        ["Country", "All countries"],
        ["Starts with", published ? `The ${published.codes.length} code(s) of the published v${published.version}` : "No codes: nothing is published yet"],
      ]} />
      <p className={`text-sm ${MUTED}`}>
        There is one platform set for every country. The seller&apos;s country decides the rule pack and the rate, so a code
        says what is sold, not where.
      </p>
      <Field label="Notes" htmlFor={notesId} hint="For the approver: what this version is for, the country, and the official source you used.">
        <textarea id={notesId} className={FORM_CONTROL_CLASS} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </Field>
    </FormModal>
  );
}

const BLANK = { code: "", name: "", supply_category: "", registry_product_scope: "", parent_code: "", description: "" };

function CodeFormModal({ set, existing, open, onClose, onDone }) {
  const base = useId();
  const [form, setForm] = useState(BLANK);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!open) return;
    setError(null);
    setForm(existing ? Object.fromEntries(Object.keys(BLANK).map((k) => [k, existing[k] || ""])) : BLANK);
  }, [open, existing]);
  const put = (k) => (v) => setForm((f) => ({ ...f, [k]: v?.target ? v.target.value : v }));
  // A code copied from the published set may use another country's band (for example GST_FREE): keep it selectable.
  const bands = RATE_BANDS.some((b) => b.value === form.registry_product_scope) || !form.registry_product_scope
    ? RATE_BANDS : [...RATE_BANDS, { value: form.registry_product_scope, label: humanize(form.registry_product_scope) }];
  const parents = (set?.codes || []).filter((c) => c.code !== form.code).map((c) => ({ value: c.code, label: `${c.code} — ${c.name}` }));
  const submit = async () => {
    const code = form.code.trim().toUpperCase();
    if (!code || !form.name.trim() || !form.supply_category || !form.registry_product_scope) {
      setError("Fill in the code, label, supply type and rate band.");
      return;
    }
    if (!existing && set.codes.some((c) => c.code === code)) {
      setError(`${code} is already in this set. Use Edit on its row to change it.`);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      onDone(await upsertTaxCode(set.id, {
        code, name: form.name.trim(), supply_category: apiEnum(form.supply_category),
        registry_product_scope: form.registry_product_scope,
        ...(form.parent_code ? { parent_code: form.parent_code } : {}),
        ...(form.description.trim() ? { description: form.description.trim() } : {}),
      }));
    } catch (err) {
      setError(err?.message || "Couldn't save the code.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)}
               title={existing ? `Edit code ${existing.code}` : "Add code"} submitLabel={existing ? "Save code" : "Add code"}
               description={set ? `In ${set.code} v${set.version}. Saving returns the set to Pending review, so validate it again.` : ""}>
      <FormGrid>
        <Field label="Code" htmlFor={`${base}-code`} required hint="Saved in capitals. It can't be renamed later.">
          <input id={`${base}-code`} className={FORM_CONTROL_CLASS} value={form.code} maxLength={50} required
                 disabled={Boolean(existing)} autoComplete="off" onChange={put("code")} />
        </Field>
        <Field label="Label" htmlFor={`${base}-name`} required hint="Tenants see this when they choose a code for a product.">
          <input id={`${base}-name`} className={FORM_CONTROL_CLASS} value={form.name} maxLength={255} required onChange={put("name")} />
        </Field>
        <Field label="Supply type" htmlFor={`${base}-supply`} required>
          <Select id={`${base}-supply`} value={form.supply_category} onChange={put("supply_category")} options={SUPPLY_TYPES}
                  placeholder="Choose…" required />
        </Field>
        <Field label="Rate band" htmlFor={`${base}-band`} required hint="Which published rate is used. The percentage comes from Rates.">
          <Select id={`${base}-band`} value={form.registry_product_scope} onChange={put("registry_product_scope")} options={bands}
                  placeholder="Choose…" required />
        </Field>
        <Field label="Parent code (optional)" htmlFor={`${base}-parent`}>
          <Select id={`${base}-parent`} value={form.parent_code} onChange={put("parent_code")} options={parents} placeholder="None" />
        </Field>
      </FormGrid>
      {form.supply_category === "DIGITAL" && form.registry_product_scope && form.registry_product_scope !== "GENERAL" && (
        <p role="note" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          UK rule pack v3 taxes digital services only at the general rate. UK invoices with this code would be held.
        </p>
      )}
      <Field label="Description (optional)" htmlFor={`${base}-description`} hint="For example what it covers and the official source.">
        <textarea id={`${base}-description`} className={FORM_CONTROL_CLASS} rows={2} value={form.description} onChange={put("description")} />
      </Field>
    </FormModal>
  );
}

const REASON_TITLES = { submit: "Submit for approval", approve: "Approve this tax-code set", reject: "Reject this tax-code set",
                        publish: "Publish this tax-code set" };
const REASON_LABELS = { submit: "Submit", approve: "Approve", reject: "Reject", publish: "Publish" };
const STEP_UP_ACTIONS = ["approve", "publish"];

function SetDetail({ set, published, user, onChanged, onCode }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [reasonFor, setReasonFor] = useState(null);
  const stepUp = useStepUp();
  const nameOf = usePeopleNames();
  const blocked = approveBlockedReason(user, set);
  const verdict = useApprovalVerdict("tax_code_set", set, blocked);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const canApprove = canApproveTaxRegistry(platformRolesOf(user));
  const s = set.status;
  const editable = canWrite && EDITABLE.includes(s);
  const step = currentStep(set);
  const ended = s === "REJECTED" || s === "WITHDRAWN";
  const next = ended ? null : NEXT[step];
  const primary = (n) => (step === n ? "primary" : "secondary");

  const act = async (key, fn) => {
    setBusy(key);
    setError(null);
    try {
      const updated = await fn();
      if (updated) onChanged(updated);
    } catch (err) {
      setError(err?.message || "The action failed.");
    } finally {
      setBusy(null);
    }
  };
  const withdraw = useWithdraw({ version: set, editable: EDITABLE, canWrite, user, noun: "tax-code set",
    onWithdraw: (reason) => act("withdraw", () => taxCodeSetAction(set.id, "withdraw", { reason })) });

  return (
    <>
      <InlineError message={error} />
      <WithdrawnNote version={set} />
      <div className="space-y-3" data-testid="code-set-actions">
        {!ended && <StepLine steps={STEPS} current={step} label="Steps for this tax-code set" />}
        {next && (
          <p className={`text-sm ${STRONG}`} data-testid="next-step">
            <span className="font-semibold">Next:</span> {next.what} {next.who} can do this.
          </p>
        )}
        <ActionBar busyKey={busy} actions={[
          { key: "add", label: "Add code", variant: primary(0), hidden: !editable, onClick: () => onCode(null) },
          { key: "validate", label: "Validate", variant: primary(1), hidden: !editable,
            onClick: () => act("validate", () => taxCodeSetAction(set.id, "validate")) },
          { key: "submit", label: "Submit for approval", variant: primary(2), hidden: !canWrite || s !== "VALIDATED",
            onClick: () => setReasonFor("submit") },
          { key: "approve", label: "Approve", variant: primary(3), hidden: !canApprove || s !== "IN_APPROVAL",
            reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading, onClick: () => setReasonFor("approve") },
          { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL",
            reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading, onClick: () => setReasonFor("reject") },
          { key: "publish", label: "Publish", variant: primary(4), hidden: !canApprove || s !== "APPROVED", reason: blocked,
            onClick: () => setReasonFor("publish") },
          withdraw.action,
        ]} />
      </div>
      <ValidationList title="Errors" items={set.validation_errors} />
      <DefinitionList rows={[
        ["Set", `${set.code} v${set.version}`],
        ["Status", <TaxStatusBadge key="st" status={s} />],
        ["Drafted by", nameOf(set.created_by_user_id) || "System"],
        ["Submitted by", nameOf(set.maker_user_id) || "Not submitted"],
        ["Notes", set.notes || "None"],
      ]} />
      {set.code !== PLATFORM_SET && (
        <p role="note" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          Tenants and the tax engine read only the set named {PLATFORM_SET}. Publishing this set has no effect for them.
        </p>
      )}
      <SetComparison set={set} published={published} />
      <CodesTable set={set} busy={busy} onEdit={editable ? onCode : null}
                  onRemove={(c) => act(`remove-${c.code}`, () => removeTaxCode(set.id, c.code))} />
      <VersionTimeline version={set} />
      <EvidenceExport noun="tax-code set" filename={`tax-evidence-tax_code_set-${set.id}`}
                      fetchBundle={(format) => getEvidenceBundle("tax_code_set", set.id, format)} />
      <ReasonModal
        open={Boolean(reasonFor)} busy={busy === reasonFor} error={null}
        minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
        title={REASON_TITLES[reasonFor] || ""} submitLabel={REASON_LABELS[reasonFor] || "Submit"}
        description={STEP_UP_ACTIONS.includes(reasonFor) ? "Check every code, supply type and rate band first. This needs MFA." : undefined}
        onCancel={() => setReasonFor(null)}
        onSubmit={(reason) => { const action = reasonFor; setReasonFor(null);
          act(action, () => (STEP_UP_ACTIONS.includes(action)
            ? stepUp.run((body) => taxCodeSetAction(set.id, action, { reason, ...body }))
            : taxCodeSetAction(set.id, action, { reason }))); }}
      >
        {STEP_UP_ACTIONS.includes(reasonFor) && <RemovedWarning codes={codeChanges(set, published).removed} />}
      </ReasonModal>
      {withdraw.modal}
      {stepUp.modal}
    </>
  );
}

export default function TaxCodesScreen({ user }) {
  const [sets, setSets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(null);
  const [drafting, setDrafting] = useState(false);
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const [codeForm, setCodeForm] = useState(null);      // { existing } while the code form is open
  const nameOf = usePeopleNames();
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));

  // Every page, withdrawn sets included: the next version number and the published set must not depend on what is shown.
  const load = useCallback(async () => {
    try {
      setSets(await fetchAllPages(({ cursor }) => listTaxCodeSets({ cursor, includeWithdrawn: true })));
      setError(null);
    } catch (err) {
      setError(err?.message || "Couldn't load the tax-code sets.");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => sets.filter((s) => showWithdrawn || s.status !== "WITHDRAWN").sort((a, b) => b.id - a.id)
    .map((s) => ({ ...s, title: `${s.code} v${s.version}` })), [sets, showWithdrawn]);
  // One open set at a time: a second one would not hold the first one's codes and would replace them (item 46).
  const stillOpen = sets.filter((s) => s.code === PLATFORM_SET && OPEN.includes(s.status)).sort((a, b) => a.id - b.id)[0];
  const published = open && sets.find((s) => s.code === open.code && s.status === "ACTIVE");
  const changed = (updated) => { setOpen(updated); load(); };

  const columns = [
    { key: "set", label: "Set", render: (r) => <span className="whitespace-nowrap font-semibold">{r.code} v{r.version}</span> },
    { key: "codes", label: "Codes", render: (r) => (r.codes.length
      ? <span className="block max-w-[24rem] truncate" title={r.codes.map((c) => c.code).join(", ")}>{r.codes.length}: {r.codes.map((c) => c.code).join(", ")}</span>
      : <span className={MUTED}>None yet</span>) },
    { key: "status", label: "Status", render: (r) => <TaxStatusBadge status={r.status} /> },
    { key: "by", label: "Drafted by", render: (r) => nameOf(r.created_by_user_id) || "System" },
    { key: "published", label: "Published", render: (r) => (r.published_at ? formatShortDateTime(r.published_at) : <span className={MUTED}>Not published</span>) },
  ];

  return (
    <section className={PANEL} aria-labelledby="p5-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="p5-title" className={`text-lg font-bold ${STRONG}`}>Tax codes</h2>
          <p className={`text-sm ${MUTED}`}>
            Tenants map their products to the published codes. A draft set is never live until a second person approves it,
            here or in the <Link to="/super-admin/tax/inbox" className="underline">approvals inbox</Link>, and publishes it here.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />
          {canWrite && (
            <Button variant="primary" size="sm" icon={Plus} disabled={loading || Boolean(error) || Boolean(stillOpen)}
                    aria-describedby={stillOpen ? "why-draft-set" : undefined} onClick={() => setDrafting(true)}>
              Draft tax-code set
            </Button>
          )}
        </div>
      </div>
      {canWrite && stillOpen && (
        <p id="why-draft-set" data-testid="set-still-open" className={`mb-3 flex items-start gap-1.5 text-sm ${STRONG}`}>
          <Lock size={14} className="mt-0.5 shrink-0" aria-hidden="true" />
          <span>
            {stillOpen.code} v{stillOpen.version} is still open: add codes to it, or wait until it is published or rejected.{" "}
            <button type="button" className="font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300"
                    onClick={() => setOpen(stillOpen)}>
              Go to {stillOpen.code} v{stillOpen.version}
            </button>
          </span>
        </p>
      )}
      <InlineError message={error} />
      <TaxTable caption="Tax-code sets" columns={columns} rows={rows} onOpen={setOpen}
                empty={loading ? "Loading…" : error ? "The sets could not be loaded." : "No tax-code sets yet."} />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer" title={open && <SetTitle set={open} />}
                   label={open ? `Tax-code set ${open.code} v${open.version}` : ""}>
        {open && <SetDetail key={open.id} set={open} published={published} user={user} onChanged={changed}
                            onCode={(existing) => setCodeForm({ existing })} />}
      </DetailModal>
      <DraftSetModal open={drafting} sets={sets} onClose={() => setDrafting(false)}
                     onDone={(set) => { setDrafting(false); changed(set); }} />
      <CodeFormModal open={Boolean(codeForm)} set={open} existing={codeForm?.existing} onClose={() => setCodeForm(null)}
                     onDone={(set) => { setCodeForm(null); changed(set); }} />
    </section>
  );
}
