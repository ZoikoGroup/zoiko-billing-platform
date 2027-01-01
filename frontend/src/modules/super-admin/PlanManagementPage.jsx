import { reasonReady } from "../../utils/reasonRules";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  Building2,
  CheckCircle2,
  CircleSlash,
  Clock,
  Layers,
  Lock,
  RefreshCw,
  Repeat,
  Search,
  Users,
  X,
} from "lucide-react";
import { PageHeader, Modal, Button } from "../../components/billing-ui";
import { listPlanManagementOrganizations, assignOrganizationPlan } from "../../service/commercialService";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { useConfirmationDialog } from "../../components/billing-shared";
import { confirmFirstInvoice, useFirstInvoice } from "./FirstBilling";
import { catalogKeyFor, PLAN_ACCENTS } from "../billing-admin/zoikoPlanCatalog";
import SmartReason from "../../components/SmartReason";

// ── Presentation helpers ────────────────────────────────────────────────────

const FALLBACK_ACCENTS = [
  { from: "#0891B2", to: "#22D3EE", soft: "#ECFEFF", ink: "#0E7490" },
  { from: "#059669", to: "#34D399", soft: "#ECFDF5", ink: "#047857" },
  { from: "#D97706", to: "#FBBF24", soft: "#FFFBEB", ink: "#B45309" },
  { from: "#DB2777", to: "#F472B6", soft: "#FDF2F8", ink: "#BE185D" },
];

function accentFor(plan, index = 0) {
  const key = catalogKeyFor(plan?.plan_code);
  return (key && PLAN_ACCENTS[key]) || FALLBACK_ACCENTS[Math.abs(index) % FALLBACK_ACCENTS.length];
}

