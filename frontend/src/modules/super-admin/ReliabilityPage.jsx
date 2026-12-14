import React, { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Activity,
  Database,
  Zap,
  CheckCircle2,
  XCircle,
  Clock,
  PauseCircle,
  Workflow,
  ClipboardList,
  ClipboardCheck,
  RefreshCw,
} from "lucide-react";
import { api } from "../../service/api";
import { getJobTelemetry } from "../../service/privilegedAccessService";
import { PageHeader, Button, SearchInput, HubTabs, SectionCard } from "../../components/billing-ui";
import { ErrorState } from "../../components/billing-shared";
import { formatDateTime } from "./constants";
import TriagePage from "./TriagePage";
import ProductionAcceptancePage from "./ProductionAcceptancePage";
import { jobDescription, jobDisplayName } from "./dashboardActivity";

/**
 * ZB-SA-CMD-003 §12 Lens 4 — Reliability.
 *
 * Honest about what exists: "Service Health" here is the real /health
 * liveness check (DB connectivity) — the only service-health signal this
 * platform actually produces today. "Integration Health" and "SLO / Error
 * Budget" modules are NOT rendered as fabricated green tiles; there is no
 * payment-gateway/tax/accounting connector abstraction and no SLO policy
 * engine in this codebase to report on. Queues & Jobs links to the
 * existing Tenant Health page rather than duplicating its telemetry UI.
 *
 * The same rule governs this page's own two fetches: a failed job-telemetry
 * call renders a real error state with a retry, never the "no job runs
 * recorded yet" empty state — an unreachable endpoint is not evidence of an
 * idle scheduler (see CommandCenterHubPage's `sourceErrors` pattern for the
 * same signal).
 *
 * The former /super-admin/reliability/data-quality route is now a redirect in
 * App.jsx: it always rendered a permanent "not implemented" placeholder, and
 * there are no data-quality checks anywhere in this codebase to put behind
 * it. Nothing reachable from the current UI linked to it.
 */

// Worst-first ordering for the job list, so a stopped or failing job is the
// first thing read rather than the twentieth.
const JOB_SEVERITY_ORDER = { failed: 0, unknown: 1, stale: 2, fresh: 3 };
// Plain-language job states. Backend freshness: "stale" = late (more than 2x
// its interval since the last run), "unknown" = more than 4x, or never ran.
const JOB_SEVERITY_STYLES = {
  failed: {
    chip: "bg-red-100 text-red-700", row: "bg-red-50/70", text: "text-red-600", icon: XCircle,
    label: "failing", title: "Failing",
    help: "Its last run ended with an error.",
  },
  unknown: {
    chip: "bg-slate-200 text-slate-700", row: "bg-slate-50", text: "text-slate-600", icon: PauseCircle,
    label: "not running", title: "Not running",
    help: "It hasn't run for much longer than its schedule (or never ran). Usually the scheduler is off or the server restarted.",
  },
  stale: {
    chip: "bg-amber-100 text-amber-700", row: "bg-amber-50/40", text: "text-amber-700", icon: Clock,
    label: "running late", title: "Running late",
    help: "It missed its usual schedule but ran recently.",
  },
  fresh: {
    chip: "bg-emerald-100 text-emerald-700", row: "", text: "text-emerald-700", icon: CheckCircle2,
    label: "healthy", title: "Healthy",
    help: "Running on schedule with no errors.",
  },
};

function everyLabel(minutes) {
  if (!minutes) return null;
  if (minutes < 60) return `every ${minutes} min`;
  if (minutes % 1440 === 0) return minutes === 1440 ? "once a day" : `every ${minutes / 1440} days`;
  if (minutes % 60 === 0) return minutes === 60 ? "every hour" : `every ${minutes / 60} hours`;
  return `every ${minutes} min`;
}

function sinceLabel(value) {
  if (!value) return null;
  const s = String(value);
  const t = new Date(s.includes("T") && !/([zZ]|[+-]\d{2}:?\d{2})$/.test(s) ? `${s}Z` : s);
  return Number.isNaN(t.getTime()) ? null : formatAge(t);
}

