import FullLabelSelect from "../../components/FullLabelSelect";
import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useId, useState } from "react";

import { Field, FORM_CONTROL_CLASS, FormModal } from "../../components/billing-ui";
import {
  ActionBar, InlineError, MUTED, PANEL, STRONG, TaxStatusBadge, formatDateTime, humanize, useStepUp, errorNode} from "./shared";
import { canManageCertification, TAX_PUBLISHER } from "./access";
import {
  createCertificationScope, getEnforcementModes, listCertificationScopes, listGrandfathers, setCertificationFlag,
  signCertificationGate, signGrandfather, transitionCertificationScope,
} from "./taxComplianceService";

import { hasAnyPlatformRole, platformRolesOf } from "../../config/roles";
/* Certification & Release (P0-10, Doc 03). One record per release scope with
 * the eight gates G1-G8 (evidence, expiry), the six capability flags (all OFF
 * until every gate is signed) and a GO / NO-GO decision. A release signatory
 * signs only the gates assigned to them; the tax publisher and auditor see the
 * register read-only. The backend enforces all of it. */

const FLAGS = ["PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED", "E_INVOICE", "REPORTING"];
const MODE_LABEL = { off: "Off", audit: "Audit only (logs, never blocks)", enforce: "Enforced (blocks)" };
const NEXT_STATE = { INVENTORY: "BUILD_READY", BUILD_READY: "TESTED", TESTED: "CERTIFIED", CERTIFIED: "PILOT_LIVE", PILOT_LIVE: "LIVE" };

function SignModal({ target, onClose, onSubmit, busy, error }) {
  const [result, setResult] = useState("PASS");
  const [evidence, setEvidence] = useState("");
  const [rationale, setRationale] = useState("");
  const [notes, setNotes] = useState("");
  const [expires, setExpires] = useState("");
  const id = useId();
  useEffect(() => { if (target) { setResult("PASS"); setEvidence(""); setRationale(""); setNotes(""); setExpires(""); } }, [target]);
  return (
    <FormModal open={Boolean(target)} onClose={onClose} busy={busy} error={errorNode(error)} submitLabel="Sign"
               title={target ? `Sign ${target.gate.gate}: ${target.gate.name}` : ""}
               description="Your decision is recorded with your name, the evidence and an expiry. It needs MFA."
               onSubmit={() => onSubmit({
                 result, evidence_ref: evidence.trim() || undefined, na_rationale: rationale.trim() || undefined,
                 notes: notes.trim() || undefined, expires_at: expires ? new Date(`${expires}T23:59:59Z`).toISOString() : undefined,
               })}>
      <Field label="Decision" htmlFor={`${id}-r`} required>
        <FullLabelSelect id={`${id}-r`} className={FORM_CONTROL_CLASS} value={result} onChange={(e) => setResult(e.target.value)}>
          {["PASS", "NOT_APPLICABLE", "FAIL", "BLOCKED"].map((r) => <option key={r} value={r}>{humanize(r)}</option>)}
        </FullLabelSelect>
      </Field>
      {result === "PASS" && (
        <Field label="Evidence reference" htmlFor={`${id}-e`} required>
          <input autoComplete="off" id={`${id}-e`} className={FORM_CONTROL_CLASS} value={evidence} onChange={(e) => setEvidence(e.target.value)} required />
        </Field>
      )}
      {result === "NOT_APPLICABLE" && (
        <Field label="Rationale" htmlFor={`${id}-n`} required hint="Only for a requirement that truly does not apply.">
          <textarea autoComplete="off" id={`${id}-n`} className={FORM_CONTROL_CLASS} rows={3} value={rationale} minLength={10}
                    onChange={(e) => setRationale(e.target.value)} required />
        </Field>
      )}
      {(result === "FAIL" || result === "BLOCKED") && (
        <Field label="Why" htmlFor={`${id}-w`} required>
          <textarea autoComplete="off" id={`${id}-w`} className={FORM_CONTROL_CLASS} rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} required />
        </Field>
      )}
      {(result === "PASS" || result === "NOT_APPLICABLE") && (
        <Field label="Approval expires on" htmlFor={`${id}-x`} hint="Default 90 days, at most 366.">
          <DateInput id={`${id}-x`} className={FORM_CONTROL_CLASS} value={expires} onChange={(e) => setExpires(e.target.value)} />
        </Field>
      )}
    </FormModal>
  );
}