const STATUS_META = {
  active: { label: "Active", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  scheduled_change: { label: "Active · change scheduled", cls: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  trialing: { label: "Free trial", cls: "bg-blue-50 text-blue-700 border-blue-200" },
  trial_recovery: { label: "Trial ended · read-only", cls: "bg-amber-50 text-amber-800 border-amber-200" },
  pending: { label: "Awaiting payment", cls: "bg-amber-50 text-amber-800 border-amber-200" },
  past_due: { label: "Past due", cls: "bg-red-50 text-red-700 border-red-200" },
  restricted: { label: "Restricted", cls: "bg-red-50 text-red-700 border-red-200" },
  suspended: { label: "Suspended", cls: "bg-red-50 text-red-700 border-red-200" },
  enterprise_pending: { label: "Enterprise onboarding", cls: "bg-slate-100 text-slate-700 border-slate-200" },
  cancel_at_period_end: { label: "Cancels at period end", cls: "bg-slate-100 text-slate-700 border-slate-200" },
};

// What "change plan" does to an organization in each state — shown in the
// dialog so the operator knows the consequence before confirming.
function consequence(sub, activation) {
  if (!sub) {
    if (activation === "active") return "A subscription is created and activated now. The first Zoiko invoice for the plan is raised.";
    if (activation === "complimentary") return "A subscription is created and activated now at no charge (complimentary). No invoice is raised; the reason is recorded.";
    if (!activation) return "Choose how it should start.";
    return "A subscription is created awaiting payment. The organization activates it by paying from its Zoiko Subscription page.";
  }
  switch (sub.status) {
    case "active":
    case "scheduled_change":
      return "The organization moves to the new plan immediately and stays active. The current billing period is kept; the new price applies from the next renewal. Its entitlements switch now.";
    case "trialing":
      return `The organization stays on its free trial${sub.trial_ends_at ? ` until ${formatDisplayDate(sub.trial_ends_at)}` : ""} — now evaluating the new plan. Paying converts it to the new plan.`;
    case "trial_recovery":
      return "The organization stays in its read-only recovery window on the new plan. Paying converts it to the new plan.";
    case "suspended":
      return "The organization stays suspended — changing the plan does not lift a suspension. Once it pays, it is reactivated on the new plan.";
    default:
      return "The subscription is replaced on the new plan and waits for activation.";
  }
}

const money = (amount, currency) => {
  if (amount == null) return "Custom";
  const n = Number(amount);
  try {
    return n.toLocaleString("en-US", { style: "currency", currency: currency || "USD", maximumFractionDigits: n % 1 ? 2 : 0 });
  } catch {
    return `${currency || ""} ${n}`.trim();
  }
};
const per = (interval) => (interval === "annual" ? "/ yr" : "/ mo");

function StatusPill({ status }) {
  if (!status) {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-semibold text-slate-500">
        <CircleSlash className="h-3 w-3" /> No plan
      </span>
    );
  }
  const m = STATUS_META[status] || { label: status.replace(/_/g, " "), cls: "bg-slate-100 text-slate-700 border-slate-200" };
  return <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${m.cls}`}>{m.label}</span>;
}

function PlanPill({ name, accent }) {
  if (!name) return <span className="text-sm text-slate-400">—</span>;
  return (
    <span className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs font-bold" style={{ background: accent.soft, color: accent.ink }}>
      <span className="h-2 w-2 rounded-full" style={{ background: accent.from }} />
      {name}
    </span>
  );
}

function SummaryTile({ label, value, sub, icon: Icon, accent, active, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`group relative flex min-w-0 flex-col overflow-hidden rounded-2xl border bg-white p-4 text-left transition hover:-translate-y-0.5 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 ${
        active ? "ring-2 ring-offset-2" : ""
      }`}
      style={{ borderColor: active ? accent.from : "#E2E8F0", "--tw-ring-color": accent.from, background: `linear-gradient(160deg, ${accent.soft} 0%, #fff 60%)` }}
    >
      <span className="absolute inset-x-0 top-0 h-1" style={{ background: `linear-gradient(90deg, ${accent.from}, ${accent.to})` }} />
      <div className="mb-3 flex h-9 w-9 items-center justify-center rounded-lg text-white" style={{ background: `linear-gradient(135deg, ${accent.from}, ${accent.to})` }}>
        <Icon className="h-4 w-4" />
      </div>
      <p className="truncate text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-1 text-2xl font-extrabold leading-none tracking-tight text-slate-900 tabular-nums">{value}</p>
      {sub && <p className="mt-1.5 truncate text-[11.5px] font-medium" style={{ color: accent.ink }}>{sub}</p>}
    </button>
  );
}

// ── Change-plan dialog ──────────────────────────────────────────────────────

function ChangePlanDialog({ org, plans, onClose, onDone }) {
  const sub = org.subscription;
  const choosable = plans.filter((p) => p.status === "active" || p.id === sub?.plan_id);
  const [planId, setPlanId] = useState(null);
  const [activation, setActivation] = useState("");              // item 378: the Super Admin chooses, nothing is chosen for them
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  const target = plans.find((p) => p.id === planId) || null;
  const reasonOk = reasonReady(reason);
  const first = useFirstInvoice({ organizationId: sub ? null : org.organization_id, planId: target?.id });
  const held = first.data && !first.data.allowed ? first.data.message : null;
  const { confirm, ConfirmationDialog } = useConfirmationDialog();
  const startOk = sub || (activation === "active" ? Boolean(first.data?.allowed) : Boolean(activation));
  const canSubmit = target && target.id !== sub?.plan_id && startOk && reasonOk && !saving;

  const submit = async () => {
    if (!canSubmit) return;
    if (!sub && activation === "active" && !(await confirmFirstInvoice(confirm, first.data, org.organization_name))) return;
    setSaving(true);
    setError(null);
    try {
      const res = await assignOrganizationPlan(org.organization_id, { planId: target.id, reason: reason.trim(), activation: activation || "pending" });
      onDone(res, target);
    } catch (err) {
      setError(err?.detail || err?.message || "The plan could not be changed.");
      setSaving(false);
    }
  };

  return (
    <Modal
      open
      onClose={() => { if (!saving) onClose(); }}
      closeOnBackdrop={false}
      size="lg"
      icon={Repeat}
      title={`Change plan — ${org.organization_name}`}
      description={`${org.organization_code} · ${org.user_count} user${org.user_count === 1 ? "" : "s"}`}
      ariaLabel={`Change plan for ${org.organization_name}`}
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>Cancel</Button>
          <Button variant="primary" onClick={submit} disabled={!canSubmit} loading={saving}>
            {target ? `${sub ? "Change" : "Assign"} to ${target.plan_name}` : "Choose a plan"}
          </Button>
        </>
      }
    >
      <div className="space-y-5">
        {error && (
          <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm">
          <span className="text-xs font-semibold uppercase tracking-wide text-slate-500">Current</span>
          <PlanPill name={sub?.plan_name} accent={accentFor({ plan_code: sub?.plan_code })} />
          <StatusPill status={sub?.status} />
          {sub?.price_amount != null && (
            <span className="text-xs text-slate-600">{money(sub.price_amount, sub.currency)} {per(sub.billing_interval)}</span>
          )}
          {target && (
            <>
              <ArrowRight className="h-4 w-4 text-slate-400" />
              <PlanPill name={target.plan_name} accent={accentFor(target, plans.indexOf(target))} />
            </>
          )}
        </div>

        <fieldset>
          <legend className="mb-2 text-sm font-semibold text-slate-800">New plan</legend>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2" role="radiogroup" aria-label="New plan">
            {choosable.map((p) => {
              const a = accentFor(p, plans.indexOf(p));
              const isCurrent = p.id === sub?.plan_id;
              const selected = p.id === planId;
              return (
                <button
                  key={p.id}
                  type="button"
                  role="radio"
                  aria-checked={selected}
                  disabled={isCurrent}
                  onClick={() => setPlanId(p.id)}
                  className={`relative flex flex-col overflow-hidden rounded-xl border-2 bg-white p-3.5 text-left transition disabled:cursor-not-allowed disabled:opacity-60 ${
                    selected ? "shadow-md" : "hover:border-slate-300"
                  }`}
                  style={{ borderColor: selected ? a.from : "#E2E8F0", background: selected ? `linear-gradient(160deg, ${a.soft}, #fff 70%)` : undefined }}
                >
                  <span className="absolute inset-x-0 top-0 h-1" style={{ background: `linear-gradient(90deg, ${a.from}, ${a.to})` }} />
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-bold text-slate-900">{p.plan_name}</span>
                    {isCurrent ? (
                      <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-600">Current</span>
                    ) : selected ? (
                      <CheckCircle2 className="h-4 w-4" style={{ color: a.from }} />
                    ) : null}
                  </div>
                  <span className="mt-1 text-lg font-extrabold text-slate-900">
                    {p.is_quote_only || p.price_amount == null ? "Custom" : money(p.price_amount, p.currency)}
                    {!(p.is_quote_only || p.price_amount == null) && <span className="text-xs font-medium text-slate-400"> {per(p.billing_interval)}</span>}
                  </span>
                  <span className="mt-0.5 font-mono text-[11px] text-slate-400">{p.plan_code}</span>
                  {p.max_users != null && <span className="mt-1 text-xs text-slate-600">Up to {Number(p.max_users).toLocaleString("en-US")} users</span>}
                </button>
              );
            })}
          </div>
        </fieldset>

        {!sub && (
          <fieldset>
            <legend className="mb-2 text-sm font-semibold text-slate-800">How should it start?</legend>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              {[
                ["pending", "Awaiting payment", "The org pays to activate"],
                ["active", "Active now (billed)", "First invoice raised"],
                ["complimentary", "Active now (free)", "Complimentary, no invoice"],
              ].map(([value, label, hint]) => (
                <label key={value} className={`rounded-xl border-2 p-3 text-sm transition focus-within:ring-2 focus-within:ring-blue-600 ${value === "active" && held ? "cursor-not-allowed opacity-60" : "cursor-pointer"} ${activation === value ? "border-blue-500 bg-blue-50/50" : "border-slate-200 hover:border-slate-300"}`}>
                  <input type="radio" name="activation" value={value} checked={activation === value} disabled={value === "active" && Boolean(held)} onChange={() => setActivation(value)} className="sr-only" />
                  <span className="block font-semibold text-slate-900">{label}</span>
                  <span className="block text-xs text-slate-500">{hint}</span>
                </label>
              ))}
            </div>
            {held ? <p role="status" className="mt-2 text-xs font-medium text-amber-800">{held}</p> : first.error ? <p role="alert" className="mt-2 text-xs text-red-700">{first.error}</p> : null}
          </fieldset>
        )}

        <div className={`flex items-start gap-2.5 rounded-xl border p-3 text-sm ${sub?.status === "suspended" ? "border-amber-200 bg-amber-50 text-amber-900" : "border-blue-200 bg-blue-50 text-blue-900"}`}>
          {sub?.status === "suspended" ? <Lock className="mt-0.5 h-4 w-4 shrink-0" /> : <Clock className="mt-0.5 h-4 w-4 shrink-0" />}
          <div>
            <p className="font-semibold">What happens</p>
            <p className="mt-0.5 text-[13px] leading-5">{consequence(sub, activation)}</p>
            <p className="mt-1 text-xs opacity-80">The previous subscription is kept as history and the change is recorded in the audit log with your reason.</p>
          </div>
        </div>

        <div>
          <label htmlFor="plan-change-reason" className="mb-1.5 block text-sm font-semibold text-slate-800">
            Reason <span className="text-red-600">*</span>
          </label>
          <textarea
            id="plan-change-reason"
            rows={3}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            maxLength={1000}
            placeholder="e.g. Customer upgraded on the sales call of 2 Dec; contract #1234"
            className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
          />
          <SmartReason ask={target && (sub || activation) ? { staff: true, action: "request", type: "plan_assignment", ids: [org.organization_id, target.id], mode: activation || undefined } : null} value={reason} onPick={setReason} />
          <p className="mt-1 text-xs text-slate-500">Required — stored in the platform and organization audit trails.</p>
        </div>
      </div>
      {ConfirmationDialog}
    </Modal>
  );
}

// ── Page ────────────────────────────────────────────────────────────────────

export default function PlanManagementPage() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [search, setSearch] = useState("");
  const [planFilter, setPlanFilter] = useState("all");      // "all" | plan id | "none"
  const [statusFilter, setStatusFilter] = useState("all");
  const filtersActive = search.trim() !== "" || planFilter !== "all" || statusFilter !== "all";
  const clearFilters = () => { setSearch(""); setPlanFilter("all"); setStatusFilter("all"); };
  const [editing, setEditing] = useState(null);
  const [notice, setNotice] = useState(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await listPlanManagementOrganizations());
    } catch (err) {
      setError(err?.detail || err?.message || "Failed to load organizations.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    if (!notice) return undefined;
    const t = setTimeout(() => setNotice(null), 6000);
    return () => clearTimeout(t);
  }, [notice]);

  const plans = data?.plans || [];
  const summary = data?.summary || { by_plan: {}, by_status: {}, no_plan: 0 };
  const allOrgs = data?.organizations || [];

  const rows = useMemo(() => {
    const q = search.trim().toLowerCase();
    return allOrgs.filter((o) => {
      const s = o.subscription;
      if (planFilter === "none" && s) return false;
      if (planFilter !== "all" && planFilter !== "none" && (!s || String(s.plan_id) !== String(planFilter))) return false;
      if (statusFilter !== "all" && (s?.status || "none") !== statusFilter) return false;
      if (!q) return true;
      return [o.organization_name, o.organization_code, s?.plan_name].some((v) => String(v || "").toLowerCase().includes(q));
    });
  }, [allOrgs, search, planFilter, statusFilter]);

  const statusOptions = useMemo(() => Object.keys(summary.by_status || {}).sort(), [summary]);
  const totalWithPlan = allOrgs.length - (summary.no_plan || 0);

  const onDone = (res, target) => {
    const org = editing;
    setEditing(null);
    setNotice(`${org.organization_name} ${res.action === "assigned" ? "now has" : "moved to"} ${target.plan_name} (${(STATUS_META[res.status]?.label || res.status).toLowerCase()}).`);
    load();
  };

  return (
    <div className="mx-auto max-w-[1440px] space-y-6">
      <PageHeader
        title="Plan Management"
        description="Every organization and its Zoiko plan. Change any organization's plan — each change is audited with a reason."
        icon={Layers}
        actions={
          <Button variant="secondary" icon={RefreshCw} onClick={load} disabled={loading}>
            Refresh
          </Button>
        }
      />

      {notice && (
        <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm font-medium text-emerald-800">
          <CheckCircle2 className="h-4 w-4 shrink-0" /> {notice}
        </div>
      )}
      {error && (
        <div role="alert" className="flex items-center gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertTriangle className="h-5 w-5 shrink-0" />
          <span className="flex-1">{error}</span>
          <Button variant="secondary" size="sm" onClick={load}>Retry</Button>
        </div>
      )}

      {/* Summary tiles double as filters */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-6" data-testid="plan-summary">
        {loading && !data
          ? Array.from({ length: 6 }).map((_, i) => <div key={i} className="h-32 animate-pulse rounded-2xl bg-slate-100" />)
          : (
            <>
              <SummaryTile
                label="All organizations"
                value={allOrgs.length}
                sub={`${totalWithPlan} on a plan`}
                icon={Building2}
                accent={{ from: "#2563EB", to: "#60A5FA", soft: "#EFF6FF", ink: "#1D4ED8" }}
                active={planFilter === "all" && statusFilter === "all"}
                onClick={() => { setPlanFilter("all"); setStatusFilter("all"); }}
              />
              {plans.filter((p) => p.status === "active" || summary.by_plan?.[p.id]).map((p, i) => (
                <SummaryTile
                  key={p.id}
                  label={p.plan_name}
                  value={summary.by_plan?.[p.id] || 0}
                  sub={p.is_quote_only || p.price_amount == null ? "Custom pricing" : `${money(p.price_amount, p.currency)} ${per(p.billing_interval)}`}
                  icon={Layers}
                  accent={accentFor(p, i)}
                  active={String(planFilter) === String(p.id)}
                  onClick={() => { setPlanFilter(String(p.id)); setStatusFilter("all"); }}
                />
              ))}
              <SummaryTile
                label="No plan"
                value={summary.no_plan || 0}
                sub="Never subscribed"
                icon={CircleSlash}
                accent={{ from: "#64748B", to: "#94A3B8", soft: "#F8FAFC", ink: "#475569" }}
                active={planFilter === "none"}
                onClick={() => { setPlanFilter("none"); setStatusFilter("all"); }}
              />
              {(summary.by_status?.suspended || 0) > 0 && (
                <SummaryTile
                  label="Suspended"
                  value={summary.by_status.suspended}
                  sub="Blocked until paid"
                  icon={Lock}
                  accent={{ from: "#DC2626", to: "#F87171", soft: "#FEF2F2", ink: "#B91C1C" }}
                  active={statusFilter === "suspended"}
                  onClick={() => { setPlanFilter("all"); setStatusFilter("suspended"); }}
                />
              )}
            </>
          )}
      </div>

      {/* Toolbar */}
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-[220px] flex-1 sm:max-w-sm">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
          <input
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Search organizations"
            placeholder="Search organization, code or plan"
            className="w-full rounded-xl border border-slate-200 bg-white py-2 pl-9 pr-3 text-sm shadow-sm outline-none transition focus:border-blue-400 focus:ring-2 focus:ring-blue-100"
          />
        </div>
        <select
          aria-label="Filter by plan"
          value={planFilter}
          onChange={(e) => setPlanFilter(e.target.value)}
          className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm shadow-sm"
        >
          <option value="all">All plans</option>
          {plans.map((p) => <option key={p.id} value={String(p.id)}>{p.plan_name}</option>)}
          <option value="none">No plan</option>
        </select>
        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm shadow-sm"
        >
          <option value="all">All statuses</option>
          {statusOptions.map((s) => <option key={s} value={s}>{STATUS_META[s]?.label || s}</option>)}
          <option value="none">No plan</option>
        </select>
        {filtersActive && (
          <button
            type="button"
            onClick={clearFilters}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm font-medium text-slate-600 shadow-sm transition hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900"
          >
            <X className="h-4 w-4" aria-hidden="true" />
            Clear filters
          </button>
        )}
        <span className="ml-auto text-xs font-medium text-slate-500" data-testid="plan-row-count">
          {rows.length} of {allOrgs.length} organizations
        </span>
      </div>

      {/* Table */}
      <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,23,42,0.04)]">
        <div className="overflow-x-auto">
          <table className="w-full min-w-[880px] text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/80 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <th scope="col" className="px-4 py-3">Organization</th>
                <th scope="col" className="px-4 py-3">Users</th>
                <th scope="col" className="px-4 py-3">Current plan</th>
                <th scope="col" className="px-4 py-3">Status</th>
                <th scope="col" className="px-4 py-3">Price</th>
                <th scope="col" className="px-4 py-3">Key date</th>
                <th scope="col" className="px-4 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading && !data && Array.from({ length: 5 }).map((_, i) => (
                <tr key={`sk${i}`}><td colSpan={7} className="px-4 py-3"><div className="h-6 animate-pulse rounded bg-slate-100" /></td></tr>
              ))}
              {!loading && rows.length === 0 && (
                <tr>
                  <td colSpan={7} className="px-4 py-14 text-center text-sm text-slate-500">
                    {allOrgs.length === 0 ? "No organizations yet." : (
                      <>
                        No organizations match these filters.{" "}
                        {filtersActive && (
                          <button type="button" onClick={clearFilters} className="font-semibold text-blue-600 hover:underline">
                            Clear filters
                          </button>
                        )}
                      </>
                    )}
                  </td>
                </tr>
              )}
              {rows.map((o) => {
                const s = o.subscription;
                const planIdx = s ? plans.findIndex((p) => p.id === s.plan_id) : 0;
                const accent = accentFor({ plan_code: s?.plan_code }, planIdx);
                const keyDate = !s ? null
                  : s.status === "trialing" ? ["Trial ends", s.trial_ends_at]
                  : s.status === "trial_recovery" ? ["Read-only until", s.recovery_ends_at]
                  : s.current_period_end ? ["Renews", s.current_period_end]
                  : null;
                return (
                  <tr key={o.organization_id} className="transition-colors hover:bg-blue-50/30" data-testid={`plan-row-${o.organization_id}`}>
                    <td className="px-4 py-3">
                      <button
                        type="button"
                        onClick={() => navigate(`/super-admin/organizations/${o.organization_id}`)}
                        className="text-left font-semibold text-slate-900 hover:text-blue-700 hover:underline"
                      >
                        {o.organization_name}
                      </button>
                      <div className="mt-0.5 flex items-center gap-2">
                        <span className="font-mono text-[11px] text-slate-400">{o.organization_code}</span>
                        {!o.organization_active && (
                          <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-500">Org deactivated</span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-slate-600">
                      <span className="inline-flex items-center gap-1"><Users className="h-3.5 w-3.5 text-slate-400" />{o.user_count}</span>
                    </td>
                    <td className="px-4 py-3"><PlanPill name={s?.plan_name} accent={accent} /></td>
                    <td className="px-4 py-3">
                      <StatusPill status={s?.status} />
                      {s?.is_complimentary && <span className="ml-1.5 text-[11px] font-semibold text-emerald-700">Complimentary</span>}
                    </td>
                    <td className="px-4 py-3 font-semibold text-slate-800 tabular-nums">
                      {s?.price_amount != null ? <>{money(s.price_amount, s.currency)} <span className="text-xs font-medium text-slate-400">{per(s.billing_interval)}</span></> : <span className="text-slate-400">—</span>}
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-600">
                      {keyDate && keyDate[1] ? <><span className="text-slate-400">{keyDate[0]}</span><br />{formatDisplayDate(keyDate[1])}</> : <span className="text-slate-400">—</span>}
                    </td>
                    <td className="px-4 py-3 text-right">
                      <button
                        type="button"
                        onClick={() => setEditing(o)}
                        aria-label={`${s ? "Change plan for" : "Assign a plan to"} ${o.organization_name}`}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-linear-to-r from-blue-600 to-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:brightness-110"
                      >
                        <Repeat className="h-3.5 w-3.5" />
                        {s ? "Change plan" : "Assign plan"}
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {editing && (
        <ChangePlanDialog org={editing} plans={plans} onClose={() => setEditing(null)} onDone={onDone} />
      )}
    </div>
  );
}
