import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { platformRolesOf } from "../../config/roles";
import { canReadCertification } from "./access";
import { TRANSACTION_CLASS_LABELS, listClassLabel } from "./gates";
import { RateLookup } from "./RateLookup";
import {
  InlineError, LoadMore, MUTED, PANEL, STRONG, TaxStatusBadge, TaxTable, countryName, formatShortDateTime, humanize, useCursorList, CountryCell, CountryFlag, countryOfJurisdiction } from "./shared";
import { plainError, useCountryChoice, useListTools } from "./guide";
import {
  fetchAllPages, getProviderHealth, getReadiness, listApprovalsInbox, listCoverage,
  listJurisdictions, listMarketAvailability, lookupReferenceRates,
} from "./taxRegistryService";

/* Read-only console screens (Phase 5c PR 3, minimum): P1 overview, P4
 * jurisdictions and rates explorer. Approvals stay in
 * the inbox; nothing here changes the registry. */

/** Item 199: one subject per card: its name, the badge on a line of its own, what it means, and the way to its screen. */
function Card({ title, badge, to, linkLabel, wide, children }) {
  return (
    <section aria-label={title} data-testid="overview-card" className={`flex min-w-0 flex-col gap-2 rounded-xl border border-slate-200 p-4 dark:border-slate-700 ${wide ? "md:col-span-2" : ""}`}>
      <h3 className={`text-sm font-bold ${STRONG}`}>{title}</h3>
      {badge && <div data-testid="card-badge">{badge}</div>}
      <div className={`flex-1 space-y-2 text-sm ${STRONG}`}>{children}</div>
      {to && <p><Link to={to} className="text-sm font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300">{linkLabel}</Link></p>}
    </section>
  );
}

const STATES = ["SUPPORTED", "LIMITED", "UNSUPPORTED"];
/** Item 191: the published markets of each country, one link per sale type. `markets`: active versions only; `coverage` says what
 *  each one means to Sales and tenants. */
