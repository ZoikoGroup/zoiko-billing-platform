import DateInput from "../../components/DateInput";
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  ScrollText,
  Filter,
  RotateCcw,
  Repeat,
  ShieldCheck,
  Settings2,
  Download,
  ArrowRight,
  ChevronDown,
  Code2,
  ShieldAlert,
  RefreshCw,
} from "lucide-react";
import {
  listPlatformAuditLogs,
  listSubscriptionAuditLogs,
  listCommercialAccounts,
  listSuperAdminUsers,
  verifyAuditChain,
} from "../../service/commercialService";
import { PageHeader, DataTable, Modal, Select, SearchInput, Button, Field, HubTabs, SectionCard } from "../../components/billing-ui";
import { Pagination, ErrorState, SuccessMessage } from "../../components/billing-shared";
import { downloadCSV } from "../../utils/export-helpers";
import {
  PAGE_SIZE,
  AUDIT_ACTION_OPTIONS,
  AUDIT_ENTITY_OPTIONS,
  AuditActionBadge,
  SubscriptionLifecycleBadge,
  formatDateTime,
  displayValue,
} from "./constants";
import {
  buildDiffRows,
  summarizeAuditChange,
  metadataRows,
  NO_CHANGES_TOOLTIP,
} from "./auditChangeSummary";
import GovernancePage from "./GovernancePage";
import ConfigurationGovernancePage from "./ConfigurationGovernancePage";
import { plainRate } from "../../utils/rateFormat";

// The audit feeds have no CSV/export endpoint server-side and cap a single
// page at 200 rows, so export walks the paginated feed from the browser. Hard
// ceiling so a filter combination matching a million rows can never hang the
// tab — and the ceiling is always stated in the UI, never silently applied.
const EXPORT_PAGE_LIMIT = 200;
const EXPORT_MAX_ROWS = 5000;

const FOCUS_RING = "focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50";

/* ------------------------------------------------------------------ *
 * Before/after evidence diff
 * ------------------------------------------------------------------ */

// Tax rates read as plain numbers here too ("20", never "20.000000" or "2E+1"), whatever older records stored.
const RATE_FIELDS = new Set(["rate_percent"]);

