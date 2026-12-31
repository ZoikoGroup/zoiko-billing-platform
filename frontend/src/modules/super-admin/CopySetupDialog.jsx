import { useEffect, useRef, useState } from "react";
import { Copy } from "lucide-react";

import { Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "../../components/billing-ui";
import { copySetup, listOrganizations, previewSetupCopy } from "../../service/commercialService";
import SmartReason from "../../components/SmartReason";

const n = (count, one, many) => `${count} ${count === 1 ? one : many}`;
const COUNTS = [["products", "product", "products"], ["product_plans", "product price plan", "product price plans"], ["subscription_plans", "subscription plan", "subscription plans"],
  ["categories", "category", "categories"], ["settings", "setting", "settings"], ["tax_code_requests", "tax code request", "tax code requests"]];
const countWords = (c) => COUNTS.filter(([k]) => c[k]).map(([k, one, many]) => n(c[k], one, many));
const NEVER = "Never copied: users, customers, invoices, payments, tax registrations and tax numbers, approvals, rollout state, logos and pictures, and history.";

/** Item 335: copy the setup of one group company to another. The preview shows counts and the names of settings, never prices or wording.
 *  The copy only goes ahead for the preview the person looked at. */
export default function CopySetupDialog({ targetId, onClose, onCopied }) {
  const [orgs, setOrgs] = useState(null);
  const [source, setSource] = useState("");
  const [target, setTarget] = useState(String(targetId || ""));
  const [preview, setPreview] = useState(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const latest = useRef(0);
  useEffect(() => {
    listOrganizations({ limit: 200 }).then((d) => setOrgs(d.organizations || [])).catch((e) => { setOrgs([]); setError(e?.message || "The organizations could not be loaded."); });
  }, []);
  const load = async () => {
    const mine = ++latest.current;
    setPreview(null);
    if (!source || !target || source === target) return;
    try { const p = await previewSetupCopy(Number(source), Number(target)); if (mine === latest.current) setPreview(p); }
    catch (e) { if (mine === latest.current) setError(e?.message || "The preview could not be loaded."); }
  };
  useEffect(() => { setError(null); load(); }, [source, target]); // eslint-disable-line react-hooks/exhaustive-deps
  const same = source && source === target;
  const words = preview ? countWords(preview.counts) : [];
  const submit = async () => {
    if (!preview || !words.length) return;
    if (reason.trim().length < 10) { setError("Say why you copy this setup, in at least 10 characters."); return; }
    setBusy(true); setError(null);
    try {
      const done = await copySetup({ source_id: Number(source), target_id: Number(target), reason: reason.trim(), mark: preview.mark });
      const c = countWords(done.counts);
      onCopied(`Copied to ${done.target.name}: ${c.join(", ")}.${done.counts.tax_code_requests ? " The tax codes wait for that organization's Finance Approver." : ""}`, done);
    } catch (e) { setError(e?.message || "Nothing was copied."); await load(); } finally { setBusy(false); }
  };
  const pick = (id, label, value, set, hint) => (
    <Field label={label} htmlFor={id} required hint={hint}>
      <select id={id} className={FORM_CONTROL_CLASS} value={value} disabled={!orgs} onChange={(e) => set(e.target.value)}>
        <option value="">{orgs ? "Choose an organization" : "Loading…"}</option>
        {(orgs || []).map((o) => <option key={o.id} value={o.id}>{o.organization_name} ({o.organization_code})</option>)}
      </select>
    </Field>
  );
  const there = preview ? COUNTS.filter(([k]) => preview.already_there[k]).map(([k, one, many]) => n(preview.already_there[k], one, many)) : [];
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={error} icon={Copy} title="Copy setup" submitLabel="Copy" submitIcon={Copy}
      submitDisabled={!preview || !words.length || busy} description="For companies in the same group. Choose both, look at the preview, then copy.">
      <FormGrid>
        {pick("copy-source", "Copy from", source, setSource)}
        {pick("copy-target", "Copy to", target, setTarget)}
      </FormGrid>
      {same ? <p role="alert" className="mt-3 text-sm font-medium text-red-700">Choose two different organizations.</p> : null}
      {source && target && !same && !preview && !error ? <p role="status" className="mt-3 text-sm text-slate-600">Loading the preview…</p> : null}
      {preview ? (
        <section aria-label="Preview" data-testid="copy-preview" className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-800">
          <p className="font-semibold">{words.length ? `Will be copied to ${preview.target.name}` : `Nothing to copy: ${preview.target.name} already has all of it.`}</p>
          {words.length ? <ul className="list-disc space-y-1 pl-5">{words.map((w) => <li key={w}>{w}</li>)}</ul> : null}
          {there.length ? <p>Left as it is, because it&apos;s already there: {there.join(", ")}.</p> : null}
          {preview.settings.length ? <p><strong>Settings that change in {preview.target.name}:</strong> {preview.settings.join(", ")}.</p> : null}
          {preview.held.length ? <div><p className="font-semibold">Not copied</p><ul className="list-disc space-y-1 pl-5">{preview.held.map((h) => <li key={h.label}><strong>{h.label}:</strong> {h.why}</li>)}</ul></div> : null}
          {preview.counts.tax_code_requests ? <p>Tax codes arrive as requests. The Finance Approver of {preview.target.name} approves or rejects them.</p> : null}
          {preview.without_tax_code ? <p>{n(preview.without_tax_code, "product arrives", "products arrive")} without a tax code. Choose one on the Products page afterwards.</p> : null}
          {preview.typed_rates ? <p className="rounded-lg border border-amber-300 bg-amber-50 p-2 text-amber-950">{n(preview.typed_rates, "product has", "products have")} a typed tax rate. It isn&apos;t copied, so set the tax in {preview.target.name} before invoicing.</p> : null}
          <p className="text-slate-600">{NEVER}</p>
        </section>
      ) : null}
      {preview && words.length ? (
        <div className="mt-4">
          <Field label="Reason" htmlFor="copy-reason" required hint="At least 10 characters. Kept in the audit history with both organizations.">
            <textarea id="copy-reason" rows={2} maxLength={500} className={FORM_CONTROL_CLASS} value={reason} onChange={(e) => setReason(e.target.value)} />
            <SmartReason ask={{ staff: true, action: "request", type: "setup_copy", ids: [Number(source), Number(target)] }} value={reason} onPick={setReason} />
          </Field>
        </div>
      ) : null}
    </FormModal>
  );
}
