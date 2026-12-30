import DateInput from "../../components/DateInput";
import { useEffect, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { Button, PageHeader } from "../../components/billing-ui";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { canReadConfiguration, platformRolesOf } from "../../config/roles";
import { CERTIFICATION_READERS, RELEASE_SIGNATORY, TAX_PUBLISHER, canReadCertification, canReadTaxRegistry } from "./access";
import GoNoGo from "./GoNoGo";
import PauseDrill from "./PauseDrill";
import PilotCompanies from "./PilotCompanies";
import PilotLogos from "./PilotLogos";
import { getFilingPreview, getPilotReconciliations, getPilotTenants, getReadiness, tickTenantTest } from "./pilotService";
import { CountryFlag, InlineError, MUTED, PANEL, STRONG, TaxStatusBadge, countryName, formatShortDate, formatShortDateTime } from "./shared";

/* Pilot readiness, UK and Australia (Wave 1). Every precondition with its status and owner, the pilot tenant allow-list, the
 * daily reconciliation, and a simulated filing preview. Nothing here approves, activates or files anything.
 * 29 Dec 2026, items 186 to 192, 197 and 198: the country's own work apart from the shared go-live steps, a sentence, a next
 * step and the evidence on every row, and the tenant test (its ticks are notes in the audit log, needed for nothing). */

const COUNTRIES = [{ key: "UK", code: "GB" }, { key: "AU", code: "AU" }];
const CHOICE_KEY = "zoiko.pilot-readiness.country";
const rememberedChoice = () => {
  try { const c = window.localStorage.getItem(CHOICE_KEY); return COUNTRIES.some((x) => x.key === c) ? c : "UK"; } catch { return "UK"; }
};
const LINK = "font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300";

/** Whether this person's roles open the screen: a link that ends at "no access" is shown as words instead. */
function canOpen(link, roles) {
  if (/^\/super-admin\/tax(\/|$)/.test(link)) return canReadTaxRegistry(roles);
  if (link === "/super-admin/governance/configuration") return canReadConfiguration(roles);
  return true;
}
function ScreenLink({ to, roles, children }) {
  return to && canOpen(to, roles) ? <Link className={LINK} to={to}>{children}</Link> : <span>{children}</span>;
}

/** A table with fixed columns from 768px; below that each row is a card, with the heading in front of each value. */
function FixedTable({ caption, columns, rows }) {
  return (
    <table className="mt-3 w-full table-fixed text-left text-sm max-md:block">
      <caption className="sr-only">{caption}</caption>
      <colgroup>{columns.map((c) => <col key={c.label} style={{ width: c.width }} />)}</colgroup>
      <thead className="max-md:sr-only"><tr>
        {columns.map((c) => <th key={c.label} scope="col" className={`py-2 pr-4 align-bottom text-xs font-semibold uppercase tracking-wider ${MUTED}`}>{c.label}</th>)}
      </tr></thead>
      <tbody className="max-md:block">
        {rows.map((r) => (
          <tr key={r.key} data-row={r.key} className="border-t border-slate-200 align-top max-md:block max-md:py-2 dark:border-slate-700">
            {columns.map((c, i) => (i === 0
              ? <th key={c.label} scope="row" className={`break-words py-2.5 pr-4 font-semibold max-md:block max-md:py-1 max-md:pr-0 ${STRONG}`}>{c.render(r)}</th>
              : (
                <td key={c.label} className={`break-words py-2.5 pr-4 max-md:block max-md:py-1 max-md:pr-0 ${STRONG}`}>
                  {c.name && <span className={`md:hidden ${MUTED}`}>{c.name}: </span>}{c.render(r)}
                </td>
              )))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const Done = ({ done }) => <TaxStatusBadge status={done ? "DONE" : "NOT_DONE"} />;
const whoAndWhen = ({ by, at }) => [by, at && (/T/.test(at) ? formatShortDateTime(at) : formatShortDate(at))].filter(Boolean).join(", ");

/** Item 190: what was done, by whom and when, with a link to the record. Long lists are folded after the first three. */
function Evidence({ items, roles }) {
  const line = (e) => (
    <li key={e.text} className="break-words">
      <ScreenLink to={e.link} roles={roles}>{e.text}</ScreenLink>{whoAndWhen(e) && <span className={MUTED}> · {whoAndWhen(e)}</span>}
    </li>
  );
  if (!items?.length) return null;
  return (
    <div className="mt-1 text-xs" data-testid="evidence">
      <ul className="space-y-1">{items.slice(0, 4).map(line)}</ul>
      {items.length > 4 && (
        <details className="mt-1">
          <summary className={`inline-flex min-h-6 cursor-pointer items-center rounded font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${MUTED}`}>Show {items.length - 4} more</summary>
          <ul className="space-y-1">{items.slice(4).map(line)}</ul>
        </details>
      )}
    </div>
  );
}

export default function PilotReadinessPage() {
  const user = getStoredUser();
  const roles = platformRolesOf(user);
  const allowed = canReadCertification(roles);
  const [params] = useSearchParams();
  const linked = COUNTRIES.find((c) => c.key === params.get("country"))?.key;
  const [country, setCountry] = useState(linked || rememberedChoice);
  const [reload, setReload] = useState(0);
  const [ticks, setTicks] = useState(0);                       // a tick changes a gate of the go/no-go record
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
  }, [allowed, country, reload]);
  useEffect(() => { if (linked) setCountry(linked); }, [linked]);
  if (!user) return <Navigate to="/login" replace />;
  if (!allowed) return <RoleAccessNotice title="Pilot readiness" roles={CERTIFICATION_READERS} />;
  const choose = (key) => {
    setCountry(key);
    try { window.localStorage.setItem(CHOICE_KEY, key); } catch { /* not kept */ }
  };
  const run = async (scopeId) => {
    setError(null);
    try { setPreview(await getFilingPreview(scopeId, period.start, period.end)); }
    catch (e) { setError(e?.message || "Couldn't build the preview."); }
  };
  return (
    <div className="space-y-5">
      <PageHeader title="Pilot readiness" subtitle="Wave 1: UK and Australia. Readiness is information; it approves and activates nothing." />
      <InlineError message={error} />
      <div role="group" aria-label="Country" className="flex gap-1 border-b border-slate-200 dark:border-slate-700">
        {COUNTRIES.map(({ key, code }) => (
          <button key={key} type="button" aria-pressed={country === key} onClick={() => choose(key)}
            className={`-mb-px inline-flex min-h-11 items-center gap-2 rounded-t-lg border-b-[3px] px-4 text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${
              country === key ? "border-brand-600 bg-white text-slate-900 dark:bg-slate-900 dark:text-white"
                : "border-transparent text-slate-600 hover:bg-white hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"}`}>
            <CountryFlag code={code} />{countryName(code)}
          </button>
        ))}
      </div>
      {data?.notice && <p className={`text-sm ${MUTED}`}>{data.notice}</p>}
      {data?.launch && <CountryLaunch launch={data.launch} roles={roles} />}
      {data?.launch?.tenant_test && (
        <TenantTest key={country} launch={data.launch} roles={roles}
                    onTick={async (step, done, note) => { const t = await tickTenantTest(country, step, done, note); setData((d) => ({ ...d, launch: { ...d.launch, tenant_test: t } })); setTicks((n) => n + 1); }} />
      )}
      <PauseDrill country={country} roles={roles} onFinished={() => setReload((n) => n + 1)} />
      <GoNoGo country={country} reloadKey={`${reload}-${ticks}`} />
      {data?.no_scope && (
        <section className={PANEL} aria-label="Certification scopes" data-testid="no-scope">
          <h2 className={`text-base font-semibold ${STRONG}`}>{data.no_scope}</h2>
          {data.no_scope_help && (
            <div className={`mt-1 space-y-1 text-sm ${STRONG}`}>
              <p>{data.no_scope_help.what}</p>
              <p>{data.no_scope_help.why}</p>
              <p>{data.no_scope_help.next} <ScreenLink to={data.no_scope_help.link} roles={roles}>{data.no_scope_help.link_label}</ScreenLink></p>
            </div>
          )}
        </section>
      )}
      {(data?.items || []).map((s) => (
        <section key={s.scope_id} className={PANEL} aria-label={`Scope ${s.title}`}>
          <h2 className={`text-base font-semibold ${STRONG}`}>{s.title} <span className={`text-xs ${MUTED}`}>({s.state}) {s.met} of {s.total} met</span></h2>
          <FixedTable caption={`Pilot preconditions for ${s.title}`} rows={s.preconditions} columns={[
            { label: "Precondition", width: "34%", render: (p) => p.label },
            { label: "Status", width: "18%", render: (p) => <TaxStatusBadge status={p.status} /> },
            { label: "Owner", name: "Owner", width: "18%", render: (p) => p.owner_role },
            { label: "Detail", width: "30%", render: (p) => p.detail || "" },
          ]} />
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
      <PilotCompanies key={`pilots-${country}`} pilots={tenants.filter((t) => !t.country || t.country === country)} scopes={data?.items || []} place={countryName(COUNTRIES.find((c) => c.key === country).code)}
        roles={roles} me={user.id} focus={params.get("pilot")} onChanged={() => setReload((n) => n + 1)} />
      <PilotLogos logos={data?.logos} />
      <section className={PANEL} aria-label="Daily reconciliation">
        <h2 className={`text-base font-semibold ${STRONG}`}>Daily reconciliation</h2>
        {recs.length === 0 ? <p className={MUTED}>No reconciliation has run. It runs only for scopes that have pilot tenants.</p> : (
          <ul className="text-sm">{recs.map((r) => <li key={`${r.scope_id}-${r.day}`}>{r.day}, scope {r.scope_id}: {r.status}, {r.exceptions.length} exception(s)</li>)}</ul>)}
      </section>
    </div>
  );
}

const ALL_ROWS = [{ key: "country", label: "Country tax setup" }];

/* UK Part D, D5: what must be done on Zoiko's side before the country is switched on. Read-only; approves nothing. */
function CountryLaunch({ launch, roles }) {
  const columns = [
    { label: "Item", width: "26%", render: (r) => r.label },
    { label: "Status", width: "13%", render: (r) => <Done done={r.done} /> },
    { label: "Owner", name: "Owner", width: "15%", render: (r) => r.owner },
    { label: "Detail", width: "46%", render: (r) => (
      <>
        {r.detail && <p>{r.detail}</p>}
        {!r.done && (r.next || r.link) && (
          <p className="mt-1" data-testid="next-step">
            {r.next && <><span className="font-semibold">Next:</span> {r.next} </>}<ScreenLink to={r.link} roles={roles}>{r.link_label || "Open the screen"}</ScreenLink>{!canOpen(r.link, roles) && " (your role can't open this screen)"}
          </p>
        )}
        <Evidence items={r.evidence} roles={roles} />
      </>
    ) },
  ];
  return (
    <section className={PANEL} aria-label="Country launch" data-testid="country-launch">
      <h2 className={`text-base font-semibold ${STRONG}`}>Country launch: {launch.name}</h2>
      <p className={`text-xs ${MUTED}`}>{launch.notice}</p>
      {(launch.groups || ALL_ROWS).map((g) => {
        const rows = launch.rows.filter((r) => (r.group || "country") === g.key);
        const done = rows.filter((r) => r.done).length;
        if (!rows.length) return null;
        const all = done === rows.length;
        return (
          <div key={g.key} className="mt-5" data-testid={`launch-${g.key}`}>
            <h3 className={`text-sm font-bold ${all ? "text-emerald-800 dark:text-emerald-300" : STRONG}`}>{g.label}: {done} of {rows.length}{all && <><span aria-hidden="true"> ✓</span><span className="sr-only">, all done</span></>}</h3>
            <FixedTable caption={`${g.label} for ${launch.name}`} rows={rows} columns={columns} />
          </div>
        );
      })}
      {launch.pilots?.length > 0 && (
        <ul className="mt-3 text-sm" aria-label="Pilot organizations">
          {launch.pilots.map((p) => (
            <li key={p.organization_id}>{p.organization || `Organization ${p.organization_id}`}: {p.status}
              {p.progress ? `, ${p.progress.companies} ${launch.country === "GB" ? "UK" : launch.name} compan${p.progress.companies === 1 ? "y" : "ies"}, ${p.progress.governed} on governed tax, ${p.progress.approved_sale_types} sale type(s) approved` : ""}</li>
          ))}
        </ul>
      )}
    </section>
  );
}

/* Item 192: what was tried in the test company. From its records where there are any, otherwise ticked by a person. */
function TenantTest({ launch, roles, onTick }) {
  const test = launch.tenant_test;
  const mayTick = roles.some((r) => [TAX_PUBLISHER, RELEASE_SIGNATORY].includes(String(r).toLowerCase()));
  const [asking, setAsking] = useState(null);                 // the step being ticked
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const tick = async (step, done, text) => {
    setBusy(step);
    setError(null);
    try { await onTick(step, done, text || undefined); setAsking(null); setNote(""); }
    catch (e) { setError(e?.message || "Couldn't save the tick."); }
    finally { setBusy(null); }
  };
  const done = test.rows.filter((r) => r.done).length;
  return (
    <section className={PANEL} aria-label="Tenant test" data-testid="tenant-test">
      <h2 className={`text-base font-semibold ${STRONG}`}>Tenant test: {done} of {test.rows.length}</h2>
      <p className={`text-xs ${MUTED}`}>{test.notice}</p>
      <InlineError message={error} />
      <FixedTable caption={`Tenant test for ${launch.name}`} rows={test.rows} columns={[
        { label: "Step", width: "26%", render: (r) => r.label },
        { label: "Status", width: "13%", render: (r) => <Done done={r.done} /> },
        { label: "Checked by", name: "Checked by", width: "25%", render: (r) => (!r.done ? "Nobody yet"
          : r.how === "records" ? `The company's records${r.at ? `, ${whoAndWhen(r)}` : ""}` : whoAndWhen(r)) },
        { label: "Detail", width: "36%", render: (r) => (
          <div className="space-y-2">
            {r.detail && <p>{r.detail}</p>}
            {!r.done && <p>{r.next}</p>}
            {mayTick && r.how !== "records" && (asking === r.key ? (
              <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); tick(r.key, true, note.trim()); }}>
                <label className="block text-xs font-semibold">What was tested (optional)
                  <input autoFocus autoComplete="off" maxLength={500} value={note} onChange={(e) => setNote(e.target.value)}
                         className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm font-normal text-slate-900" />
                </label>
                <span className="flex flex-wrap gap-2">
                  <Button size="sm" variant="primary" type="submit" loading={busy === r.key}>Save tick</Button>
                  <Button size="sm" type="button" onClick={() => { setAsking(null); setNote(""); }}>Cancel</Button>
                </span>
              </form>
            ) : (
              <Button size="sm" type="button" loading={busy === r.key} onClick={() => (r.done ? tick(r.key, false) : (setNote(""), setAsking(r.key)))}>
                {r.done ? "Remove tick" : "Mark as tested"}<span className="sr-only">: {r.label}</span>
              </Button>
            ))}
          </div>
        ) },
      ]} />
    </section>
  );
}
