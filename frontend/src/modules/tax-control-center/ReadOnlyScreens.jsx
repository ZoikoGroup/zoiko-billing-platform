import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { RateLookup } from "./RateLookup";
import {
  InlineError, LoadMore, MUTED, PANEL, STRONG, TaxStatusBadge, TaxTable, countryName, formatShortDateTime, humanize, useCursorList, CountryCell, countryOfJurisdiction } from "./shared";
import { plainError, useCountryChoice, useListTools } from "./guide";
import {
  fetchAllPages, getProviderHealth, getReadiness, listApprovalsInbox, listCoverage,
  listJurisdictions, lookupReferenceRates,
} from "./taxRegistryService";

/* Read-only console screens (Phase 5c PR 3, minimum): P1 overview, P4
 * jurisdictions and rates explorer. Approvals stay in
 * the inbox; nothing here changes the registry. */

function Card({ title, children, to }) {
  return (
    <div className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <h3 className={`text-sm font-bold ${STRONG}`}>{to ? <Link to={to} className="underline">{title}</Link> : title}</h3>
      <div className={`mt-1 text-sm ${STRONG}`}>{children}</div>
    </div>
  );
}

// ── P1 overview ─────────────────────────────────────────────────────────

export function OverviewScreen() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let cancelled = false;
    Promise.all([getReadiness(), fetchAllPages(listApprovalsInbox), fetchAllPages(listCoverage), getProviderHealth()])
      .then(([readiness, inbox, coverage, health]) => { if (!cancelled) setData({ readiness, inbox, coverage, health }); })
      .catch((err) => { if (!cancelled) setError(plainError(err, "Couldn't load the overview.")); });
    return () => { cancelled = true; };
  }, []);
  const byState = (data?.coverage || []).reduce((acc, c) => ({ ...acc, [c.state]: (acc[c.state] || 0) + 1 }), {});
  const r = data?.readiness;
  const unhealthy = (data?.health?.providers || []).filter((p) => p.circuit !== "CLOSED");
  return (
    <section className={`${PANEL} space-y-4`} aria-labelledby="p1-title">
      <div>
        <h2 id="p1-title" className={`text-lg font-bold ${STRONG}`}>Overview</h2>
        <p className={`text-sm ${MUTED}`}>Where the platform tax registry stands. Read-only.</p>
      </div>
      <InlineError message={error} />
      {data && (
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Card title="Two-person publishing">
            {/* The go-live check (r.ready) is unchanged. While MFA is switched off on purpose, a failing check is a
                to-do before go-live (amber), not a failure today (red): step-up is skipped, so publishing works. */}
            <span className="flex flex-wrap items-center gap-2">
              <TaxStatusBadge status={r.ready ? "HEALTHY" : r.staff_mfa_switched_off ? "GO_LIVE_PENDING" : "UNHEALTHY"} />
              {r.ready ? "Ready" : r.staff_mfa_switched_off ? "Not ready for go-live" : "Not ready"}
            </span>
            {!r.ready && r.staff_mfa_switched_off && (
              <p className="text-sm text-amber-800 dark:text-amber-200">
                MFA is switched off on this server — publishing works now, but this check must pass before go-live.
              </p>
            )}
            <p className={`text-xs ${MUTED}`}>
              {r.active_reviewers} reviewer(s), {r.active_publishers} publisher(s), {r.publishers_with_mfa} publisher(s) with MFA
              {r.staff_mfa_switched_off ? "; MFA switched off on this server" : r.step_up_required ? "; MFA step-up required" : "; step-up is OFF"}
            </p>
          </Card>
          <Card title="Waiting for approval" to="/super-admin/tax/inbox">
            {data.inbox.length} item(s)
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
          <Card title="Published coverage">
            {["SUPPORTED", "LIMITED", "UNSUPPORTED"].map((s) => `${humanize(s)}: ${byState[s] || 0}`).join(" · ")}
            <p className={`text-xs ${MUTED}`}>Market cells by published availability (what Sales and tenants see).</p>
          </Card>
          <Card title="Providers" to="/super-admin/tax/providers">
            {unhealthy.length ? `${unhealthy.length} not normal: ${unhealthy.map((p) => `${p.provider} (${humanize(p.circuit)})`).join(", ")}`
              : `${data.health.providers?.length || 0} provider(s), all normal`}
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
