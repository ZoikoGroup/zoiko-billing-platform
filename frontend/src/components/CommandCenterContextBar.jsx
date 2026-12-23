import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Calendar, ChevronDown, RefreshCw } from "lucide-react";
import { useCommandCenter } from "../context/CommandCenterContext";
import { parseInstant } from "../utils/billing-helpers";

// Domain selection drives the active lens — the only cross-domain navigation
// primitive the platform actually has (Domain A = Commercial plane, Domain C =
// telemetry/reliability plane).
const DOMAIN_LENS_MAP = {
  "Global Operations": "triage",
  "Domain A (Commercial)": "commercial",
  "Domain C (Telemetry)": "reliability",
};

// Bug fix: `setActiveLens` alone updates dead context state — nothing in the
// app ever reads `activeLens` back out, so picking "Domain A (Commercial)"
// or "Domain C (Telemetry)" from this dropdown silently did nothing: no
// navigation, no change to what's on screen. The dropdown's own comment
// ("the only cross-domain navigation primitive the platform actually has")
// makes the intent clear — it must actually route to the matching lens.
const DOMAIN_ROUTE_MAP = {
  "Global Operations": "/super-admin/triage",
  "Domain A (Commercial)": "/super-admin/organizations",
  "Domain C (Telemetry)": "/super-admin/reliability",
};

export default function CommandCenterContextBar({ compact = false, navigateOnDomainChange = true, allowEnvironmentSelection = false }) {
  const { contextScope, updateContextScope, setActiveLens, lastRefreshedAt, requestRefresh, environmentVerified } = useCommandCenter();
  const navigate = useNavigate();

  // requestRefresh() genuinely re-fetches (confirmed: it calls refresh() and
  // bumps refreshTick, which every mounted lens watches) but previously gave
  // NO visual confirmation the click registered -- the page-level loading
  // spinners are deliberately mount-only (loadedOnceRef guards) so a repeat
  // poll/refresh doesn't flash a disruptive full-page skeleton. This local
  // spin is just an honest "your click was received" signal, independent of
  // that page-level loading state.
  const [justRefreshed, setJustRefreshed] = useState(false);
  const handleRefreshClick = () => {
    requestRefresh();
    setJustRefreshed(true);
    setTimeout(() => setJustRefreshed(false), 700);
  };

  const formattedTime = lastRefreshedAt
    ? (parseInstant(lastRefreshedAt)?.toUTCString().replace("GMT", "UTC").slice(5, 22) ?? "Live")
    : "Live";

  function handleDomainChange(value) {
    updateContextScope("domain", value);
    const lens = DOMAIN_LENS_MAP[value];
    if (lens) setActiveLens(lens);
    const route = DOMAIN_ROUTE_MAP[value];
    if (navigateOnDomainChange && route) navigate(route);
  }

  // §21 — environment identity comes from the backend configuration
  // inventory (derived from the DEBUG flag). Until that fetch succeeds the
  // badge reads UNVERIFIED rather than asserting a production identity the
  // client cannot prove.
  const envLabel = environmentVerified ? contextScope.environment : "ENV UNVERIFIED";
  const envDotClass = !environmentVerified
    ? "bg-slate-400"
    : contextScope.environment === "PRODUCTION"
      ? "bg-emerald-500"
      : "bg-amber-500";

  return (
    <div className={`flex items-center justify-between gap-2 ${compact ? "min-w-0 flex-nowrap" : "flex-wrap"}`}>
      <div className="flex flex-wrap items-center gap-2">
        {/* Environment — single-environment platform today. A locked badge rather
            than a selector implying a SANDBOX that does not exist (audit finding
            D-10: decorative controls must not imply capabilities the product
            disclaims). */}
        <div
          className="flex items-center gap-1 rounded border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold uppercase tracking-wide text-slate-700 shadow-sm"
          title={
            environmentVerified
              ? `Deployment environment reported by the platform configuration inventory: ${contextScope.environment}`
              : "Environment could not be verified from the configuration inventory"
          }
        >
          <span className={`mr-1 h-2 w-2 rounded-full ${envDotClass}`} />
          {allowEnvironmentSelection ? (
            <select
              value={contextScope.environment}
              onChange={(e) => updateContextScope("environment", e.target.value)}
              className="cursor-pointer appearance-none bg-transparent pr-1 font-semibold text-slate-700 focus:outline-none"
              aria-label="Select environment view"
            >
              <option value="SANDBOX">SANDBOX</option>
              <option value="PRODUCTION">PRODUCTION</option>
            </select>
          ) : <span>{envLabel}</span>}
        </div>

        {/* Domain — switches the active command-center lens */}
        <div className="bg-white border border-slate-200 rounded px-2.5 py-1 text-xs font-medium text-slate-700 flex items-center gap-1 shadow-sm hover:bg-slate-50">
          <select
            value={contextScope.domain}
            onChange={(e) => handleDomainChange(e.target.value)}
            className="bg-transparent font-medium text-slate-700 focus:outline-none cursor-pointer appearance-none pr-1"
            aria-label="Filter by domain"
          >
            <option value="Global Operations">Global Operations</option>
            <option value="Domain A (Commercial)">Domain A (Commercial)</option>
            <option value="Domain C (Telemetry)">Domain C (Telemetry)</option>
          </select>
          <ChevronDown className="w-3 h-3 text-slate-400" />
        </div>

        {/* Period — real window: bounds date_from on period-windowed queries.
            Legal Entity / Region / Reporting Currency selectors were removed:
            no legal-entity model, no platform region dimension and no FX
            conversion engine exist server-side (finding D-10). */}
        <div className="bg-white border border-slate-200 rounded px-2.5 py-1 text-xs font-medium text-slate-700 flex items-center gap-1 shadow-sm hover:bg-slate-50">
          <Calendar className="w-3 h-3 mr-0.5 text-slate-500" />
          <select
            value={contextScope.period}
            onChange={(e) => {
              updateContextScope("period", e.target.value);
              requestRefresh();
            }}
            className="bg-transparent font-medium text-slate-700 focus:outline-none cursor-pointer appearance-none pr-1"
            aria-label="Select reporting period"
          >
            <option value="Last 30 Days">Last 30 Days</option>
            <option value="Last 7 Days">Last 7 Days</option>
            <option value="Month to Date">Month to Date</option>
            <option value="Quarter to Date">Quarter to Date</option>
          </select>
          <ChevronDown className="w-3 h-3 text-slate-400" />
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <span className="hidden text-[10px] text-slate-400 xl:inline">Data as of {formattedTime}</span>
        <button
          type="button"
          onClick={handleRefreshClick}
          disabled={justRefreshed}
          title="Refresh Command Center"
          aria-label="Refresh Command Center"
          className="inline-flex items-center gap-1 bg-white border border-slate-200 rounded px-2.5 py-1 text-xs font-medium text-slate-600 shadow-sm hover:bg-slate-50 hover:text-slate-900 disabled:opacity-70"
        >
          <RefreshCw className={`w-3 h-3 ${justRefreshed ? "animate-spin" : ""}`} />
          <span>{justRefreshed ? "Refreshing…" : "Refresh"}</span>
        </button>
      </div>
    </div>
  );
}
