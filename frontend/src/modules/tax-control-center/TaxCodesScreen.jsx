import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Lock, Plus } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { platformRolesOf } from "../../config/roles";
import useMediaQuery from "../../hooks/useMediaQuery";
import { approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  draftTaxCodeSet, fetchAllPages, getEvidenceBundle, listTaxCodeSets, removeTaxCode, taxCodeSetAction, upsertTaxCode,
} from "./taxRegistryService";
import { codesItem } from "./itemLabels";
import {
  DECISION_REASON_MIN, DefinitionList, DetailModal, EvidenceExport, InlineError, MUTED, PANEL, ReasonModal,
  STRONG, TaxStatusBadge, TaxTable, ValidationList, VersionTimeline, apiEnum, errorNode, formatShortDateTime,
  ShowWithdrawn, WithdrawnNote, humanize, useApprovalVerdict, usePeopleNames, useStepUp, useSuccessToast, useWithdraw,
} from "./shared";
import {
  ACTION_HELP, BY, GuideBar, GuidedField, GuideLayout, LAST_CHANGE, REJECT_START, STEP_CARDS, needsMyAction, plainError,
  useActions, useListTools, useOpenFromLink, versionDone, withHelp,
} from "./guide";
import { plainProblems } from "./plainText";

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
  { what: "Add at least one tax code.", role: "maker" },
  { what: "Validate the set.", role: "maker" },
  { what: "Submit it for approval, with a reason.", role: "maker" },
  { what: "Check the codes, then approve or reject the set with a reason.", role: "checker" },
  { what: "Publish it, with a reason. Tenants can use the codes only after this.", role: "checker" },
];
const FAILED_NEXT = { what: "Correct the codes listed below, then validate the set again.", role: "maker" };
const DONE = versionDone("tax_code_set", { publish: () => "Published. Tenants can use these codes now.", add: () => `Code saved. Next: Validate. ${BY.maker}`, remove: () => `Code removed. Next: Validate. ${BY.maker}` });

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