function NewScopeModal({ open, onClose, onSubmit, busy, error }) {
  const [form, setForm] = useState({});
  const id = useId();
  useEffect(() => { if (open) setForm({ fx_policy: "none", document_capability: "none" }); }, [open]);
  const fields = [
    ["title", "Title"], ["seller_ref", "Seller reference (masked)"], ["registration_ref", "Registration reference (masked)", false],
    ["jurisdiction_code", "Jurisdiction"], ["scenario", "Supply and buyer scenario"], ["tax_route", "Tax route"],
    ["fx_policy", "FX policy", false], ["payment_model", "Payment model"], ["document_capability", "Document capability", false],
    ["pack_version", "Pack or provider version"],
    ["seller_entity_id", "Seller entity id (internal key from the DevOps inventory; never displayed)"],
    ["registration_entity_id", "Tax registration id (internal; leave empty for payment and export scopes)", false],
  ];
  return (
    <FormModal open={open} onClose={onClose} busy={busy} error={errorNode(error)} submitLabel="Register scope" title="Register a release scope"
               description="One record per scope. All six capability flags start OFF."
               onSubmit={() => onSubmit(Object.fromEntries(Object.entries(form).filter(([, v]) => String(v || "").trim())))}>
      {fields.map(([key, label, required = true]) => (
        <Field key={key} label={label} htmlFor={`${id}-${key}`} required={required}>
          <input autoComplete="off" id={`${id}-${key}`} className={FORM_CONTROL_CLASS} value={form[key] || ""} required={required}
                 onChange={(e) => setForm((f) => ({ ...f, [key]: e.target.value }))} />
        </Field>
      ))}
    </FormModal>
  );
}