// Turn a raw exception string (often a long, truncated SQL error) into one
// sentence an operator can act on. The raw text stays under "Technical details".
export function summarizeJobError(raw) {
  const text = String(raw || "");
  const column = text.match(/column\s+"?([\w.]+)"?\s+does not exist/i);
  if (column) return `The database is missing the "${column[1]}" column. A database migration hasn't been applied on this server; run "alembic upgrade head".`;
  const table = text.match(/relation\s+"?([\w.]+)"?\s+does not exist/i);
  if (table) return `The database is missing the "${table[1]}" table. A database migration hasn't been applied on this server; run "alembic upgrade head".`;
  if (/could not connect|connection refused|server closed the connection|OperationalError.*connect/i.test(text)) return "The job couldn't connect to the database.";
  if (/timed? ?out|timeout/i.test(text)) return "The job took too long and was stopped.";
  if (/stripe/i.test(text) && /(auth|api key|permission)/i.test(text)) return "Stripe rejected the request; check the Stripe API keys.";
  const firstLine = text.split("\n")[0].replace(/^\(?[\w.]+\.\w+(Error|Exception|Column)\)?\s*/, "").trim();
  return firstLine.length > 160 ? `${firstLine.slice(0, 157)}…` : firstLine || "The last run ended with an error.";
}

function jobSeverity(job) {
  if (job.last_status === "failed") return "failed";
  if (job.freshness === "unknown") return "unknown";
  if (job.freshness === "stale") return "stale";
  return "fresh";
}