function WideCodesTable({ set, onEdit, onRemove, busy }) {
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
                  <CodeButtons code={c} onEdit={onEdit} onRemove={onRemove} busy={busy} />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* Below 1024px a wide table would scroll sideways: the same facts as cards. */
export function CodesTable(props) {
  const narrow = useMediaQuery("(max-width: 1023.98px)");
  if (!props.set.codes.length) return <p className={`text-sm ${MUTED}`}>No codes in this set yet.</p>;
  return narrow ? <CodeCards {...props} /> : <WideCodesTable {...props} />;
}

function CodeButtons({ code, onEdit, onRemove, busy }) {
  return (
    <span className="flex gap-2">
      <Button size="sm" className="max-lg:min-h-11" title="Change its label, supply type or rate band. The set has to be validated again." aria-label={`Edit ${code.code}`} onClick={() => onEdit(code)}>Edit</Button>
      <Button size="sm" className="max-lg:min-h-11" title="Takes the code out of this draft. You can add it again." aria-label={`Remove ${code.code}`} loading={busy === `remove-${code.code}`}
              onClick={() => onRemove(code)}>Remove</Button>
    </span>
  );
}

function CodeCards({ set, onEdit, onRemove, busy }) {
  return (
    <ul className="space-y-3" aria-label={`Codes in ${set.code} v${set.version}`}>
      {set.codes.map((c) => (
        <li key={c.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
          <p className={`break-words text-sm font-semibold ${STRONG}`}>{c.code}</p>
          <p className={`break-words text-sm ${STRONG}`}>{c.name}</p>
          {c.description && <p className={`text-xs ${MUTED}`}>{c.description}</p>}
          <p className={`mt-1 text-xs ${MUTED}`}>{humanize(c.supply_category)} · {bandLabel(c.registry_product_scope)}{c.parent_code ? ` · parent ${c.parent_code}` : ""}</p>
          {onEdit && <div className="mt-2"><CodeButtons code={c} onEdit={onEdit} onRemove={onRemove} busy={busy} /></div>}
        </li>
      ))}
    </ul>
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
      setError(plainError(err, "Couldn't draft the set."));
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
      <GuidedField label="Notes" htmlFor={notesId} hint="For the approver: what this version is for, the country, and the official source you used.">
        <textarea autoComplete="off" id={notesId} className={FORM_CONTROL_CLASS} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </GuidedField>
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
      setError(plainError(err, "Couldn't save the code."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)}
               title={existing ? `Edit code ${existing.code}` : "Add code"} submitLabel={existing ? "Save code" : "Add code"}
               description={set ? `In ${set.code} v${set.version}. Saving makes the set a draft again, so validate it afterwards.` : ""}>
      <FormGrid>
        <GuidedField label="Code" htmlFor={`${base}-code`} required hint="Saved in capitals. It can't be renamed later.">
          <input id={`${base}-code`} className={FORM_CONTROL_CLASS} value={form.code} maxLength={50} required
                 disabled={Boolean(existing)} autoComplete="off" onChange={put("code")} />
        </GuidedField>
        <GuidedField label="Label" htmlFor={`${base}-name`} required hint="Tenants see this when they choose a code for a product.">
          <input autoComplete="off" id={`${base}-name`} className={FORM_CONTROL_CLASS} value={form.name} maxLength={255} required onChange={put("name")} />
        </GuidedField>
        <GuidedField help="What is sold: services, digital services or goods. The rule pack treats them differently." label="Supply type" htmlFor={`${base}-supply`} required>
          <Select id={`${base}-supply`} value={form.supply_category} onChange={put("supply_category")} options={SUPPLY_TYPES}
                  placeholder="Choose…" required />
        </GuidedField>
        <GuidedField help="The kind of rate, such as general, reduced or zero." label="Rate band" htmlFor={`${base}-band`} required hint="Which published rate is used. The percentage comes from Rates.">
          <Select id={`${base}-band`} value={form.registry_product_scope} onChange={put("registry_product_scope")} options={bands}
                  placeholder="Choose…" required />
        </GuidedField>
        <GuidedField help="Groups this code under another one. It only affects how the list reads." label="Parent code (optional)" htmlFor={`${base}-parent`}>
          <Select id={`${base}-parent`} value={form.parent_code} onChange={put("parent_code")} options={parents} placeholder="None" />
        </GuidedField>
      </FormGrid>
      {form.supply_category === "DIGITAL" && form.registry_product_scope && form.registry_product_scope !== "GENERAL" && (
        <p role="note" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          UK rule pack v3 taxes digital services only at the general rate. UK invoices with this code would be held.
        </p>
      )}
      <GuidedField label="Description (optional)" htmlFor={`${base}-description`} hint="For example what it covers and the official source.">
        <textarea autoComplete="off" id={`${base}-description`} className={FORM_CONTROL_CLASS} rows={2} value={form.description} onChange={put("description")} />
      </GuidedField>
    </FormModal>
  );
}

const REASON_TITLES = { submit: "Submit for approval", approve: "Approve this tax-code set", reject: "Reject this tax-code set",
                        publish: "Publish this tax-code set" };
const REASON_LABELS = { submit: "Submit", approve: "Approve", reject: "Reject", publish: "Publish" };
const STEP_UP_ACTIONS = ["approve", "publish"];

function SetDetail({ set, published, user, onChanged, onCode, highlight }) {
  const toast = useSuccessToast();
  const actions = useActions({ onDone: (r) => onChanged(r), toast, done: (key, r) => DONE(key.startsWith("remove") ? "remove" : key, r) });
  const { act, busy, asking: reasonFor } = actions;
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
  const next = ended ? { what: s === "REJECTED" ? "Nothing: it was rejected. Draft a new set if needed." : "Nothing: it was withdrawn." }
    : step === 5 ? { what: s === "ACTIVE" ? "Nothing: tenants use these codes now." : "Nothing: a newer set replaced it." } : s === "VALIDATION_FAILED" ? FAILED_NEXT : NEXT[step];
  const by = (id) => (id == null ? "the system" : nameOf(id));
  const done = {
    0: { by: by(set.created_by_user_id), at: set.created_at }, 1: set.validated_at && { at: set.validated_at },
    2: set.submitted_at && { by: by(set.maker_user_id), at: set.submitted_at }, 3: set.approved_at && { by: by(set.checker_user_id), at: set.approved_at },
    4: set.published_at && { by: by(set.publisher_user_id), at: set.published_at },
  };
  const primary = (n) => (step === n ? "primary" : "secondary");

  const withdraw = useWithdraw({ version: set, kind: "tax_code_set", item: codesItem(set), editable: EDITABLE, canWrite, user, noun: "tax-code set", actions,
    onWithdraw: (reason) => act("withdraw", () => taxCodeSetAction(set.id, "withdraw", { reason }), reason) });

  return (
    <GuideLayout footerTestId="code-set-footer">
      <GuideBar cards={STEP_CARDS.codes} error={actions.error} testId="code-set-actions" steps={STEPS} current={step} done={done} label="Steps for this tax-code set" next={next} version={set} user={user}
        ended={ended} highlight={highlight} busyKey={busy} actions={withHelp("codes", [
          { key: "add", label: "Add code", variant: primary(0), hidden: !editable, onClick: () => onCode(null) },
          { key: "validate", label: "Validate", variant: primary(1), hidden: !editable,
            onClick: () => act("validate", () => taxCodeSetAction(set.id, "validate")) },
          { key: "submit", label: "Submit for approval", variant: primary(2), hidden: !canWrite || s !== "VALIDATED",
            onClick: () => actions.ask("submit") },
          { key: "approve", label: "Approve", variant: primary(3), hidden: !canApprove || s !== "IN_APPROVAL",
            reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading, onClick: () => actions.ask("approve") },
          { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL",
            reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading, onClick: () => actions.ask("reject", { text: REJECT_START, mustAdd: true }) },
          { key: "publish", label: "Publish", variant: primary(4), hidden: !canApprove || s !== "APPROVED", reason: blocked,
            onClick: () => actions.ask("publish") },
          withdraw.action,
        ])} />
      <WithdrawnNote version={set} />
      <ValidationList title="Errors" items={plainProblems(set.validation_errors)} />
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
        {...actions.dialog} help={["submit", "approve", "publish"].includes(reasonFor) ? { staff: true, action: reasonFor, type: "tax_code_set", ids: [set.id] } : null} item={codesItem(set)} busy={false}
        minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
        title={REASON_TITLES[reasonFor] || ""} submitLabel={REASON_LABELS[reasonFor] || "Submit"}
        description={STEP_UP_ACTIONS.includes(reasonFor) ? `Check every code, supply type and rate band first. This needs MFA. ${ACTION_HELP.codes[reasonFor]}` : ACTION_HELP.codes[reasonFor]}
        onCancel={actions.stopAsking}
        onSubmit={(reason) => { const action = reasonFor; actions.stopAsking();
          act(action, () => (STEP_UP_ACTIONS.includes(action)
            ? stepUp.run((body) => taxCodeSetAction(set.id, action, { reason, ...body }))
            : taxCodeSetAction(set.id, action, { reason })), reason); }}
      >
        {STEP_UP_ACTIONS.includes(reasonFor) && <RemovedWarning codes={codeChanges(set, published).removed} />}
      </ReasonModal>
      {withdraw.modal}
      {stepUp.modal}
      {toast.element}
    </GuideLayout>
  );
}

export default function TaxCodesScreen({ user }) {
  const [sets, setSets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(null);
  const [drafting, setDrafting] = useState(false);
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const [saves, setSaves] = useState(0);
  const [codeForm, setCodeForm] = useState(null);      // { existing } while the code form is open
  const nameOf = usePeopleNames();
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));

  // Every page, withdrawn sets included: the next version number and the published set must not depend on what is shown.
  const load = useCallback(async () => {
    try {
      setSets(await fetchAllPages(({ cursor }) => listTaxCodeSets({ cursor, includeWithdrawn: true })));
      setError(null);
    } catch (err) {
      setError(plainError(err, "Couldn't load the tax-code sets."));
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

  useOpenFromLink(sets, setOpen);
  const tools = useListTools({
    items: rows, noun: "tax-code sets", needsMe: needsMyAction(user),
    searchText: (r) => `${r.code} v${r.version} ${r.codes.map((c) => `${c.code} ${c.name}`).join(" ")} ${nameOf(r.created_by_user_id) || "System"} ${r.notes || ""}`,
    more: <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />,
  });

  const columns = [
    { key: "set", label: "Set", heading: true, sort: "text", sortValue: (r) => `${r.code} v${r.version}`, render: (r) => <span className="whitespace-nowrap font-semibold">{r.code} v{r.version}</span> },
    { key: "codes", label: "Codes", sort: "number", sortValue: (r) => r.codes.length, render: (r) => (r.codes.length
      ? <span className="line-clamp-2 max-w-[24rem] break-words" title={r.codes.map((c) => c.code).join(", ")}>{r.codes.length}: {r.codes.map((c) => c.code).join(", ")}</span>
      : <span className={MUTED}>None yet</span>) },
    { key: "status", label: "Status", sort: "status", render: (r) => <TaxStatusBadge status={r.status} /> },
    { key: "by", label: "Drafted by", sort: "text", sortValue: (r) => nameOf(r.created_by_user_id) || "System", render: (r) => nameOf(r.created_by_user_id) || "System" },
    { key: "published", label: "Published", sort: "date", sortValue: (r) => r.published_at, render: (r) => (r.published_at ? formatShortDateTime(r.published_at) : <span className={MUTED}>Not published</span>) },
    LAST_CHANGE,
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
          {canWrite && (
            <Button variant="primary" size="sm" className="max-sm:min-h-11" title="Starts the next version with the codes tenants use now. Nothing changes for them until it is published." icon={Plus} disabled={loading || Boolean(error) || Boolean(stillOpen)}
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
      {tools.toolbar}
      <TaxTable caption="Tax-code sets" sortName="tax-codes" columns={columns} rows={tools.rows} onOpen={setOpen} cards
                empty={loading ? "Loading…" : tools.active ? "No tax-code sets match these filters." : error ? "The sets could not be loaded." : "No tax-code sets yet."} />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer" title={open && <SetTitle set={open} />}
                   label={open ? `Tax-code set ${open.code} v${open.version}` : ""}>
        {open && <SetDetail key={open.id} highlight={saves} set={open} published={published} user={user} onChanged={changed}
                            onCode={(existing) => setCodeForm({ existing })} />}
      </DetailModal>
      <DraftSetModal open={drafting} sets={sets} onClose={() => setDrafting(false)}
                     onDone={(set) => { setDrafting(false); changed(set); }} />
      <CodeFormModal open={Boolean(codeForm)} set={open} existing={codeForm?.existing} onClose={() => setCodeForm(null)}
                     onDone={(set) => { setCodeForm(null); changed(set); setSaves((n) => n + 1); }} />
    </section>
  );
}