function Coverage({ coverage, markets }) {
  const keyOf = (c) => `${c.jurisdiction_code}|${c.tax_type}|${c.transaction_class}`;
  const states = new Map(coverage.map((c) => [keyOf(c), c.state]));
  const byCountry = new Map();
  for (const m of [...markets].sort((a, b) => a.id - b.id)) {
    const code = countryOfJurisdiction(m.jurisdiction_code);
    byCountry.set(code, [...(byCountry.get(code) || []), m]);
  }
  if (!byCountry.size) return <p className={MUTED}>No market is published yet.</p>;
  return (
    <ul className="space-y-3" aria-label="Published markets by country">
      {[...byCountry].sort(([a], [b]) => String(countryName(a)).localeCompare(String(countryName(b)))).map(([code, rows]) => (
        <li key={code} data-testid={`coverage-${code}`}>
          <p className="flex items-center gap-2 font-semibold"><CountryFlag code={code} />{countryName(code) || code}: {rows.length}</p>
          <ul className="mt-1.5 flex flex-wrap gap-2">
            {rows.map((m) => {
              const state = states.get(keyOf(m));
              const region = m.jurisdiction_code === code ? "" : `${m.jurisdiction_code} `;
              return (
                <li key={m.id}>
                  <Link to={`/super-admin/tax/availability?open=${m.id}`} title={`${TRANSACTION_CLASS_LABELS[m.transaction_class] || humanize(m.transaction_class)}: ${humanize(state)}`}
                    className="inline-flex min-h-8 items-center gap-1.5 rounded-lg border border-slate-300 px-2.5 text-xs font-semibold text-brand-700 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 max-sm:min-h-11 dark:border-slate-600 dark:text-brand-300 dark:hover:bg-slate-800">
                    {region}{listClassLabel(m.transaction_class)} <span className={`font-normal ${MUTED}`}>#{m.id}{state && state !== "SUPPORTED" ? `, ${humanize(state).toLowerCase()}` : ""}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </li>
      ))}
    </ul>
  );
}

// ── P1 overview ─────────────────────────────────────────────────────────

export function OverviewScreen({ user }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let cancelled = false;
    Promise.all([getReadiness(), fetchAllPages(listApprovalsInbox), fetchAllPages(listCoverage), getProviderHealth(), fetchAllPages(listMarketAvailability)])
      .then(([readiness, inbox, coverage, health, markets]) => { if (!cancelled) setData({ readiness, inbox, coverage, health, markets: markets.filter((m) => m.status === "ACTIVE") }); })
      .catch((err) => { if (!cancelled) setError(plainError(err, "Couldn't load the overview.")); });
    return () => { cancelled = true; };
  }, []);
  const byState = (data?.coverage || []).reduce((acc, c) => ({ ...acc, [c.state]: (acc[c.state] || 0) + 1 }), {});
  const r = data?.readiness;
  const pilot = canReadCertification(platformRolesOf(user || getStoredUser()));
  const unhealthy = (data?.health?.providers || []).filter((p) => p.circuit !== "CLOSED");
  return (
    <section className={`${PANEL} space-y-4`} aria-labelledby="p1-title">
      <div>
        <h2 id="p1-title" className={`text-lg font-bold ${STRONG}`}>Overview</h2>
        <p className={`text-sm ${MUTED}`}>Where the platform tax registry stands. Read-only.</p>
      </div>
      <InlineError message={error} />
      {data && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {/* The go-live check (r.ready) is unchanged. While MFA is switched off on purpose, a failing check is a
              to-do before go-live (amber), not a failure today (red): step-up is skipped, so publishing works. */}
          <Card title="Two-person publishing" to={pilot ? "/super-admin/pilot-readiness" : "/super-admin/tax/rates"} linkLabel={pilot ? "Open Pilot readiness" : "Open Rates & change review"}
                badge={<TaxStatusBadge status={r.ready ? "HEALTHY" : r.staff_mfa_switched_off ? "GO_LIVE_PENDING" : "UNHEALTHY"} />}>
            <p className="font-semibold">{r.ready ? "Ready" : r.staff_mfa_switched_off ? "Not ready for go-live" : "Not ready"}</p>
            {!r.ready && r.staff_mfa_switched_off && (
              <p className="text-amber-800 dark:text-amber-200">
                MFA is switched off on this server — publishing works now, but this check must pass before go-live.
              </p>
            )}
            <p className={`text-xs ${MUTED}`}>
              {r.active_reviewers} reviewer(s), {r.active_publishers} publisher(s), {r.publishers_with_mfa} publisher(s) with MFA
              {r.staff_mfa_switched_off ? "; MFA switched off on this server" : r.step_up_required ? "; MFA step-up required" : "; step-up is OFF"}
            </p>
          </Card>
          <Card title="Waiting for approval" to="/super-admin/tax/inbox" linkLabel="Open Approvals inbox">
            <p className="text-2xl font-bold">{data.inbox.length}<span className="ml-1.5 text-sm font-normal">item(s)</span></p>
            {data.inbox.length > 0 && (
              <p className="font-semibold" data-testid="mine-to-decide">
                {data.inbox.some((i) => i.can_approve) ? `${data.inbox.filter((i) => i.can_approve).length} you can decide now` : "None is for you to decide: another Tax Publisher decides them."}
              </p>
            )}
            {data.inbox.length ? (
              <p className={`text-xs ${MUTED}`}>
                {Object.entries(data.inbox.reduce((a, i) => ({ ...a, [i.kind]: (a[i.kind] || 0) + 1 }), {}))
                  .map(([k, n]) => `${humanize(k)}: ${n}`).join(" · ")}
              </p>
            ) : null}
          </Card>
          <Card title="Published coverage" to="/super-admin/tax/availability" linkLabel="Open Market availability" wide>
            <p className={MUTED}>{STATES.map((s) => `${humanize(s)}: ${byState[s] || 0}`).join(" · ")}. Active markets only: what Sales and tenants see.</p>
            <Coverage coverage={data.coverage} markets={data.markets} />
          </Card>
          <Card title="Providers" to="/super-admin/tax/providers" linkLabel="Open Provider operations" wide>
            <p>{unhealthy.length ? `${unhealthy.length} not normal: ${unhealthy.map((p) => `${p.provider} (${humanize(p.circuit)})`).join(", ")}`
              : `${data.health.providers?.length || 0} provider(s), all normal`}</p>
          </Card>
        </div>
      )}
    </section>
  );
}

// ── P4 jurisdictions and rates explorer ─────────────────────────────────

export function ExplorerScreen() {
  const list = useCursorList(({ cursor }) => listJurisdictions({ cursor }), [], { all: true });
  const [country, setCountry] = useCountryChoice();
  const countryOf = (j) => (j.country_code || countryOfJurisdiction(j.code) || "").toUpperCase() || null;
  const tools = useListTools({
    items: list.items, noun: "jurisdictions", country, setCountry, countryOf, statusOf: (j) => j.reference_status,
    searchText: (j) => `${j.code} ${j.name} ${countryName(countryOf(j)) || ""} ${humanize(j.level)} ${humanize(j.reference_status)}`,
  });
  const columns = [
    { key: "country", label: "Country", sort: "text", sortValue: (j) => countryName(countryOf(j)), render: (j) => <CountryCell code={countryOf(j)} /> },
    { key: "code", label: "Code", nowrap: true, heading: true, sort: "text", render: (j) => <span className="font-semibold">{j.code}</span> },
    { key: "name", label: "Name", heading: true, sort: "text" },
    { key: "level", label: "Level", sort: "text", render: (j) => humanize(j.level) },
    { key: "reference_status", label: "Reference status", sort: "text", render: (j) => (
      <>{humanize(j.reference_status)}{j.billing_clearance && <span className={`block text-xs ${MUTED}`}>{j.billing_clearance}</span>}</>
    ) },
    { key: "published_rate_versions", label: "Published rate versions", sort: "number" },
    { key: "last_published_at", label: "Last published", nowrap: true, sort: "date", render: (j) => (j.last_published_at ? formatShortDateTime(j.last_published_at) : <span className={MUTED}>Not published</span>) },
  ];
  return (
    <section className={`${PANEL} space-y-5`} aria-labelledby="p4-title">
      <div>
        <h2 id="p4-title" className={`text-lg font-bold ${STRONG}`}>Jurisdictions and rates</h2>
        <p className={`text-sm ${MUTED}`}>Published registry data, read-only. Draft and staged rates are under Rates &amp; change review.</p>
      </div>
      <RateLookup listJurisdictions={listJurisdictions} lookupRates={lookupReferenceRates} idPrefix="p4" />
      <InlineError message={list.error} />
      <div>
        <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>Jurisdictions</h3>
        {tools.toolbar}
        <TaxTable caption="Jurisdictions" sortName="jurisdictions" columns={columns} rows={tools.rows} cards
                  empty={list.loading ? "Loading…" : tools.active ? "No jurisdictions match these filters." : "No jurisdictions."} />
      </div>
      <LoadMore list={list} noun="jurisdictions" />
    </section>
  );
}
