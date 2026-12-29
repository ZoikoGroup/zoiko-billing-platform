import DateInput from "../../components/DateInput";
import { useEffect, useState } from "react";
import { Link, Navigate } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { PageHeader } from "../../components/billing-ui";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { CERTIFICATION_READERS, canReadCertification } from "./access";
import { getFilingPreview, getPilotReconciliations, getPilotTenants, getReadiness } from "./pilotService";
import { InlineError, MUTED, PANEL, STRONG } from "./shared";

import { platformRolesOf } from "../../config/roles";
/* Pilot readiness, UK and Australia (Wave 1). Read-only. Every precondition with its status and owner, the pilot
 * tenant allow-list, the daily reconciliation, and a simulated filing preview. Nothing here approves, activates or
 * files anything. */

const COUNTRIES = ["UK", "AU"];
const STATUS_TEXT = { MET: "Met", NOT_MET: "Not met", PEOPLE_REQUIRED: "A person must sign" };

export default function PilotReadinessPage() {
  const user = getStoredUser();
  const allowed = canReadCertification(platformRolesOf(user));
  const [country, setCountry] = useState("UK");
  const [data, setData] = useState(null);
  const [tenants, setTenants] = useState([]);
  const [recs, setRecs] = useState([]);
  const [preview, setPreview] = useState(null);
  const [period, setPeriod] = useState({ start: "", end: "" });
  const [error, setError] = useState(null);
  useEffect(() => {
    if (!allowed) return undefined;
    let alive = true;
    setError(null);
    Promise.all([getReadiness(country), getPilotTenants(), getPilotReconciliations()])
      .then(([r, t, c]) => { if (alive) { setData(r); setTenants(t.items || []); setRecs(c.items || []); } })
      .catch((e) => alive && setError(e?.message || "Couldn't load pilot readiness."));
    return () => { alive = false; };
  }, [allowed, country]);
  if (!user) return <Navigate to="/login" replace />;
  if (!allowed) return <RoleAccessNotice title="Pilot readiness" roles={CERTIFICATION_READERS} />;
  const run = async (scopeId) => {
    setError(null);
    try { setPreview(await getFilingPreview(scopeId, period.start, period.end)); }
    catch (e) { setError(e?.message || "Couldn't build the preview."); }
  };
  return (
    <div className="space-y-5">
      <PageHeader title="Pilot readiness" subtitle="Wave 1: UK and Australia. Read-only. Readiness is information; it approves and activates nothing." />
      <InlineError message={error} />
      <div role="group" aria-label="Country" className="flex gap-2">
        {COUNTRIES.map((c) => (
          <button key={c} type="button" aria-pressed={country === c} onClick={() => setCountry(c)}
            className={`rounded-md border px-3 py-1 text-sm font-medium ${country === c ? "border-slate-900" : "border-slate-300"}`}>{c}</button>
        ))}
      </div>
      {data?.notice && <p className={`text-sm ${MUTED}`}>{data.notice}</p>}
      {data?.launch && <CountryLaunch launch={data.launch} />}
      {data?.no_scope && <p className={MUTED}>{data.no_scope}</p>}
      {(data?.items || []).map((s) => (
        <section key={s.scope_id} className={PANEL} aria-label={`Scope ${s.title}`}>
          <h2 className={`text-base font-semibold ${STRONG}`}>{s.title} <span className={`text-xs ${MUTED}`}>({s.state}) {s.met} of {s.total} met</span></h2>
          <table className="mt-2 w-full text-left text-sm">
            <caption className="sr-only">Pilot preconditions for {s.title}</caption>
            <thead><tr>
              <th scope="col" className={`py-1 pr-3 ${STRONG}`}>Precondition</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>Status</th>
              <th scope="col" className={`px-2 py-1 ${STRONG}`}>Owner</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>Detail</th></tr></thead>
            <tbody>
              {s.preconditions.map((p) => (
                <tr key={p.key} className="border-t border-slate-200 dark:border-slate-700">
                  <th scope="row" className={`py-1 pr-3 font-semibold ${STRONG}`}>{p.label}</th>
                  <td className="px-2 py-1">{STATUS_TEXT[p.status] || p.status}</td>
                  <td className="px-2 py-1">{p.owner_role}</td>
                  <td className="px-2 py-1">{p.detail || ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <label className={`text-sm ${STRONG}`}><span className="block">Period start</span>
              <DateInput compact className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={period.start} onChange={(e) => setPeriod({ ...period, start: e.target.value })} /></label>
            <label className={`text-sm ${STRONG}`}><span className="block">Period end</span>
              <DateInput compact className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={period.end} onChange={(e) => setPeriod({ ...period, end: e.target.value })} /></label>
            <button type="button" disabled={!period.start || !period.end} onClick={() => run(s.scope_id)}
              className="rounded-md border border-slate-300 px-3 py-1 text-sm font-medium">Preview filing period (simulation)</button>
          </div>
        </section>
      ))}
      {preview && (
        <section className={PANEL} aria-label="Filing preview">
          <p className="text-sm font-semibold text-red-700 dark:text-red-300">{preview.label}</p>
          <p className={`text-xs ${MUTED}`}>Box mapping: {preview.box_mapping.status}. {preview.period_start} to {preview.period_end}.</p>
          {Object.entries(preview.by_currency).map(([cur, v]) => (
            <p key={cur} className="text-sm">{cur}: {v.invoices} invoices, {v.credit_notes} credit notes; {Object.entries(v.boxes).map(([k, x]) => `${k} ${x ?? "not available"}`).join(", ")}</p>
          ))}
        </section>
      )}
      <section className={PANEL} aria-label="Pilot tenants">
        <h2 className={`text-base font-semibold ${STRONG}`}>Pilot tenants</h2>
        {tenants.length === 0 ? <p className={MUTED}>No pilot tenants are named. Everyone is unchanged.</p> : (
          <ul className="text-sm">{tenants.map((t) => <li key={t.id}>Scope {t.scope_id}, tenant {t.organization_id}: {t.status}</li>)}</ul>)}
      </section>
      <section className={PANEL} aria-label="Daily reconciliation">
        <h2 className={`text-base font-semibold ${STRONG}`}>Daily reconciliation</h2>
        {recs.length === 0 ? <p className={MUTED}>No reconciliation has run. It runs only for scopes that have pilot tenants.</p> : (
          <ul className="text-sm">{recs.map((r) => <li key={`${r.scope_id}-${r.day}`}>{r.day}, scope {r.scope_id}: {r.status}, {r.exceptions.length} exception(s)</li>)}</ul>)}
      </section>
    </div>
  );
}

/* UK Part D, D5: what must be done on Zoiko's side before the country is switched on. Read-only; approves nothing. */
function CountryLaunch({ launch }) {
  const done = launch.rows.filter((r) => r.done).length;
  return (
    <section className={PANEL} aria-label="Country launch" data-testid="country-launch">
      <h2 className={`text-base font-semibold ${STRONG}`}>Country launch: {launch.name} <span className={`text-xs ${MUTED}`}>{done} of {launch.rows.length} done</span></h2>
      <p className={`text-xs ${MUTED}`}>{launch.notice}</p>
      <table className="mt-2 w-full text-left text-sm">
        <caption className="sr-only">Country launch checklist for {launch.name}</caption>
        <thead><tr>
          <th scope="col" className={`py-1 pr-3 ${STRONG}`}>Item</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>Status</th>
          <th scope="col" className={`px-2 py-1 ${STRONG}`}>Owner</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>Detail</th></tr></thead>
        <tbody>
          {launch.rows.map((r) => (
            <tr key={r.key} className="border-t border-slate-200 dark:border-slate-700">
              <th scope="row" className={`py-1 pr-3 font-semibold ${STRONG}`}><Link className="underline" to={r.link}>{r.label}</Link></th>
              <td className={`px-2 py-1 font-semibold ${r.done ? "text-emerald-800 dark:text-emerald-300" : "text-amber-900 dark:text-amber-300"}`}>{r.done ? "Done" : "Not done"}</td>
              <td className="px-2 py-1">{r.owner}</td>
              <td className="px-2 py-1">{r.detail || ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {launch.pilots?.length > 0 && (
        <ul className="mt-3 text-sm" aria-label="Pilot organizations">
          {launch.pilots.map((p) => (
            <li key={p.organization_id}>{p.organization || `Organization ${p.organization_id}`}: {p.status}
              {p.progress ? `, ${p.progress.companies} UK compan${p.progress.companies === 1 ? "y" : "ies"}, ${p.progress.governed} on governed tax, ${p.progress.approved_sale_types} sale type(s) approved` : ""}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