/* R2-2: how each flag is enforced today. Changed only by a platform administrator (MFA step-up, reason, audited). */
function ModesPanel({ modes }) {
  if (!modes || modes.length === 0) return null;
  return (
    <div role="group" className="mb-4 rounded-xl border border-slate-200 p-3 dark:border-slate-700" aria-labelledby="cert-modes-title">
      <h3 id="cert-modes-title" className={`text-sm font-semibold ${STRONG}`}>Enforcement mode per capability flag</h3>
      <p className={`text-xs ${MUTED}`}>
        Read only here. Audit only records what would have been blocked and lets the request through. A platform administrator
        changes a mode under Platform, Certification modes (MFA, reason, audited).
      </p>
      <ul className="mt-2 flex flex-wrap gap-2">
        {modes.map((m) => (
          <li key={m.flag} className="rounded-lg border border-slate-200 px-2 py-1 text-xs dark:border-slate-700">
            <span className={STRONG}>{humanize(m.flag)}: {MODE_LABEL[m.mode] || m.mode}</span>
            {m.source === "env" && <span className="ml-1 font-semibold text-amber-700 dark:text-amber-300">(emergency override)</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

/* R2-2: signed exceptions. A grandfathered scope is never shown as certified; it needs two signatures (Tax Lead and a
 * G8 release signatory, different people) and lasts at most 90 days. */
function GrandfatherPanel({ items, role, hasG8, onSign, busy }) {
  if (!items || items.length === 0) return null;
  return (
    <div role="group" className="mb-4 rounded-xl border border-amber-300 p-3 dark:border-amber-700" aria-labelledby="cert-gf-title">
      <h3 id="cert-gf-title" className={`text-sm font-semibold ${STRONG}`}>Grandfathered scopes</h3>
      <p className={`text-xs ${MUTED}`}>Working under a signed exception, not certified. On expiry the normal gate result applies again.</p>
      <ul className="mt-2 space-y-1">
        {items.map((g) => (
          <li key={g.id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span className={STRONG}>
              {g.scope_title} · {g.jurisdiction_code} · {g.flags.map(humanize).join(", ")} ·{" "}
              <strong>{g.status === "ACTIVE" ? `${g.days_left} days left` : humanize(g.status)}</strong>
              <span className={MUTED}> · Tax Lead {g.publisher_signed ? "signed" : "not signed"} · G8 {g.signatory_signed ? "signed" : "not signed"}</span>
            </span>
            <span className="flex gap-3">
              {hasAnyPlatformRole(role, [TAX_PUBLISHER]) && !g.publisher_signed && (
                <button type="button" disabled={busy === `gf-${g.id}`} onClick={() => onSign(g, "publisher")}
                        aria-label={`Sign the exception for ${g.scope_title} as Tax Lead`}
                        className="inline-flex min-h-6 items-center font-semibold text-brand-700 underline dark:text-brand-300">Sign as Tax Lead</button>
              )}
              {hasG8 && !g.signatory_signed && (
                <button type="button" disabled={busy === `gf-${g.id}`} onClick={() => onSign(g, "signatory")}
                        aria-label={`Sign the exception for ${g.scope_title} as G8 signatory`}
                        className="inline-flex min-h-6 items-center font-semibold text-brand-700 underline dark:text-brand-300">Sign as G8</button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function GateTable({ scope, onSign }) {
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={`Release gates for ${scope.title} (scrollable)`}>
      <table className="w-full min-w-[640px] text-left text-sm">
        <caption className="sr-only">Release gates for {scope.title}</caption>
        <thead>
          <tr className={`border-b border-slate-200 text-xs uppercase tracking-wider dark:border-slate-700 ${MUTED}`}>
            <th scope="col" className="px-2 py-1.5">Gate</th><th scope="col" className="px-2 py-1.5">Result</th>
            <th scope="col" className="px-2 py-1.5">Evidence</th><th scope="col" className="px-2 py-1.5">Signed</th>
            <th scope="col" className="px-2 py-1.5">Expires</th><th scope="col" className="px-2 py-1.5"><span className="sr-only">Action</span></th>
          </tr>
        </thead>
        <tbody>
          {scope.gates.map((g) => (
            <tr key={g.gate} className="border-b border-slate-100 dark:border-slate-800">
              <td className={`px-2 py-1.5 ${STRONG}`}>{g.gate} · {g.name}</td>
              <td className="px-2 py-1.5">
                {g.expired ? <span className="font-semibold text-red-700 dark:text-red-300">Expired</span> : <TaxStatusBadge status={g.result} />}
              </td>
              <td className={`px-2 py-1.5 ${STRONG}`}>{g.evidence_ref || g.na_rationale || g.notes || "—"}</td>
              <td className={`px-2 py-1.5 ${MUTED}`}>{g.signed_at ? `${formatDateTime(g.signed_at)} · user #${g.signed_by}` : "—"}</td>
              <td className={`px-2 py-1.5 ${MUTED}`}>{g.expires_at ? formatDateTime(g.expires_at) : "—"}</td>
              <td className="px-2 py-1.5 text-right">
                {g.can_sign && (
                  <button type="button" onClick={() => onSign(scope, g)} aria-label={`Sign ${g.gate} for ${scope.title}`}
                          className="rounded-lg px-3 py-1 text-sm font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300">
                    Sign
                  </button>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function CertificationScreen({ user }) {
  const [data, setData] = useState({ items: [], my_gates: [] });
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(null);
  const [signing, setSigning] = useState(null);
  const [signError, setSignError] = useState(null);
  const [creating, setCreating] = useState(false);
  const [modes, setModes] = useState([]);
  const [grandfathers, setGrandfathers] = useState([]);
  const stepUp = useStepUp();
  const canManage = canManageCertification(platformRolesOf(user));

  const load = useCallback(async () => {
    try {
      setData(await listCertificationScopes());
      setError(null);
    } catch (err) {
      setError(err?.message || "Could not load the register.");
    }
    try {                                              // R2-2 panels: a failure here never hides the register
      const [m, g] = await Promise.all([getEnforcementModes(), listGrandfathers()]);
      setModes(m?.items || []);
      setGrandfathers(g?.items || []);
    } catch {
      setModes([]);
      setGrandfathers([]);
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const act = async (key, fn, doneText) => {
    setBusy(key);
    setError(null);
    setNotice(null);
    try {
      const result = await fn();
      if (result !== null) { if (doneText) setNotice(doneText); await load(); }
    } catch (err) {
      setError(err?.message || "The change failed.");
    } finally {
      setBusy(null);
    }
  };

  const submitSign = async (body) => {
    setSignError(null);
    try {
      const result = await stepUp.run((factor) => signCertificationGate(signing.scope.id, signing.gate.gate, { ...body, ...factor }));
      if (result) { setSigning(null); setNotice(`${signing.gate.gate} recorded for ${signing.scope.title}.`); await load(); }
    } catch (err) {
      setSignError(err?.message || "Signing failed.");
    }
  };

  const hasG8 = (data.my_gates || []).includes("G8");
  const signException = (g, role) => act(`gf-${g.id}`, () => stepUp.run((factor) => signGrandfather(g.id, role, factor)),
                                         "Signature recorded.");
  return (
    <section className={PANEL} aria-labelledby="cert-title">
      <div className="mb-3 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 id="cert-title" className={`text-lg font-bold ${STRONG}`}>Certification &amp; Release</h2>
          <p className={`text-sm ${MUTED}`}>
            A scope is GO only when all eight gates are passed (or signed not applicable) and no approval has expired.
            {canManage
              ? ` You can sign: ${(data.my_gates || []).join(", ") || "no gates assigned to you yet"}.`
              : " You have read-only access."}
          </p>
        </div>
        {canManage && <ActionBar actions={[{ key: "new-scope", label: "Register scope", variant: "primary", onClick: () => setCreating(true) }]} />}
      </div>
      <InlineError message={error} />
      {notice && <p role="status" className="mb-3 text-sm font-medium text-emerald-800 dark:text-emerald-200">{notice}</p>}
      <ModesPanel modes={modes} />
      <GrandfatherPanel items={grandfathers} role={platformRolesOf(user)} hasG8={hasG8} onSign={signException} busy={busy} />
      {data.items.length === 0 ? (
        <p className={`py-6 text-center text-sm ${MUTED}`}>No release scopes are registered yet.</p>
      ) : (
        <ul className="space-y-4">
          {data.items.map((scope) => (
            <li key={scope.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className={`font-semibold ${STRONG}`}>{scope.title}</h3>
                <span className="flex items-center gap-2">
                  <TaxStatusBadge status={scope.display_status || scope.state} />
                  <strong className={scope.decision === "GO" ? "text-emerald-800 dark:text-emerald-200" : "text-red-700 dark:text-red-300"}>
                    {scope.decision === "GO" ? "GO" : "NO-GO"}
                  </strong>
                </span>
              </div>
              <p className={`text-xs ${MUTED}`}>
                {scope.jurisdiction_code} · {scope.scenario} · route {scope.tax_route} · FX {scope.fx_policy} · payments {scope.payment_model} ·
                documents {scope.document_capability} · {scope.pack_version} · seller {scope.seller_ref}
              </p>
              {scope.decision !== "GO" && (
                <p className="mt-1 text-xs text-red-700 dark:text-red-300">
                  Blocking: {Object.entries(scope.blocking).map(([g, why]) => `${g} ${why}`).join(", ")}
                </p>
              )}
              <GateTable scope={scope} onSign={(s, g) => { setSignError(null); setSigning({ scope: s, gate: g }); }} />
              <div className="mt-2">
                <p className={`text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Capability flags (all start OFF)</p>
                <ul className="mt-1 flex flex-wrap gap-2">
                  {FLAGS.map((f) => (
                    <li key={f} className="flex items-center gap-2 rounded-lg border border-slate-200 px-2 py-1 text-xs dark:border-slate-700">
                      <span className={STRONG}>{humanize(f)}: {scope.effective_flags[f] ? "ON" : "OFF"}</span>
                      {hasG8 && (
                        <button type="button" className="font-semibold text-brand-700 underline dark:text-brand-300"
                                disabled={busy === `${scope.id}-${f}`}
                                aria-label={`Turn ${humanize(f)} ${scope.flags[f] ? "off" : "on"} for ${scope.title}`}
                                onClick={() => act(`${scope.id}-${f}`, () => stepUp.run((factor) =>
                                  setCertificationFlag(scope.id, f, { enabled: !scope.flags[f], ...factor })))}>
                          Turn {scope.flags[f] ? "off" : "on"}
                        </button>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
              {canManage && NEXT_STATE[scope.state] && (
                <div className="mt-2">
                  <ActionBar busyKey={busy} actions={[{
                    key: `state-${scope.id}`, label: `Move to ${humanize(NEXT_STATE[scope.state])}`,
                    onClick: () => act(`state-${scope.id}`, () => transitionCertificationScope(scope.id, { to_state: NEXT_STATE[scope.state] })),
                  }]} />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <SignModal target={signing} onClose={() => setSigning(null)} onSubmit={submitSign} busy={false} error={signError} />
      <NewScopeModal open={creating} onClose={() => setCreating(false)} busy={false} error={null}
                     onSubmit={(body) => { setCreating(false); act("create", () => createCertificationScope(body), "Scope registered with every flag OFF."); }} />
      {stepUp.modal}
    </section>
  );
}