function formatAge(date) {
  if (!date) return null;
  const seconds = Math.max(0, Math.round((Date.now() - date.getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  return `${Math.round(hours / 24)}d ago`;
}

// This hub ("System Health" in the flat Reporting sidebar section) also
// absorbs two standalone lenses as in-page tabs, deep-linkable via ?tab=.
// Their own standalone routes (/super-admin/reliability/incidents,
// /super-admin/reliability/reprocessing, /super-admin/production-readiness)
// keep working unchanged — this hub just offers a second path to the same
// components, rendered with `embedded` so only the hub's header shows.
//
// Each tab carries its own title/description: the header used to branch on the
// URL path only, so clicking a tab left a header describing a different tab
// sitting directly above the embedded page's own header.
const HUB_TABS = [
  {
    key: "health",
    label: "System Health",
    icon: Activity,
    title: "System Health",
    description:
      "Is the platform working right now? Checks the database, the shared cache and every automated background job, with what each one does and what to do if it isn't healthy.",
  },
  {
    key: "incidents",
    label: "Incidents & Processing Failures",
    icon: ClipboardList,
    title: "Incidents & Processing Failures",
    description:
      "Open incidents, failed background processing you can retry, and the safety controls that pause parts of billing during an incident.",
  },
  {
    key: "release-control",
    label: "Release Control",
    icon: ClipboardCheck,
    title: "Release Control",
    description:
      "The go-live checklist: every requirement Zoiko Billing must meet before launch, whether it is done, and what is still missing.",
  },
];
const VALID_HUB_TABS = HUB_TABS.map((t) => t.key);

function FreshnessStamp({ checkedAt, latencyMs }) {
  const age = formatAge(checkedAt);
  if (!age) return null;
  return (
    <p className="mt-2 text-xs text-slate-500">
      Checked {age}
      {latencyMs != null && ` · responded in ${latencyMs} ms`}
    </p>
  );
}

// Doubles as a filter toggle: clicking "2 stale" narrows the list to those two.
function CountChip({ count, severity, active, onToggle }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={() => onToggle(severity)}
      disabled={count === 0 && !active}
      title={`${JOB_SEVERITY_STYLES[severity].title}: ${JOB_SEVERITY_STYLES[severity].help} Click to show only these.`}
      className={`rounded-full px-2.5 py-0.5 text-xs font-bold transition focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 disabled:cursor-default disabled:opacity-50 ${
        JOB_SEVERITY_STYLES[severity].chip
      } ${active ? "ring-2 ring-slate-700 ring-offset-1" : ""}`}
    >
      {count} {JOB_SEVERITY_STYLES[severity].label}
    </button>
  );
}

const OVERALL_TONES = {
  red: "border-red-200 bg-red-50 text-red-800",
  amber: "border-amber-200 bg-amber-50 text-amber-800",
  emerald: "border-emerald-200 bg-emerald-50 text-emerald-800",
};

export default function ReliabilityPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialHubTab = VALID_HUB_TABS.includes(searchParams.get("tab")) ? searchParams.get("tab") : "health";
  const [activeHubTab, setActiveHubTabState] = useState(initialHubTab);
  const setActiveHubTab = useCallback(
    (key) => {
      setActiveHubTabState(key);
      setSearchParams({ tab: key }, { replace: true });
    },
    [setSearchParams]
  );
  const activeTabMeta = HUB_TABS.find((t) => t.key === activeHubTab) || HUB_TABS[0];

  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState(null);
  const [healthCheckedAt, setHealthCheckedAt] = useState(null);
  const [healthLatencyMs, setHealthLatencyMs] = useState(null);
  const [jobs, setJobs] = useState(null);
  const [schedulerEnabled, setSchedulerEnabled] = useState(null);
  const [jobsError, setJobsError] = useState(null);
  const [jobsCheckedAt, setJobsCheckedAt] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [jobFilter, setJobFilter] = useState("");
  const [severityFilter, setSeverityFilter] = useState(null);
  const toggleSeverity = useCallback((severity) => {
    setSeverityFilter((current) => (current === severity ? null : severity));
  }, []);
  // Ticks only while the health tab is on screen so the "as of" stamps keep
  // counting up, without re-fetching or leaving a timer running behind the
  // other two tabs. The value itself is never read — re-render is the point.
  const [, setClockTick] = useState(0);

  const load = useCallback(async ({ background = false } = {}) => {
    // A background refresh keeps the previous snapshot on screen (no skeleton
    // flash) but still disables the button and shows "Refreshing…".
    if (background) setRefreshing(true);
    else setLoading(true);
    setHealthError(null);
    setJobsError(null);

    const healthStartedAt = Date.now();
    const [h, j] = await Promise.allSettled([
      api.get("/health", { auth: false }),
      getJobTelemetry(),
    ]);
    setHealthLatencyMs(Date.now() - healthStartedAt);

    if (h.status === "fulfilled") {
      setHealth(h.value);
      setHealthCheckedAt(new Date());
    } else {
      setHealth(null);
      setHealthCheckedAt(null);
      setHealthError(h.reason?.message || "Unable to reach the health endpoint.");
    }

    if (j.status === "fulfilled") {
      setJobs(j.value?.jobs || []);
      setSchedulerEnabled(typeof j.value?.scheduler_enabled === "boolean" ? j.value.scheduler_enabled : null);
      setJobsCheckedAt(new Date());
    } else {
      // Never leave `jobs` null on failure: null is the "not loaded yet" value
      // the render below would otherwise describe as "no job runs recorded
      // yet" — a fabricated explanation for what is actually a failed fetch.
      setJobs([]);
      setJobsCheckedAt(null);
      setJobsError(j.reason?.message || "Unable to reach the job telemetry endpoint.");
    }

    setLoading(false);
    setRefreshing(false);
    setClockTick((tick) => tick + 1);
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (activeHubTab !== "health") return undefined;
    const id = setInterval(() => setClockTick((tick) => tick + 1), 5000);
    return () => clearInterval(id);
  }, [activeHubTab]);

  const handleRefresh = useCallback(() => {
    load({ background: true });
  }, [load]);

  const counts = useMemo(() => {
    const tally = { failed: 0, unknown: 0, stale: 0, fresh: 0 };
    for (const job of jobs || []) tally[jobSeverity(job)] += 1;
    return tally;
  }, [jobs]);

  const visibleJobs = useMemo(() => {
    const ordered = [...(jobs || [])].sort((a, b) => {
      const bySeverity = JOB_SEVERITY_ORDER[jobSeverity(a)] - JOB_SEVERITY_ORDER[jobSeverity(b)];
      if (bySeverity !== 0) return bySeverity;
      return jobDisplayName(a).localeCompare(jobDisplayName(b));
    });
    const needle = jobFilter.trim().toLowerCase();
    return ordered.filter(
      (job) =>
        (!severityFilter || jobSeverity(job) === severityFilter) &&
        (!needle ||
          `${jobDisplayName(job)} ${job.display_name || ""} ${job.job_name || ""} ${jobDescription(job)}`
            .toLowerCase()
            .includes(needle))
    );
  }, [jobs, jobFilter, severityFilter]);

  const failing = (jobs || []).filter((job) => jobSeverity(job) !== "fresh");
  const dbConnected = health?.database === "connected";
  const redisConnected = health?.redis === "connected";

  const plural = (n, one, many) => `${n} ${n === 1 ? one : many}`;
  // One sentence the operator can read before any card: is anything wrong,
  // and what should they do about it?
  const overall = healthError || !dbConnected
    ? { tone: "red", title: "The platform can't reach its database", detail: healthError ? "The health check itself didn't respond, so the backend may be down. Check the server and try again." : "The backend is running but can't connect to the database, so most pages will fail. Check the database server." }
    : jobsError
    ? { tone: "amber", title: "Background job status couldn't be loaded", detail: "The platform is up, but the job status check didn't respond. Try Refresh." }
    : schedulerEnabled === false
    ? { tone: "amber", title: "Background jobs are switched off on this server", detail: `The scheduler is off, so billing runs, reminders, payment syncing and health checks aren't running. That's why ${plural(counts.unknown + counts.stale, "job shows", "jobs show")} as not running. Turn on ENABLE_RECURRING_BILLING_SCHEDULER and redeploy.` }
    : counts.failed > 0
    ? { tone: "red", title: `${plural(counts.failed, "background job is", "background jobs are")} failing`, detail: "See the error under each failing job below, then retry it from the Incidents tab once the cause is fixed." }
    : counts.stale + counts.unknown > 0
    ? { tone: "amber", title: "Some background jobs are behind schedule", detail: `${plural(counts.unknown, "job hasn't", "jobs haven't")} run for a long time and ${plural(counts.stale, "job is", "jobs are")} running late.` }
    : { tone: "emerald", title: "Everything is working normally", detail: "The database is connected and every background job is running on schedule." };

  return (
    <div className="p-4 sm:p-6 lg:p-8">
      <PageHeader
        title={activeTabMeta.title}
        description={activeTabMeta.description}
        icon={Activity}
        accent="teal"
        meta={activeHubTab === "health" && healthCheckedAt ? `Last checked ${formatAge(healthCheckedAt)}` : null}
        actions={
          // The other two tabs carry their own refresh; this one only
          // re-reads the Health tab's data, so it is only offered there.
          activeHubTab === "health" ? (
            <Button variant="secondary" icon={RefreshCw} loading={loading || refreshing} onClick={handleRefresh}>
              {loading || refreshing ? "Refreshing…" : "Refresh"}
            </Button>
          ) : null
        }
      />

      <HubTabs tabs={HUB_TABS} active={activeHubTab} onChange={setActiveHubTab} label="System Health sections" accent="teal" />

      {activeHubTab === "incidents" ? (
        <div className="mt-6">
          <TriagePage showReprocessing embedded />
        </div>
      ) : activeHubTab === "release-control" ? (
        <div className="mt-6">
          <ProductionAcceptancePage embedded />
        </div>
      ) : loading ? (
        <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div className="h-32 animate-pulse rounded-2xl border border-slate-200 bg-white/60" aria-hidden="true" />
          <div className="h-32 animate-pulse rounded-2xl border border-slate-200 bg-white/60" aria-hidden="true" />
        </div>
      ) : (
        <div className="mt-6 space-y-6">
          <div role="status" className={`flex flex-wrap items-center justify-between gap-3 rounded-2xl border px-5 py-4 ${OVERALL_TONES[overall.tone]}`}>
            <div className="flex items-start gap-3">
              {overall.tone === "emerald" ? <CheckCircle2 size={20} className="mt-0.5 shrink-0" /> : <XCircle size={20} className="mt-0.5 shrink-0" />}
              <div>
                <p className="text-sm font-bold">{overall.title}</p>
                <p className="mt-0.5 text-xs opacity-90">{overall.detail}</p>
              </div>
            </div>
            {counts.failed > 0 && !jobsError && (
              <Button size="sm" variant="secondary" onClick={() => setActiveHubTab("incidents")}>
                Retry failed jobs
              </Button>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <SectionCard variant="hero" accent="teal" icon={Database} title="Database" description="Where all billing data is stored. If it's down, the platform is down.">
              {healthError ? (
                <ErrorState message={healthError} onRetry={handleRefresh} title="Health check didn't respond" />
              ) : (
                <>
                  <p className={`flex items-center gap-2 text-xl font-extrabold ${dbConnected ? "text-emerald-700" : "text-red-600"}`}>
                    {dbConnected ? <CheckCircle2 size={20} /> : <XCircle size={20} />}
                    {dbConnected ? "Connected" : "Unavailable"}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    {dbConnected
                      ? "Reading and saving data normally."
                      : "The backend can't reach the database. Most pages will fail until it's back."}
                  </p>
                  <FreshnessStamp checkedAt={healthCheckedAt} latencyMs={healthLatencyMs} />
                </>
              )}
            </SectionCard>

            {/* Not fatal when disconnected — every cached read falls back to
                a process-local cache automatically — but this is the only
                place in the product that surfaces whether a deployed
                REDIS_URL is actually connected, instead of requiring a log
                grep. A "Not connected" reading here after a Redis deploy
                means dashboard reads are still uncached / not shared across
                instances. */}
            {!healthError && health?.redis && (
              <SectionCard variant="standard" accent="teal" icon={Zap} title="Shared cache (Redis)" description="Speeds up dashboards by remembering recent results. Optional.">
                <p className={`flex items-center gap-2 text-xl font-extrabold ${redisConnected ? "text-emerald-700" : "text-amber-600"}`}>
                  {redisConnected ? <CheckCircle2 size={20} /> : <XCircle size={20} />}
                  {redisConnected ? "Connected" : "Not connected"}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {redisConnected
                    ? "Every server shares one cache, so all admins see the same numbers."
                    : "Nothing is broken: each server keeps its own cache instead, so dashboards can be slightly slower and briefly differ between servers. To fix, set REDIS_URL on this deployment."}
                </p>
                <FreshnessStamp checkedAt={healthCheckedAt} />
              </SectionCard>
            )}

            <SectionCard variant="hero" accent="teal" icon={Workflow} title="Background jobs" description="Automated tasks: billing runs, reminders, payment syncing, health checks.">
              {jobsError ? (
                <>
                  <p className="text-sm font-semibold text-red-600">Status couldn't be loaded</p>
                  <p className="mt-1 text-xs text-slate-500">
                    The job status check didn't respond. This doesn't mean the jobs stopped; we just can't see them right now.
                  </p>
                  <div className="mt-3">
                    <Button size="sm" variant="secondary" icon={RefreshCw} onClick={handleRefresh}>
                      Retry
                    </Button>
                  </div>
                </>
              ) : (
                <>
                  <p className={`flex items-center gap-2 text-xl font-extrabold ${failing.length === 0 ? "text-emerald-700" : counts.failed > 0 ? "text-red-600" : "text-amber-600"}`}>
                    {failing.length === 0 ? <CheckCircle2 size={20} /> : <XCircle size={20} />}
                    {failing.length === 0 ? "All healthy" : `${failing.length} of ${(jobs || []).length} need attention`}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">
                    {schedulerEnabled === false
                      ? "Scheduler is off on this server, so no job is running."
                      : schedulerEnabled
                        ? "Scheduler is running."
                        : "See the list below for each job."}
                  </p>
                  <FreshnessStamp checkedAt={jobsCheckedAt} />
                </>
              )}
            </SectionCard>
          </div>

          <SectionCard
            variant="standard"
            title="All background jobs"
            description="Problems are listed first. Click a count to show only those jobs; hover a status to see what it means."
            actions={
              jobs !== null && !jobsError ? (
                <div className="flex flex-wrap gap-1.5" aria-label="Job health counts">
                  {["failed", "stale", "unknown", "fresh"].map((severity) => (
                    <CountChip
                      key={severity}
                      count={counts[severity]}
                      severity={severity}
                      active={severityFilter === severity}
                      onToggle={toggleSeverity}
                    />
                  ))}
                </div>
              ) : null
            }
          >
            {jobsError ? (
              <div className="rounded-2xl border border-slate-200">
                <ErrorState
                  message={jobsError}
                  onRetry={handleRefresh}
                  title="Background job status couldn't be loaded"
                />
              </div>
            ) : jobs === null ? (
              <p className="text-xs text-slate-500">Loading background jobs…</p>
            ) : jobs.length === 0 ? (
              <p className="text-xs text-slate-500">
                No background job has run on this server yet. That's expected right after a deploy or while the scheduler
                is switched off.
              </p>
            ) : (
              <>
                {/* 15 recurring jobs are registered in core/scheduler.py today and the
                    list grows with each new one, so a filter earns its space here
                    rather than scrolling past 15 rows to spot a stopped job. */}
                {jobs.length > 10 && (
                  <div className="mb-3 max-w-xs">
                    <SearchInput
                      value={jobFilter}
                      onChange={setJobFilter}
                      placeholder="Search jobs by name…"
                      aria-label="Filter jobs by name"
                    />
                  </div>
                )}
                {visibleJobs.length === 0 ? (
                  <p className="text-xs text-slate-500">
                    No job matches these filters.{" "}
                    <button
                      type="button"
                      className="font-semibold text-brand-600 hover:text-brand-800"
                      onClick={() => { setJobFilter(""); setSeverityFilter(null); }}
                    >
                      Clear filters
                    </button>
                  </p>
                ) : (
                  <ul className="divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200">
                    {visibleJobs.map((job) => {
                      const severity = jobSeverity(job);
                      const style = JOB_SEVERITY_STYLES[severity];
                      const StatusIcon = style.icon;
                      const since = sinceLabel(job.last_started_at);
                      const every = everyLabel(job.expected_interval_minutes);
                      const errorSummary = job.last_error ? summarizeJobError(job.last_error) : null;
                      return (
                        <li
                          key={job.job_name}
                          data-testid={`job-row-${job.job_name}`}
                          className={`flex flex-wrap items-start justify-between gap-3 px-4 py-3 text-sm ${style.row}`}
                        >
                          <div className="min-w-0 flex-1">
                            <p className="font-semibold text-slate-800">{jobDisplayName(job)}</p>
                            <p className="mt-0.5 text-xs text-slate-500">{jobDescription(job)}</p>
                            <p className="mt-1 text-[11px] text-slate-400">
                              {since ? (
                                <span title={formatDateTime(job.last_started_at)}>Last ran {since}</span>
                              ) : (
                                "Has never run on this server"
                              )}
                              {every ? ` · normally runs ${every}` : ""}
                            </p>
                            {errorSummary && (
                              <div className="mt-2 rounded-lg border border-red-200 bg-white px-3 py-2 text-xs">
                                <p className="font-semibold text-red-700">What went wrong: {errorSummary}</p>
                                <details className="mt-1">
                                  <summary className="cursor-pointer text-slate-500 hover:text-slate-700">
                                    Technical details
                                  </summary>
                                  <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] text-slate-600">
                                    {job.last_error}
                                  </pre>
                                </details>
                              </div>
                            )}
                          </div>
                          <span
                            title={style.help}
                            className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold ${style.chip}`}
                          >
                            <StatusIcon size={13} aria-hidden="true" />
                            {style.title}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </>
            )}
          </SectionCard>
        </div>
      )}
    </div>
  );
}
