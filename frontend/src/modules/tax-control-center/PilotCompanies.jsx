import { useEffect, useId, useState } from "react";

import { Button, FORM_CONTROL_CLASS, Field, FormGrid } from "../../components/billing-ui";
import FullLabelSelect from "../../components/FullLabelSelect";
import { actionsChanged } from "../../service/myActionsService";
import { RELEASE_SIGNATORY, TAX_PUBLISHER, canManageCertification } from "./access";
import { addPilot, listPilotOrganizations, removePilot, signPilot } from "./pilotService";
import { useFocused } from "./SetupBundles";
import { InlineError, MUTED, PANEL, ReasonModal, STRONG, TaxStatusBadge, formatShortDate, useStepUp } from "./shared";
import SmartReason from "../../components/SmartReason";

/* Item 229 (29 Dec 2026): name and remove the pilot company of a country. The existing two signatures stay: a Tax Publisher
 * and a release signatory holding G8, two different people, each with their own code. A name without both does nothing. */

const ADD_MIN = 10, REMOVE_MIN = 5;                            // what the server asks for

function PilotRow({ pilot: p, focused, roles, me, busy, onSign, onRemove }) {
  const ref = useFocused(focused);
  const has = (role) => roles.some((r) => String(r).toLowerCase() === role);
  const signedByMe = me != null && [p.publisher_signed_by, p.signatory_signed_by].includes(me);
  const open = p.status === "AWAITING_SIGNATURE" && !signedByMe;
  const asPublisher = open && !p.publisher_signed && has(TAX_PUBLISHER), asSignatory = open && !p.signatory_signed && has(RELEASE_SIGNATORY);
  const missing = [!p.publisher_signed && "a Tax Publisher", !p.signatory_signed && "a release signatory holding G8"].filter(Boolean);
  return (
    <li ref={ref} tabIndex={-1} data-testid={`pilot-${p.id}`} className={`rounded-xl border p-3 focus:outline-none ${focused ? "border-brand-600 ring-2 ring-brand-600" : "border-slate-200 dark:border-slate-700"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className={`min-w-0 break-words font-semibold ${STRONG}`}>{p.organization_name || `Organization ${p.organization_id}`}</span><TaxStatusBadge status={p.status} />
      </div>
      <p className={`text-xs ${MUTED}`}>{p.scope_title ? `${p.scope_title}. ` : ""}Named by {p.created_by_label || "an administrator"}{p.created_at ? `, ${formatShortDate(p.created_at.slice(0, 10))}` : ""}. {p.reason}</p>
      <p className="text-xs">Signed by: {[p.publisher_label, p.signatory_label].filter(Boolean).join(", ") || "nobody yet"}.
        {p.status === "AWAITING_SIGNATURE" && missing.length > 0 && <span className="font-medium"> Waiting for: {missing.join(" and ")}{signedByMe ? ", another person than you" : ""}.</span>}</p>
      <div className="mt-2 flex flex-wrap gap-2 empty:hidden">
        {asPublisher && <Button size="sm" variant="primary" disabled={busy} onClick={() => onSign(p, "publisher")}>Sign as Tax Publisher<span className="sr-only">: {p.organization_name}</span></Button>}
        {asSignatory && <Button size="sm" variant="primary" disabled={busy} onClick={() => onSign(p, "signatory")}>Sign as release signatory<span className="sr-only">: {p.organization_name}</span></Button>}
        {canManageCertification(roles) && <Button size="sm" disabled={busy} onClick={() => onRemove(p)}>Remove<span className="sr-only">: {p.organization_name}</span></Button>}
      </div>
    </li>
  );
}

export default function PilotCompanies({ pilots, scopes, place, roles, me, focus, onChanged }) {
  const id = useId();
  const stepUp = useStepUp();
  const manages = canManageCertification(roles);
  const [orgs, setOrgs] = useState([]);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ org: "", scope: "", reason: "" });
  const [removing, setRemoving] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  useEffect(() => {
    if (!adding) return undefined;
    let alive = true;
    listPilotOrganizations().then((r) => { if (alive) setOrgs(r.items || []); }).catch((e) => { if (alive) setError(e?.message || "Couldn't load the organizations."); });
    return () => { alive = false; };
  }, [adding]);
  const act = async (fn, text) => {
    setBusy(true); setError(null); setNotice(null);
    try { if (await stepUp.run(fn)) { setNotice(text); actionsChanged(); onChanged(); return true; } } catch (e) { setError(e?.message || "That didn't work."); } finally { setBusy(false); }
    return false;
  };
  const scope = form.scope || (scopes.length === 1 ? String(scopes[0].scope_id) : "");
  const why = !form.org ? "Choose an organization." : !scope ? "Choose what the pilot is for." : form.reason.trim().length < ADD_MIN ? `Type a reason of at least ${ADD_MIN} characters.` : null;
  const add = async (e) => {
    e.preventDefault();
    const ok = await act(() => addPilot(scope, { organization_id: Number(form.org), reason: form.reason.trim() }), "Named. It counts once a Tax Publisher and a release signatory holding G8 have signed.");
    if (ok) { setAdding(false); setForm({ org: "", scope: "", reason: "" }); }
  };
  return (
    <section className={PANEL} aria-label="Pilot organizations">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className={`text-base font-semibold ${STRONG}`}>Pilot organizations, {place}</h2>
        {manages && !adding && scopes.length > 0 && <Button size="sm" onClick={() => { setAdding(true); setError(null); setNotice(null); }}>Name a pilot company</Button>}
      </div>
      <InlineError message={error} />
      {notice && <p role="status" className="mt-2 rounded-lg bg-emerald-50 p-2 text-sm font-medium text-emerald-900">{notice}</p>}
      {manages && scopes.length === 0 && <p className={`text-sm ${MUTED}`}>A pilot company belongs to a certification scope, and {place} has none yet. Create the scope first.</p>}
      {adding && (
        <form onSubmit={add} aria-label="Name a pilot company" className="mt-3 space-y-3 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
          <FormGrid>
            <Field label="Organization" htmlFor={`${id}-org`} required>
              <FullLabelSelect id={`${id}-org`} className={FORM_CONTROL_CLASS} value={form.org} onChange={(e) => setForm({ ...form, org: e.target.value })}>
                <option value="">Choose an organization</option>
                {orgs.map((o) => <option key={o.id} value={o.id}>{o.name} ({o.code})</option>)}
              </FullLabelSelect>
            </Field>
            {scopes.length > 1 && (
              <Field label="For" htmlFor={`${id}-scope`} required>
                <FullLabelSelect id={`${id}-scope`} className={FORM_CONTROL_CLASS} value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value })}>
                  <option value="">Choose a scope</option>
                  {scopes.map((s) => <option key={s.scope_id} value={s.scope_id}>{s.title}</option>)}
                </FullLabelSelect>
              </Field>
            )}
          </FormGrid>
          <Field label="Reason (kept in the audit log)" htmlFor={`${id}-reason`} required>
            <input id={`${id}-reason`} autoComplete="off" className={FORM_CONTROL_CLASS} value={form.reason} onChange={(e) => setForm({ ...form, reason: e.target.value })} maxLength={2000} />
            <SmartReason ask={form.org && scope ? { staff: true, action: "request", type: "pilot_company", ids: [Number(form.org), Number(scope)] } : null} value={form.reason} onPick={(reason) => setForm((f) => ({ ...f, reason }))} />
          </Field>
          <div className="flex flex-wrap items-center gap-2">
            <Button type="submit" variant="primary" size="sm" disabled={busy || Boolean(why)} aria-describedby={why ? `${id}-why` : undefined}>Name the company</Button>
            <Button size="sm" onClick={() => setAdding(false)}>Cancel</Button>
            {why && <span id={`${id}-why`} className={`text-xs ${MUTED}`}>{why}</span>}
          </div>
        </form>
      )}
      {pilots.length === 0 ? <p className={`mt-2 text-sm ${MUTED}`}>No pilot tenants are named. Everyone is unchanged.</p> : (
        <ul className="mt-3 space-y-2 text-sm">
          {pilots.map((p) => <PilotRow key={p.id} pilot={p} focused={String(p.id) === String(focus)} roles={roles} me={me} busy={busy} onRemove={setRemoving}
            onSign={(x, role) => act((step) => signPilot(x.id, role, step), `Signed for ${x.organization_name}.`)} />)}
        </ul>
      )}
      {removing && (
        <ReasonModal open help={{ staff: true, action: "revoke", type: "pilot_company", ids: [removing.id] }} item={`${removing.organization_name} · ${removing.scope_title || place}`} title="Remove this pilot company" submitLabel="Remove" busy={busy} error={null} minLength={REMOVE_MIN}
          description="It stops being a pilot at once. Naming it again needs both signatures again." onCancel={() => setRemoving(null)}
          onSubmit={(reason) => { const p = removing; setRemoving(null); act(() => removePilot(p.id, reason), `Removed ${p.organization_name}.`); }} />
      )}
      {stepUp.modal}
    </section>
  );
}