function formatDiffValue(value, key) {
  if (RATE_FIELDS.has(key) && value != null && plainRate(value) !== null) return plainRate(value);
  if (value === null) return "null";
  if (value === undefined) return "—";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

const CHANGE_META = {
  added: { label: "Added", chip: "bg-emerald-100 text-emerald-700", before: "not set" },
  removed: { label: "Removed", chip: "bg-red-100 text-red-700", after: "removed" },
  changed: { label: "Changed", chip: "bg-amber-100 text-amber-700" },
  unchanged: { label: "Unchanged", chip: "bg-slate-100 text-slate-600" },
};

/**
 * The evidence view for a single audit record: one row per field in the union
 * of old_values / new_values, humanized, before → after, labelled Added /
 * Removed / Unchanged. The exact raw payloads stay available in a collapsed
 * disclosure underneath for anyone who needs the literal JSON (developers,
 * copy-paste of an exact value) — they just no longer lead.
 */
function AuditValueDiff({ oldValues, newValues }) {
  const rows = buildDiffRows(oldValues, newValues);
  const changedCount = rows.filter((r) => r.change !== "unchanged").length;

  return (
    <SectionCard
      variant="standard"
      accent="slate"
      title="Field changes"
      meta={
        rows.length === 0
          ? "No field-level changes recorded"
          : `${changedCount} changed · ${rows.length - changedCount} unchanged`
      }
    >
      {rows.length === 0 ? (
        <p className="text-sm italic text-slate-500">
          This record carries no old/new state payload — it logs an event, not a mutation.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-2xl border border-slate-100">
          <table className="w-full text-left text-sm">
            <thead>
              <tr className="border-b border-slate-100 text-[11px] uppercase tracking-wider text-slate-500">
                <th scope="col" className="px-4 py-2.5 font-semibold">Field</th>
                <th scope="col" className="px-4 py-2.5 font-semibold">Before</th>
                <th scope="col" className="px-4 py-2.5 font-semibold">After</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const meta = CHANGE_META[row.change];
                return (
                  <tr key={row.key} className="border-b border-slate-100 last:border-0 align-top">
                    <th scope="row" className="px-4 py-3 font-semibold text-slate-700">
                      <span className="block">{row.label}</span>
                      {row.change !== "changed" && (
                        <span className={`mt-1 inline-block rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${meta.chip}`}>
                          {meta.label}
                        </span>
                      )}
                    </th>
                    <td className="px-4 py-3 text-slate-500">
                      {row.change === "added" ? (
                        <span className="italic text-slate-400">{meta.before}</span>
                      ) : (
                        <span className="break-words line-through decoration-slate-300">
                          {formatDiffValue(row.oldValue, row.key)}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      {row.change === "removed" ? (
                        <span className="italic text-slate-400">{meta.after}</span>
                      ) : (
                        <span className="block break-words font-semibold text-slate-800">
                          <span className="inline-flex items-center gap-1.5">
                            {row.change !== "added" && (
                              <ArrowRight size={13} className="shrink-0 text-brand-500" aria-hidden="true" />
                            )}
                            {formatDiffValue(row.newValue, row.key)}
                          </span>
                        </span>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </SectionCard>
  );
}

function RawJsonDisclosure({ blocks }) {
  const present = blocks.filter((b) => b.value !== null && b.value !== undefined);
  if (present.length === 0) return null;
  return (
    <details className="group rounded-2xl border border-slate-200 bg-slate-50/60">
      <summary
        className={`flex cursor-pointer list-none items-center gap-2 px-4 py-3 text-xs font-semibold uppercase tracking-wider text-slate-600 hover:text-slate-800 ${FOCUS_RING}`}
      >
        <Code2 size={14} className="text-slate-400" />
        Raw JSON
        <ChevronDown size={14} className="ml-auto text-slate-400 transition-transform group-open:rotate-180" />
      </summary>
      <div className="space-y-3 border-t border-slate-200 px-4 py-4">
        {present.map((block) => (
          <div key={block.label}>
            <p className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-500">{block.label}</p>
            <pre className="max-h-56 overflow-auto rounded-lg bg-white p-3 text-xs leading-5 text-slate-700">
              {JSON.stringify(block.value, null, 2)}
            </pre>
          </div>
        ))}
      </div>
    </details>
  );
}

function DetailSummary({ children }) {
  return (
    <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-xl border border-slate-200 bg-slate-50/60 p-4 text-xs text-slate-600">
      {children}
    </div>
  );
}

// Field diffs for mutations; for event records (no old/new state) a summary
// built from metadata + reason. "—" only when the record carries nothing.
function ChangeSummary({ log, resolveUser }) {
  const summary = summarizeAuditChange(log, { resolveUser });
  if (!summary) {
    return (
      <span className="text-xs text-slate-400" title={NO_CHANGES_TOOLTIP} aria-label={NO_CHANGES_TOOLTIP}>
        —
      </span>
    );
  }
  return (
    <span className="line-clamp-2 text-xs text-slate-600" title={summary.title}>
      {summary.text}
    </span>
  );
}

// The drawer's readable view of an event's context: reason + metadata,
// humanized. The literal JSON stays in the Raw JSON disclosure below it.
function AuditEventDetails({ log, resolveUser }) {
  const rows = metadataRows(log.metadata);
  const summary = summarizeAuditChange(log, { resolveUser });
  const hasReason = Boolean(log.reason && String(log.reason).trim());
  if (rows.length === 0 && !hasReason && !(summary && summary.kind === "event")) return null;
  return (
    <SectionCard variant="standard" accent="slate" title="Event details" meta={summary?.kind === "event" ? summary.text : null}>
      <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[minmax(0,180px)_1fr]">
        {hasReason && (
          <>
            <dt className="font-semibold text-slate-700">Reason</dt>
            <dd className="whitespace-pre-wrap break-words text-slate-700">{log.reason}</dd>
          </>
        )}
        {rows.map((row) => (
          <React.Fragment key={row.key}>
            <dt className="font-semibold text-slate-700" title={row.key}>{row.label}</dt>
            <dd className="break-words text-slate-700">{row.value}</dd>
          </React.Fragment>
        ))}
      </dl>
    </SectionCard>
  );
}

/* ------------------------------------------------------------------ *
 * Quick date ranges
 * ------------------------------------------------------------------ */

const DATE_PRESETS = [
  { key: "today", label: "Today" },
  { key: "last_7_days", label: "Last 7 days" },
  { key: "last_30_days", label: "Last 30 days" },
  { key: "custom", label: "Custom" },
];

function isoDay(date) {
  const month = `${date.getMonth() + 1}`.padStart(2, "0");
  const day = `${date.getDate()}`.padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

// Inclusive day bounds, matching the backend's date_from/date_to semantics
// (both are compared against midnight-anchored local day starts).
function presetBounds(presetKey) {
  const today = new Date();
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  if (presetKey === "today") return { from: isoDay(start), to: isoDay(start) };
  if (presetKey === "last_7_days") {
    const from = new Date(start);
    from.setDate(from.getDate() - 6);
    return { from: isoDay(from), to: isoDay(start) };
  }
  if (presetKey === "last_30_days") {
    const from = new Date(start);
    from.setDate(from.getDate() - 29);
    return { from: isoDay(from), to: isoDay(start) };
  }
  return null;
}

function detectPreset(dateFrom, dateTo) {
  if (!dateFrom && !dateTo) return "custom";
  const match = DATE_PRESETS.find((preset) => {
    const bounds = presetBounds(preset.key);
    return bounds && bounds.from === dateFrom && bounds.to === dateTo;
  });
  return match ? match.key : "custom";
}

// How long a typed date sits before it is applied as a filter.
export const DATE_FILTER_DEBOUNCE_MS = 400;

// A native date input reports a full yyyy-mm-dd value as soon as every
// segment holds *something* — so typing the year 2026 digit by digit emits
// 0002-…, 0020-…, 0202-… before 2026-…. Only a 4-digit year in a sane range
// counts as a finished date; anything else is still being typed.
export function isCompleteFilterDate(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || "");
  if (!match) return false;
  const year = Number(match[1]);
  if (year < 1900 || year > 9999) return false;
  const parsed = new Date(Date.UTC(year, Number(match[2]) - 1, Number(match[3])));
  return (
    parsed.getUTCFullYear() === year &&
    parsed.getUTCMonth() === Number(match[2]) - 1 &&
    parsed.getUTCDate() === Number(match[3])
  );
}

const DATE_INPUT_CLASS =
  "w-full rounded-xl border bg-white px-3 py-2.5 text-sm text-slate-700 focus:border-brand-300 focus:outline-none focus:ring-2 focus:ring-brand/30";

/**
 * One From/To bound. Holds its own draft of what is being typed and only hands
 * a value up (debounced) once it is a complete date or deliberately cleared,
 * so keyboard entry of DD, MM, YYYY never round-trips half a date through the
 * filter state — and never fires a request for one.
 */
function DateBoundInput({ id, label, value, onDraftChange, onCommit, error }) {
  const [draft, setDraft] = useState(value || "");
  const [incomplete, setIncomplete] = useState(false);
  const [touched, setTouched] = useState(false);
  const draftRef = useRef(value || "");
  const timerRef = useRef(null);

  // An external change (a preset) wins over the draft and cancels any pending
  // commit of what was typed before. (Reset remounts this input instead, so
  // half-typed segments the browser holds outside `value` are cleared too.)
  useEffect(() => {
    const external = value || "";
    if (external === draftRef.current) return;
    clearTimeout(timerRef.current);
    draftRef.current = external;
    setDraft(external);
    setIncomplete(false);
    setTouched(false);
  }, [value]);

  useEffect(() => () => clearTimeout(timerRef.current), []);

  const handleChange = (e) => {
    const next = e.target.value;
    // badInput: some segments filled, others not (the browser reports "").
    const partial = Boolean(e.target.validity?.badInput) || (next !== "" && !isCompleteFilterDate(next));
    draftRef.current = next;
    setDraft(next);
    setIncomplete(partial);
    onDraftChange?.(partial ? null : next);
    clearTimeout(timerRef.current);
    if (partial) return;
    timerRef.current = setTimeout(() => onCommit(next), DATE_FILTER_DEBOUNCE_MS);
  };

  const fieldError = error || null;              // a half-typed date is explained by the date field itself

  return (
    <Field label={label} htmlFor={id} error={fieldError}>
      <DateInput compact
        id={id}
        min="1900-01-01"
        max="9999-12-31"
        value={draft}
        onChange={handleChange}
        onBlur={() => setTouched(true)}
        aria-invalid={fieldError ? true : undefined}
        className={`${DATE_INPUT_CLASS} ${fieldError ? "border-amber-300" : "border-slate-200"}`}
      />
    </Field>
  );
}

/* ------------------------------------------------------------------ *
 * Shared filter bar — used by both audit tabs
 * ------------------------------------------------------------------ */

/**
 * One filter bar for both audit tabs, parameterized by which extra fields the
 * tab has (Platform Events adds Action + Entity type). Extracted because the
 * two tabs previously carried copy-pasted bars that could drift apart — the
 * quick-date-range presets in particular only stay correct in one place.
 */
function AuditFilterBar({
  idPrefix,
  search,
  onSearchChange,
  searchPlaceholder,
  organizationId,
  onOrganizationChange,
  orgOptions,
  actorId,
  onActorChange,
  actorOptions,
  dateFrom,
  dateTo,
  onDateFromChange,
  onDateToChange,
  showAction = false,
  action = "",
  onActionChange,
  showEntityType = false,
  entityType = "",
  onEntityTypeChange,
  onReset,
  onExport,
  exporting = false,
  exportBlockedReason = null,
  optionsError = null,
  onRetryOptions,
}) {
  // The selected preset is explicit state, not re-derived from the dates on
  // every render: deriving it hid the From/To inputs (unmounting the one being
  // typed in) the moment a typed range happened to equal a preset, and made
  // "Custom" a no-op once a preset was active, so the bounds could not be
  // typed at all.
  const [presetMode, setPresetMode] = useState(() => detectPreset(dateFrom, dateTo));
  const activePreset = presetMode;
  const [dateInputsKey, setDateInputsKey] = useState(0);

  // What the two inputs currently hold: a complete date, "" (cleared) or null
  // (partially typed). Kept in a ref so a debounced commit sees both bounds.
  const draftsRef = useRef({ from: dateFrom || "", to: dateTo || "" });
  const appliedRef = useRef({ from: dateFrom || "", to: dateTo || "" });
  const [rangeInvalid, setRangeInvalid] = useState(false);

  // A preset whose bounds no longer hold (e.g. after Reset) is no longer
  // that preset.
  useEffect(() => {
    appliedRef.current = { from: dateFrom || "", to: dateTo || "" };
    setPresetMode((mode) => {
      if (mode === "custom") return mode;
      const bounds = presetBounds(mode);
      return bounds && bounds.from === dateFrom && bounds.to === dateTo ? mode : "custom";
    });
  }, [dateFrom, dateTo]);

  const updateRangeValidity = () => {
    const { from, to } = draftsRef.current;
    const invalid = Boolean(from && to && from > to);
    setRangeInvalid(invalid);
    return invalid;
  };

  const commitTypedRange = () => {
    if (updateRangeValidity()) return; // never send a range that cannot match
    const { from, to } = draftsRef.current;
    if (from !== null && from !== appliedRef.current.from) onDateFromChange(from);
    if (to !== null && to !== appliedRef.current.to) onDateToChange(to);
  };

  const setDraft = (bound) => (value) => {
    draftsRef.current = { ...draftsRef.current, [bound]: value };
    // Typing (or picking) a bound by hand is a custom range by definition.
    setPresetMode("custom");
  };

  const applyPreset = (presetKey) => {
    setPresetMode(presetKey);
    if (presetKey === "custom") return; // keep the current bounds, show the inputs
    const bounds = presetBounds(presetKey);
    if (!bounds) return;
    draftsRef.current = { from: bounds.from, to: bounds.to };
    setRangeInvalid(false);
    onDateFromChange(bounds.from);
    onDateToChange(bounds.to);
  };

  const handleReset = () => {
    setPresetMode("custom");
    draftsRef.current = { from: "", to: "" };
    setRangeInvalid(false);
    // Remount the date inputs so segments the browser holds outside `value`
    // (a half-typed date) are cleared too.
    setDateInputsKey((k) => k + 1);
    onReset?.();
  };

  return (
    <SectionCard
      variant="standard"
      accent="slate"
      icon={Filter}
      title="Filters"
      actions={
        <div className="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            variant="secondary"
            icon={Download}
            onClick={onExport}
            loading={exporting}
            title={
              exportBlockedReason ||
              `Export the rows matching these filters as CSV (up to ${EXPORT_MAX_ROWS.toLocaleString()} rows)`
            }
          >
            {exporting ? "Exporting…" : "Export CSV"}
          </Button>
          <Button size="sm" variant="ghost" icon={RotateCcw} onClick={handleReset}>
            Reset
          </Button>
        </div>
      }
    >
      {exportBlockedReason && (
        <p className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          {exportBlockedReason}
        </p>
      )}

      {optionsError && (
        <p className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          <span>{optionsError}</span>
          {onRetryOptions && (
            <button type="button" onClick={onRetryOptions} className="font-semibold underline">
              Retry
            </button>
          )}
        </p>
      )}

      <div className="mb-3 flex flex-wrap items-center gap-2">
        <span className="text-xs font-semibold uppercase tracking-wider text-slate-600">Date range</span>
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Quick date range">
          {DATE_PRESETS.map((preset) => {
            const active = activePreset === preset.key;
            return (
              <button
                key={preset.key}
                type="button"
                onClick={() => applyPreset(preset.key)}
                aria-pressed={active}
                className={`rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-colors ${FOCUS_RING} ${
                  active
                    ? "border-brand-500 bg-brand-50 text-brand-700"
                    : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                }`}
              >
                {preset.label}
              </button>
            );
          })}
        </div>
        {activePreset === "custom" && (
          <span className="text-xs text-slate-500">
            {dateFrom || dateTo ? "Custom range — set the bounds below." : "All dates — set the bounds below."}
          </span>
        )}
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-4">
        <Field label="Search" htmlFor={`${idPrefix}-search`}>
          <SearchInput id={`${idPrefix}-search`} value={search} onChange={onSearchChange} placeholder={searchPlaceholder} />
        </Field>
        {showAction && (
          <Field label="Action" htmlFor={`${idPrefix}-action`}>
            <Select
              id={`${idPrefix}-action`}
              value={action}
              onChange={onActionChange}
              options={AUDIT_ACTION_OPTIONS}
              placeholder="All actions"
            />
          </Field>
        )}
        {showEntityType && (
          <Field label="Entity type" htmlFor={`${idPrefix}-entity`}>
            <Select
              id={`${idPrefix}-entity`}
              value={entityType}
              onChange={onEntityTypeChange}
              options={AUDIT_ENTITY_OPTIONS}
              placeholder="All entities"
            />
          </Field>
        )}
        <Field label="Organization" htmlFor={`${idPrefix}-org`}>
          <Select
            id={`${idPrefix}-org`}
            value={organizationId}
            onChange={onOrganizationChange}
            options={orgOptions}
            placeholder="All organizations"
          />
        </Field>
        <Field label="Actor" htmlFor={`${idPrefix}-actor`}>
          <Select
            id={`${idPrefix}-actor`}
            value={actorId}
            onChange={onActorChange}
            options={actorOptions}
            placeholder="All actors"
          />
        </Field>
        {/* Always rendered: a preset fills them, and typing in either one
            switches the preset to Custom without the input going away. */}
        <DateBoundInput
          key={`from-${dateInputsKey}`}
          id={`${idPrefix}-date-from`}
          label="From"
          value={dateFrom}
          onDraftChange={setDraft("from")}
          onCommit={commitTypedRange}
        />
        <DateBoundInput
          key={`to-${dateInputsKey}`}
          id={`${idPrefix}-date-to`}
          label="To"
          value={dateTo}
          onDraftChange={setDraft("to")}
          onCommit={commitTypedRange}
          error={rangeInvalid ? "To is before From — adjust the dates. This range was not applied." : null}
        />
      </div>
    </SectionCard>
  );
}

/* ------------------------------------------------------------------ *
 * Tabs
 * ------------------------------------------------------------------ */

const TABS = [
  { key: "platform", label: "Platform Events" },
  { key: "subscriptions", label: "Subscription Activity" },
];

function TabBar({ tab, onChange }) {
  return (
    <div className="inline-flex flex-wrap rounded-xl border border-slate-200 bg-white p-1" role="tablist" aria-label="Audit feeds">
      {TABS.map((t) => (
        <button
          key={t.key}
          type="button"
          role="tab"
          aria-selected={tab === t.key}
          onClick={() => onChange(t.key)}
          className={`rounded-lg px-3.5 py-1.5 text-sm font-semibold transition-colors ${FOCUS_RING} ${
            tab === t.key ? "bg-slate-800 text-white shadow-sm" : "text-slate-600 hover:bg-slate-50"
          }`}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

// This hub ("Audit & Evidence" in the flat Reporting sidebar section) also
// absorbs the two standalone governance pages that conceptually belong here
// as in-page tabs, deep-linkable via ?tab=. Their own standalone routes
// (/super-admin/governance/data, /super-admin/governance/configuration)
// keep working unchanged — this hub just offers a second path to the same
// components, which render with `embedded` so only the hub's header shows.
//
// Each tab carries its own title/description: the header used to branch on
// the URL path only, so switching tabs left a header describing a different
// tab sitting directly above the embedded page's own header. The former
// `/super-admin/governance/security-events` alias is now a redirect in
// App.jsx (it rendered this identical feed under a "Security Events" title
// with no filter actually isolating security events).
const HUB_TABS = [
  {
    key: "audit",
    label: "Audit Logs",
    icon: ScrollText,
    title: "Audit & Evidence",
    description:
      "Platform-plane audit trail plus subscription lifecycle activity across all organizations.",
  },
  {
    key: "data-governance",
    label: "Data Governance",
    icon: ShieldCheck,
    title: "Data Governance",
    description:
      "Problems the platform has detected that need a person, the emergency stop for invoicing, and support access, all in one place.",
  },
  {
    key: "configuration-governance",
    label: "Configuration Governance",
    icon: Settings2,
    title: "Configuration Governance",
    description:
      "A read-only overview of how the platform is set up: the switches admins can change, the limits built into the code, and which services this server is connected to.",
  },
];
const VALID_HUB_TABS = HUB_TABS.map((t) => t.key);

const PLATFORM_EXPORT_HEADERS = [
  "id",
  "created_at",
  "actor_email",
  "actor_role",
  "action",
  "entity_type",
  "entity_id",
  "organization_id",
  "organization_name",
  "reason",
  "correlation_id",
  "old_values",
  "new_values",
  "metadata",
];

const SUBSCRIPTION_EXPORT_HEADERS = [
  "id",
  "created_at",
  "actor_email",
  "action",
  "lifecycle_event",
  "subscription_id",
  "organization_id",
  "organization_name",
  "organization_code",
  "old_values",
  "new_values",
];

function platformExportRow(log) {
  return [
    log.id,
    log.created_at,
    log.actor_email,
    log.actor_role,
    log.action,
    log.entity_type,
    log.entity_id,
    log.organization_id,
    log.organization_name,
    log.reason,
    log.correlation_id,
    JSON.stringify(log.old_values ?? {}),
    JSON.stringify(log.new_values ?? {}),
    JSON.stringify(log.metadata ?? {}),
  ];
}

function subscriptionExportRow(log) {
  return [
    log.id,
    log.created_at,
    log.actor_email,
    log.action,
    log.lifecycle_event,
    log.subscription_id,
    log.organization_id,
    log.organization_name,
    log.organization_code,
    JSON.stringify(log.old_values ?? {}),
    JSON.stringify(log.new_values ?? {}),
  ];
}

function todayStamp() {
  return isoDay(new Date());
}

export default function AuditLogsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialHubTab = VALID_HUB_TABS.includes(searchParams.get("tab")) ? searchParams.get("tab") : "audit";
  const [activeHubTab, setActiveHubTabState] = useState(initialHubTab);
  const setActiveHubTab = useCallback(
    (key) => {
      setActiveHubTabState(key);
      setSearchParams({ tab: key }, { replace: true });
    },
    [setSearchParams]
  );
  const activeTabMeta = HUB_TABS.find((t) => t.key === activeHubTab) || HUB_TABS[0];

  const [tab, setTab] = useState("platform");

  // ── Platform Events (PlatformAuditLog: CommercialPlan + Organization) ────
  const [logs, setLogs] = useState([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [selected, setSelected] = useState(null);
  const [sortDir, setSortDir] = useState("desc");

  const [search, setSearch] = useState("");
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [organizationId, setOrganizationId] = useState("");
  const [actorId, setActorId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  const [orgOptions, setOrgOptions] = useState([]);
  const [actorOptions, setActorOptions] = useState([]);
  const [optionsError, setOptionsError] = useState(null);

  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState(null);

  // Export messages belong to the tab that produced them: a "nothing to
  // export" from an empty Subscription Activity tab must not stay on screen
  // over a Platform Events table full of rows.
  const switchTab = useCallback((next) => {
    setTab(next);
    setNotice(null);
    setExportError(null);
  }, []);
  const [notice, setNotice] = useState(null);

  const [chainStatus, setChainStatus] = useState(null);
  const [verifyingChain, setVerifyingChain] = useState(false);

  const checkChain = useCallback(async () => {
    setVerifyingChain(true);
    try {
      const res = await verifyAuditChain();
      setChainStatus(res);
    } catch (err) {
      setChainStatus({ verified: false, message: err?.message || "Failed to verify chain" });
    } finally {
      setVerifyingChain(false);
    }
  }, []);

  useEffect(() => {
    if (tab === "platform") {
      checkChain();
    }
  }, [tab, checkChain]);

  const loadFilterOptions = useCallback(() => {
    let cancelled = false;
    setOptionsError(null);
    (async () => {
      try {
        const [orgs, users] = await Promise.all([
          listCommercialAccounts({ limit: 200 }),
          listSuperAdminUsers({ limit: 200 }),
        ]);
        if (cancelled) return;
        setOrgOptions(
          (orgs.accounts || []).map((a) => ({ value: a.organization_id, label: a.organization_name }))
        );
        setActorOptions((users.users || []).map((u) => ({ value: u.id, label: u.email })));
      } catch (err) {
        // The feed itself still works without these dropdowns, but an empty
        // Organization/Actor list looks identical to "there are none" — so
        // say so instead of failing silently.
        if (!cancelled) {
          setOptionsError(
            `Organization and actor filter options could not be loaded: ${err?.message || "unknown error"}. Other filters still work.`
          );
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => loadFilterOptions(), [loadFilterOptions]);

  // Filter set (no pagination) — shared by the paged load and the CSV export
  // so what you export is exactly what you are looking at.
  const platformFilters = useMemo(() => {
    const params = { order: sortDir };
    if (search) params.search = search;
    if (action) params.action = action;
    if (entityType) params.entity_type = entityType;
    if (organizationId) params.organization_id = organizationId;
    if (actorId) params.actor_id = actorId;
    if (dateFrom) params.date_from = dateFrom;
    if (dateTo) params.date_to = dateTo;
    return params;
  }, [search, action, entityType, organizationId, actorId, dateFrom, dateTo, sortDir]);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await listPlatformAuditLogs({
        ...platformFilters,
        skip: (page - 1) * PAGE_SIZE,
        limit: PAGE_SIZE,
      });
      setLogs(data.logs || []);
      setTotal(data.total || 0);
    } catch (err) {
      setError(err?.message || "Failed to load platform audit logs.");
      setLogs([]);
      setTotal(0);
    } finally {
      setLoading(false);
    }
  }, [page, platformFilters]);

  useEffect(() => {
    if (tab === "platform") loadLogs();
  }, [tab, loadLogs]);

  const resetFilters = () => {
    setSearch("");
    setAction("");
    setEntityType("");
    setOrganizationId("");
    setActorId("");
    setDateFrom("");
    setDateTo("");
    setPage(1);
  };

  const onSort = (key) => {
    if (key !== "created_at") return;
    setSortDir((dir) => (dir === "desc" ? "asc" : "desc"));
    setPage(1);
  };

  // user id → email, from the Actor dropdown's options, so an assignment
  // event can say who it was assigned to without showing a raw id.
  const resolveUser = useCallback(
    (id) => actorOptions.find((option) => String(option.value) === String(id))?.label || null,
    [actorOptions]
  );

  const columns = useMemo(
    () => [
      {
        key: "created_at",
        label: "Timestamp",
        sortable: true,
        render: (row) => <span className="whitespace-nowrap text-xs text-slate-500">{formatDateTime(row.created_at)}</span>,
      },
      {
        key: "actor",
        label: "Actor",
        render: (row) => (
          <span className="text-xs font-medium text-slate-700">{row.actor_label || row.actor_email || "System"}</span>
        ),
      },
      {
        key: "action",
        label: "Action",
        render: (row) => <AuditActionBadge value={row.action} />,
      },
      {
        key: "entity",
        label: "Entity",
        hideBelow: "xl",
        render: (row) => (
          <span className="text-xs text-slate-600">
            {row.entity_type}
            {row.entity_id ? <span className="text-slate-500"> #{row.entity_id}</span> : null}
          </span>
        ),
      },
      {
        key: "organization",
        label: "Organization",
        hideBelow: "lg",
        render: (row) => (
          <span className="text-xs text-slate-600">{row.organization_name || "Platform"}</span>
        ),
      },
      {
        key: "changes",
        label: "Changes",
        hideBelow: "xl",
        render: (row) => <ChangeSummary log={row} resolveUser={resolveUser} />,
      },
      {
        key: "view",
        label: "",
        width: 110,
        render: (row) => (
          <Button size="sm" variant="ghost" onClick={() => setSelected(row)}>
            View
          </Button>
        ),
      },
    ],
    [resolveUser]
  );

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  // ── Subscription Activity (billing_audit_logs projection, read-only) ─────
  const [subLogs, setSubLogs] = useState([]);
  const [subTotal, setSubTotal] = useState(0);
  const [subPage, setSubPage] = useState(1);
  const [subLoading, setSubLoading] = useState(true);
  const [subError, setSubError] = useState(null);
  const [subSelected, setSubSelected] = useState(null);
  const [subSortDir, setSubSortDir] = useState("desc");

  const [subSearch, setSubSearch] = useState("");
  const [subOrganizationId, setSubOrganizationId] = useState("");
  const [subActorId, setSubActorId] = useState("");
  const [subDateFrom, setSubDateFrom] = useState("");
  const [subDateTo, setSubDateTo] = useState("");

  const subscriptionFilters = useMemo(() => {
    const params = { order: subSortDir };
    if (subSearch) params.search = subSearch;
    if (subOrganizationId) params.organization_id = subOrganizationId;
    if (subActorId) params.actor_id = subActorId;
    if (subDateFrom) params.date_from = subDateFrom;
    if (subDateTo) params.date_to = subDateTo;
    return params;
  }, [subSearch, subOrganizationId, subActorId, subDateFrom, subDateTo, subSortDir]);

  const loadSubscriptionLogs = useCallback(async () => {
    setSubLoading(true);
    setSubError(null);
    try {
      const data = await listSubscriptionAuditLogs({
        ...subscriptionFilters,
        skip: (subPage - 1) * PAGE_SIZE,
        limit: PAGE_SIZE,
      });
      setSubLogs(data.logs || []);
      setSubTotal(data.total || 0);
    } catch (err) {
      setSubError(err?.message || "Failed to load subscription activity.");
      setSubLogs([]);
      setSubTotal(0);
    } finally {
      setSubLoading(false);
    }
  }, [subPage, subscriptionFilters]);

  useEffect(() => {
    if (tab === "subscriptions") loadSubscriptionLogs();
  }, [tab, loadSubscriptionLogs]);

  const resetSubFilters = () => {
    setSubSearch("");
    setSubOrganizationId("");
    setSubActorId("");
    setSubDateFrom("");
    setSubDateTo("");
    setSubPage(1);
  };

  const onSubSort = (key) => {
    if (key !== "created_at") return;
    setSubSortDir((dir) => (dir === "desc" ? "asc" : "desc"));
    setSubPage(1);
  };

  const subscriptionColumns = useMemo(
    () => [
      {
        key: "created_at",
        label: "Timestamp",
        sortable: true,
        render: (row) => <span className="whitespace-nowrap text-xs text-slate-500">{formatDateTime(row.created_at)}</span>,
      },
      {
        key: "actor",
        label: "Actor",
        render: (row) => <span className="text-xs font-medium text-slate-700">{row.actor_label || row.actor_email || "System"}</span>,
      },
      {
        key: "event",
        label: "Event",
        render: (row) => <SubscriptionLifecycleBadge value={row.lifecycle_event} />,
      },
      {
        key: "subscription",
        label: "Subscription",
        hideBelow: "xl",
        render: (row) => (
          <span className="text-xs text-slate-600">
            {row.subscription_id ? <>Subscription <span className="text-slate-500">#{row.subscription_id}</span></> : "—"}
          </span>
        ),
      },
      {
        key: "organization",
        label: "Organization",
        hideBelow: "lg",
        render: (row) => (
          <span>
            <span className="block text-xs font-medium text-slate-700">{row.organization_name}</span>
            <span className="block text-[11px] text-slate-500">{row.organization_code}</span>
          </span>
        ),
      },
      {
        key: "changes",
        label: "Changes",
        hideBelow: "xl",
        render: (row) => <ChangeSummary log={row} resolveUser={resolveUser} />,
      },
      {
        key: "view",
        label: "",
        width: 110,
        render: (row) => (
          <Button size="sm" variant="ghost" onClick={() => setSubSelected(row)}>
            View
          </Button>
        ),
      },
    ],
    [resolveUser]
  );

  const subTotalPages = Math.max(1, Math.ceil(subTotal / PAGE_SIZE));

  /* ── Export ─────────────────────────────────────────────────────────── */

  const runExport = useCallback(async ({ fetchPage, total: matchTotal, headers, toRow, filename }) => {
    setExporting(true);
    setNotice(null);
    setExportError(null);
    try {
      const rows = [];
      let skip = 0;
      while (rows.length < EXPORT_MAX_ROWS) {
        const data = await fetchPage(skip, EXPORT_PAGE_LIMIT);
        // A non-JSON reply (e.g. a proxy's HTML error page) comes back from the
        // API client as text; reading `.logs` off it used to yield [] and report
        // "nothing to export" instead of the failure it was.
        if (!data || !Array.isArray(data.logs)) {
          throw new Error("the audit log service returned an unexpected response");
        }
        const batch = data.logs;
        rows.push(...batch);
        if (batch.length < EXPORT_PAGE_LIMIT) break;
        skip += EXPORT_PAGE_LIMIT;
      }
      if (rows.length === 0) {
        if (matchTotal > 0) {
          // The table says rows match; an empty export is a failure, not "no data".
          setExportError(`Export failed: the server returned no rows although ${matchTotal.toLocaleString()} match these filters. Try again.`);
        } else {
          setNotice("No rows matched the current filters — nothing to export.");
        }
        return;
      }
      downloadCSV(rows.map(toRow), headers, filename);
      if (rows.length >= EXPORT_MAX_ROWS && matchTotal > EXPORT_MAX_ROWS) {
        setNotice(
          `Exported the first ${rows.length.toLocaleString()} of ${matchTotal.toLocaleString()} matching rows (export cap ${EXPORT_MAX_ROWS.toLocaleString()}). Narrow the date range to capture the rest.`
        );
      } else {
        setNotice(`Exported ${rows.length.toLocaleString()} row(s) matching the current filters.`);
      }
    } catch (err) {
      // A failed export is an error, not a success notice: routing it through
      // SuccessMessage would paint a rejected request green.
      setNotice(null);
      setExportError(`Export failed: ${err?.message || "unknown error"}`);
    } finally {
      setExporting(false);
    }
  }, []);

  const exportPlatformLogs = useCallback(
    () =>
      runExport({
        fetchPage: (skip, limit) => listPlatformAuditLogs({ ...platformFilters, skip, limit }),
        total,
        headers: PLATFORM_EXPORT_HEADERS,
        toRow: platformExportRow,
        filename: `platform-audit-logs-${todayStamp()}.csv`,
      }),
    [runExport, platformFilters, total]
  );

  const exportSubscriptionLogs = useCallback(
    () =>
      runExport({
        fetchPage: (skip, limit) => listSubscriptionAuditLogs({ ...subscriptionFilters, skip, limit }),
        total: subTotal,
        headers: SUBSCRIPTION_EXPORT_HEADERS,
        toRow: subscriptionExportRow,
        filename: `subscription-audit-logs-${todayStamp()}.csv`,
      }),
    [runExport, subscriptionFilters, subTotal]
  );

  const sortNote = (dir) =>
    dir === "desc"
      ? "Sorted by timestamp, newest first — server-side, across the whole filtered set."
      : "Sorted by timestamp, oldest first — server-side, across the whole filtered set.";

  // The cap notice names the first rows the export will actually contain, which
  // depends on the current sort — hardcoding "newest first" would lie whenever
  // the operator has flipped the feed to oldest-first.
  const firstRowsLabel = (dir) => (dir === "desc" ? "newest first" : "oldest first");
  const platformExportNote =
    total > EXPORT_MAX_ROWS
      ? `${total.toLocaleString()} rows match these filters; CSV export is capped at ${EXPORT_MAX_ROWS.toLocaleString()} rows, ${firstRowsLabel(sortDir)}.`
      : null;
  const subExportNote =
    subTotal > EXPORT_MAX_ROWS
      ? `${subTotal.toLocaleString()} rows match these filters; CSV export is capped at ${EXPORT_MAX_ROWS.toLocaleString()} rows, ${firstRowsLabel(subSortDir)}.`
      : null;

  return (
    <div>
      <PageHeader
        title={activeTabMeta.title}
        description={activeTabMeta.description}
        icon={activeTabMeta.icon}
        accent="slate"
        meta={
          activeHubTab === "audit" ? (
            tab === "platform" ? (
              <span>
                {displayValue(total)} log(s) match the current filters
                {total > 0 && ` · ${sortNote(sortDir)}`}
              </span>
            ) : (
              <span>
                {displayValue(subTotal)} event(s) match the current filters
                {subTotal > 0 && ` · ${sortNote(subSortDir)}`}
              </span>
            )
          ) : null
        }
      />

      <HubTabs tabs={HUB_TABS} active={activeHubTab} onChange={setActiveHubTab} label="Audit & Evidence sections" accent="slate" />

      {activeHubTab === "data-governance" ? (
        <div className="mt-6">
          <GovernancePage embedded />
        </div>
      ) : activeHubTab === "configuration-governance" ? (
        <div className="mt-6">
          <ConfigurationGovernancePage embedded />
        </div>
      ) : (
        <>
          <div className="mt-6">
            <TabBar tab={tab} onChange={switchTab} />
          </div>

          {notice && (
            <div className="mt-4">
              <SuccessMessage message={notice} onDismiss={() => setNotice(null)} />
            </div>
          )}

          {exportError && (
            <div
              role="alert"
              className="mt-4 flex items-start justify-between gap-3 rounded-2xl border border-red-200 bg-red-50 p-4"
            >
              <p className="text-sm font-semibold text-red-700">{exportError}</p>
              <button
                type="button"
                onClick={() => setExportError(null)}
                className="shrink-0 text-xs font-semibold text-red-600 hover:text-red-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50"
              >
                Dismiss
              </button>
            </div>
          )}

          {/* ── Hash Chain Verification Banner ── */}
          {tab === "platform" && (chainStatus || verifyingChain) && (
            <div
              role="status"
              className={`mt-4 flex flex-wrap items-center justify-between gap-3 rounded-2xl border p-4 ${
                !chainStatus
                  ? "border-slate-200 bg-slate-50"
                  : chainStatus.verified
                  ? "border-emerald-200 bg-emerald-50"
                  : "border-red-200 bg-red-50"
              }`}
            >
              <div className="flex items-start gap-3">
                {!chainStatus ? (
                  <RefreshCw className="mt-0.5 h-5 w-5 shrink-0 animate-spin text-slate-400" />
                ) : chainStatus.verified ? (
                  <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
                ) : (
                  <ShieldAlert className="mt-0.5 h-5 w-5 shrink-0 text-red-600" />
                )}
                <div>
                  <p className={`text-sm font-semibold ${!chainStatus ? "text-slate-600" : chainStatus.verified ? "text-emerald-800" : "text-red-700"}`}>
                    {!chainStatus
                      ? "Verifying the audit trail’s tamper-evident hash chain…"
                      : chainStatus.verified
                      ? "Audit trail intact"
                      : "Integrity check failed"}
                  </p>
                  {chainStatus && (
                    <p className={`mt-0.5 text-xs ${chainStatus.verified ? "text-emerald-700" : "text-red-700"}`}>
                      {chainStatus.verified
                        ? `Every one of ${chainStatus.total_records?.toLocaleString() ?? "—"} hashed record(s) links to the one before it — nothing has been altered or removed.`
                        : chainStatus.message}
                    </p>
                  )}
                </div>
              </div>
              {chainStatus && (
                <Button size="sm" variant="secondary" icon={RotateCcw} loading={verifyingChain} onClick={checkChain}>
                  Re-verify
                </Button>
              )}
            </div>
          )}

          {tab === "platform" ? (
            <div className="mt-4 space-y-4">
              <>
                  <AuditFilterBar
                    idPrefix="audit"
                    search={search}
                    onSearchChange={(value) => {
                      setSearch(value);
                      setPage(1);
                    }}
                    searchPlaceholder="Entity or action…"
                    organizationId={organizationId}
                    onOrganizationChange={(value) => {
                      setOrganizationId(value);
                      setPage(1);
                    }}
                    orgOptions={orgOptions}
                    actorId={actorId}
                    onActorChange={(value) => {
                      setActorId(value);
                      setPage(1);
                    }}
                    actorOptions={actorOptions}
                    dateFrom={dateFrom}
                    dateTo={dateTo}
                    onDateFromChange={(value) => {
                      setDateFrom(value);
                      setPage(1);
                    }}
                    onDateToChange={(value) => {
                      setDateTo(value);
                      setPage(1);
                    }}
                    showAction
                    action={action}
                    onActionChange={(value) => {
                      setAction(value);
                      setPage(1);
                    }}
                    showEntityType
                    entityType={entityType}
                    onEntityTypeChange={(value) => {
                      setEntityType(value);
                      setPage(1);
                    }}
                    onReset={resetFilters}
                    onExport={exportPlatformLogs}
                    exporting={exporting}
                    exportBlockedReason={platformExportNote}
                    optionsError={optionsError}
                    onRetryOptions={loadFilterOptions}
                  />

                  <SectionCard variant="hero" accent="slate" title="Platform Events">
                    {error ? (
                      <ErrorState message={error} onRetry={loadLogs} title="Unable to load platform audit logs" />
                    ) : (
                    <>
                    <DataTable
                      columns={columns}
                      data={logs}
                      loading={loading}
                      sortKey="created_at"
                      sortDir={sortDir}
                      onSort={onSort}
                      onRowClick={(row) => setSelected(row)}
                      rowKey={(row) => row.id}
                      emptyTitle="No audit logs match these filters"
                      emptyMessage="Super Admin commercial and organization mutations appear here once they happen. Widen the date range or reset the filters to see older activity."
                      minWidth={720}
                    />

                    <div className="mt-4">
                      <Pagination page={page} totalPages={totalPages} onPageChange={setPage}>
                        {displayValue(total)} log(s)
                      </Pagination>
                    </div>
                    </>
                    )}
                  </SectionCard>
              </>
            </div>
          ) : (
            <div className="mt-4 space-y-4">
              <p className="text-xs text-slate-500">
                Subscription lifecycle mutations are recorded in the org-scoped billing audit trail (not the platform-plane
                table above) since they are tenant-facing billing events. This is a read-only, cross-organization view over
                the same records.
              </p>

              <>
                  <AuditFilterBar
                    idPrefix="sub-audit"
                    search={subSearch}
                    onSearchChange={(value) => {
                      setSubSearch(value);
                      setSubPage(1);
                    }}
                    searchPlaceholder="Organization name or code…"
                    organizationId={subOrganizationId}
                    onOrganizationChange={(value) => {
                      setSubOrganizationId(value);
                      setSubPage(1);
                    }}
                    orgOptions={orgOptions}
                    actorId={subActorId}
                    onActorChange={(value) => {
                      setSubActorId(value);
                      setSubPage(1);
                    }}
                    actorOptions={actorOptions}
                    dateFrom={subDateFrom}
                    dateTo={subDateTo}
                    onDateFromChange={(value) => {
                      setSubDateFrom(value);
                      setSubPage(1);
                    }}
                    onDateToChange={(value) => {
                      setSubDateTo(value);
                      setSubPage(1);
                    }}
                    onReset={resetSubFilters}
                    onExport={exportSubscriptionLogs}
                    exporting={exporting}
                    exportBlockedReason={subExportNote}
                    optionsError={optionsError}
                    onRetryOptions={loadFilterOptions}
                  />

                  <SectionCard variant="hero" accent="slate" title="Subscription Activity">
                    {subError ? (
                      <ErrorState
                        message={subError}
                        onRetry={loadSubscriptionLogs}
                        title="Unable to load subscription activity"
                      />
                    ) : (
                    <>
                    <DataTable
                      columns={subscriptionColumns}
                      data={subLogs}
                      loading={subLoading}
                      sortKey="created_at"
                      sortDir={subSortDir}
                      onSort={onSubSort}
                      onRowClick={(row) => setSubSelected(row)}
                      rowKey={(row) => row.id}
                      emptyTitle="No subscription activity matches these filters"
                      emptyMessage="Subscription creation and lifecycle transitions appear here once they happen. Widen the date range or reset the filters to see older activity."
                      minWidth={720}
                    />

                    <div className="mt-4">
                      <Pagination page={subPage} totalPages={subTotalPages} onPageChange={setSubPage}>
                        {displayValue(subTotal)} event(s)
                      </Pagination>
                    </div>
                    </>
                    )}
                  </SectionCard>
              </>
            </div>
          )}
        </>
      )}

      <Modal
        open={Boolean(selected)}
        onClose={() => setSelected(null)}
        title="Audit log detail"
        description={selected ? `${selected.entity_type || "Entity"}${selected.entity_id ? ` #${selected.entity_id}` : ""} — ${String(selected.action || "").replace(/_/g, " ")}` : ""}
        icon={ScrollText}
        size="lg"
        footer={
          <div className="flex justify-end">
            <Button variant="primary" onClick={() => setSelected(null)}>Close</Button>
          </div>
        }
      >
        {selected && (
          <div className="space-y-4">
            <DetailSummary>
              <span><span className="font-semibold text-slate-700">Action:</span> <AuditActionBadge value={selected.action} /></span>
              <span><span className="font-semibold text-slate-700">Entity:</span> {selected.entity_type}{selected.entity_id ? ` #${selected.entity_id}` : ""}</span>
              <span><span className="font-semibold text-slate-700">Organization:</span> {selected.organization_name || "Platform"}</span>
              <span><span className="font-semibold text-slate-700">Actor:</span> {selected.actor_label || selected.actor_email || "System"}{selected.actor_role ? ` (${selected.actor_role})` : ""}</span>
              <span><span className="font-semibold text-slate-700">Timestamp:</span> {formatDateTime(selected.created_at)}</span>
              {selected.correlation_id && <span><span className="font-semibold text-slate-700">Correlation ID:</span> {selected.correlation_id}</span>}
            </DetailSummary>
            <AuditEventDetails log={selected} resolveUser={resolveUser} />
            <AuditValueDiff oldValues={selected.old_values} newValues={selected.new_values} />
            <RawJsonDisclosure
              blocks={[
                { label: "old_values", value: selected.old_values },
                { label: "new_values", value: selected.new_values },
                { label: "metadata", value: selected.metadata },
              ]}
            />
          </div>
        )}
      </Modal>

      <Modal
        open={Boolean(subSelected)}
        onClose={() => setSubSelected(null)}
        title="Subscription activity detail"
        description={
          subSelected
            ? [subSelected.subscription_id ? `Subscription #${subSelected.subscription_id}` : null, subSelected.lifecycle_event]
                .filter(Boolean)
                .join(" — ")
            : ""
        }
        icon={Repeat}
        size="lg"
        footer={
          <div className="flex justify-end">
            <Button variant="primary" onClick={() => setSubSelected(null)}>Close</Button>
          </div>
        }
      >
        {subSelected && (
          <div className="space-y-4">
            <DetailSummary>
              <span><span className="font-semibold text-slate-700">Event:</span> <SubscriptionLifecycleBadge value={subSelected.lifecycle_event} /></span>
              <span><span className="font-semibold text-slate-700">Subscription:</span> {subSelected.subscription_id ? `#${subSelected.subscription_id}` : "—"}</span>
              <span><span className="font-semibold text-slate-700">Organization:</span> {subSelected.organization_name || "—"}{subSelected.organization_code ? ` (${subSelected.organization_code})` : ""}</span>
              <span><span className="font-semibold text-slate-700">Actor:</span> {subSelected.actor_label || subSelected.actor_email || "System"}</span>
              <span><span className="font-semibold text-slate-700">Timestamp:</span> {formatDateTime(subSelected.created_at)}</span>
            </DetailSummary>
            <AuditValueDiff oldValues={subSelected.old_values} newValues={subSelected.new_values} />
            <RawJsonDisclosure
              blocks={[
                { label: "old_values", value: subSelected.old_values },
                { label: "new_values", value: subSelected.new_values },
              ]}
            />
          </div>
        )}
      </Modal>
    </div>
  );
}
