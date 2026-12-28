import DateInput from "../../components/DateInput";
import { useEffect, useState } from "react";
import { Download, Lock } from "lucide-react";

import { Button } from "../../components/billing-ui";
import { InlineError, MUTED, PANEL, STRONG, humanize, saveFile } from "../tax-control-center/shared";
import { SectionTitle } from "./common";
import { getFailedCalculationsReport, getLiabilityReport, getRuleHistoryReport } from "./governanceService";
import { formatMoney } from "./money";
import { canReadTaxReports } from "./ReportsScreen";

/* Task 13 (spec 04 s7.1, s8.1): tenant tax reporting. Liabilities by seller, authority, currency and period; the
 * rate versions actually applied; the failed-calculation queue. Every figure is the backend's: this screen adds,
 * rounds and converts nothing. Tax collected is shown as a LIABILITY, never as revenue. Org admins and finance
 * approvers only (the API refuses everyone else too). Read-only. */

const iso = (d) => d.toISOString().slice(0, 10);
const yearStart = () => iso(new Date(Date.UTC(new Date().getUTCFullYear(), 0, 1)));

function Locked({ id, title }) {
  return (
    <section className={PANEL} aria-labelledby={id}>
      <SectionTitle id={id} title={title} />
      <p className={`flex items-start gap-2 text-sm ${MUTED}`}>
        <Lock size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
        Tax reports are available to organization admins and finance approvers.
      </p>
    </section>
  );
}

function useReport(load, deps) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let alive = true;
    setState({ loading: true });
    load().then((data) => alive && setState({ data }))
      .catch((e) => alive && setState({ error: e?.status === 403 ? "Your role can't open this report." : (e?.message || "Couldn't load this report.") }));
    return () => { alive = false; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return state;
}

function Body({ state, children }) {
  if (state.loading) return <p className={`text-sm ${MUTED}`}>Loading…</p>;
  if (state.error) return <InlineError message={state.error} />;
  return children;
}

function Range({ from, to, setFrom, setTo }) {
  return (
    <div className="flex flex-wrap items-end gap-4">
      <label className={`text-sm ${STRONG}`}><span className="block">From</span>
        <DateInput compact className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
      <label className={`text-sm ${STRONG}`}><span className="block">To</span>
        <DateInput compact className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={to} onChange={(e) => setTo(e.target.value)} /></label>
    </div>
  );
}

export function LiabilityScreen({ user }) {
  if (!canReadTaxReports(user?.role)) return <Locked id="liab-title" title="Tax liabilities" />;
  return <LiabilityBody />;
}

function LiabilityBody() {
  const [from, setFrom] = useState(yearStart());
  const [to, setTo] = useState(iso(new Date()));
  const [busy, setBusy] = useState(false);
  const [exportError, setExportError] = useState(null);
  const state = useReport(() => getLiabilityReport(from, to), [from, to]);
  const exportCsv = async () => {
    setBusy(true); setExportError(null);
    try { saveFile(`tax-liabilities-${from}-${to}.csv`, String((await getLiabilityReport(from, to, "csv")) ?? ""), "text/csv"); }
    catch (e) { setExportError(e?.message || "The export failed."); }
    finally { setBusy(false); }
  };
  const d = state.data;
  return (
    <section className={`${PANEL} space-y-4`} aria-labelledby="liab-title">
      <SectionTitle id="liab-title" title="Tax liabilities">
        Tax collected, by seller, tax authority, currency and period. This is a liability owed to the authority, not revenue.
      </SectionTitle>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <Range from={from} to={to} setFrom={setFrom} setTo={setTo} />
        <span><Button size="sm" icon={Download} loading={busy} onClick={exportCsv}>Export CSV</Button><InlineError message={exportError} /></span>
      </div>
      <Body state={state}>
        {d && (
          <>
            <p className={`text-xs ${MUTED}`}>{d.basis} {d.note}</p>
            {d.rows.length === 0 ? <p className={`text-sm ${MUTED}`}>No issued documents with tax in this period.</p> : (
              <div className="overflow-x-auto">
                <table className="min-w-full text-left text-sm">
                  <caption className="sr-only">Tax liabilities by seller, authority, currency and period</caption>
                  <thead><tr className={`border-b border-slate-200 text-xs uppercase dark:border-slate-700 ${MUTED}`}>
                    {["Seller", "Authority", "Period", "Currency", "Documents", "Tax collected", "Credited", "Net liability"].map((h) => <th key={h} scope="col" className="px-2 py-2 font-semibold">{h}</th>)}
                  </tr></thead>
                  <tbody>
                    {d.rows.map((r) => (
                      <tr key={`${r.seller}-${r.authority}-${r.currency}-${r.period}`} className="border-b border-slate-100 dark:border-slate-800">
                        <td className={`px-2 py-2 ${STRONG}`}>{r.seller}</td><td className={`px-2 py-2 ${STRONG}`}>{r.authority}</td>
                        <td className={`px-2 py-2 ${STRONG}`}>{r.period}</td><td className={`px-2 py-2 ${STRONG}`}>{r.currency}</td>
                        <td className={`px-2 py-2 ${STRONG}`}>{r.documents}</td>
                        <td className={`px-2 py-2 ${STRONG}`}>{formatMoney(r.tax_collected, r.currency)}</td>
                        <td className={`px-2 py-2 ${STRONG}`}>{formatMoney(r.tax_credited, r.currency)}</td>
                        <td className={`px-2 py-2 font-semibold ${STRONG}`}>{formatMoney(r.net_liability, r.currency)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {Object.entries(d.by_currency || {}).map(([cur, t]) => (
              <p key={cur} className={`text-sm ${STRONG}`}>Total liability {cur}: {formatMoney(t.net_liability, cur)} (collected {formatMoney(t.tax_collected, cur)}, credited {formatMoney(t.tax_credited, cur)})</p>
            ))}
            <p className={`break-all text-xs ${MUTED}`}>Evidence seal (SHA-256): {d.evidence_sha256}</p>
          </>
        )}
      </Body>
    </section>
  );
}

export function RuleHistoryScreen({ user }) {
  if (!canReadTaxReports(user?.role)) return <Locked id="rh-title" title="Effective rule history" />;
  return <RuleHistoryBody />;
}

function RuleHistoryBody() {
  const [from, setFrom] = useState(yearStart());
  const [to, setTo] = useState(iso(new Date()));
  const state = useReport(() => getRuleHistoryReport(from, to), [from, to]);
  const items = state.data?.items || [];
  return (
    <section className={`${PANEL} space-y-4`} aria-labelledby="rh-title">
      <SectionTitle id="rh-title" title="Effective rule history">
        The rate versions your issued documents actually used in the period.
      </SectionTitle>
      <Range from={from} to={to} setFrom={setFrom} setTo={setTo} />
      <Body state={state}>
        {state.data && (items.length === 0 ? <p className={`text-sm ${MUTED}`}>No issued documents in this period.</p> : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <caption className="sr-only">Rate versions applied on issued documents</caption>
              <thead><tr className={`border-b border-slate-200 text-xs uppercase dark:border-slate-700 ${MUTED}`}>
                {["Component", "Jurisdiction", "Rate %", "Source", "Valid from", "Valid to", "Documents"].map((h) => <th key={h} scope="col" className="px-2 py-2 font-semibold">{h}</th>)}
              </tr></thead>
              <tbody>
                {items.map((i, n) => (
                  <tr key={`${i.component_code}-${i.rate_version_id}-${n}`} className="border-b border-slate-100 dark:border-slate-800">
                    <td className={`px-2 py-2 ${STRONG}`}>{i.component_code}</td><td className={`px-2 py-2 ${STRONG}`}>{i.jurisdiction ?? "—"}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{i.rate_percent}</td><td className={`px-2 py-2 ${STRONG}`}>{humanize(i.rate_source)}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{i.valid_from ?? "—"}</td><td className={`px-2 py-2 ${STRONG}`}>{i.valid_to ?? "—"}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{i.documents}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {state.data && <p className={`text-xs ${MUTED}`}>{state.data.note}</p>}
      </Body>
    </section>
  );
}

export function FailedCalculationsScreen({ user }) {
  if (!canReadTaxReports(user?.role)) return <Locked id="fc-title" title="Failed calculations" />;
  return <FailedBody />;
}

function FailedBody() {
  const state = useReport(() => getFailedCalculationsReport(), []);
  const d = state.data;
  return (
    <section className={`${PANEL} space-y-4`} aria-labelledby="fc-title">
      <SectionTitle id="fc-title" title="Failed calculations">
        Tax calculations that could not complete, grouped by reason, with who owns the fix.
      </SectionTitle>
      <Body state={state}>
        {d && (d.by_reason.length === 0 ? <p className={`text-sm ${MUTED}`}>No failed calculations.</p> : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <caption className="sr-only">Failed calculations by reason</caption>
              <thead><tr className={`border-b border-slate-200 text-xs uppercase dark:border-slate-700 ${MUTED}`}>
                {["Reason", "Count", "Owner", "Severity", "Next action"].map((h) => <th key={h} scope="col" className="px-2 py-2 font-semibold">{h}</th>)}
              </tr></thead>
              <tbody>
                {d.by_reason.map((r) => (
                  <tr key={r.code} className="border-b border-slate-100 dark:border-slate-800">
                    <td className={`px-2 py-2 ${STRONG}`}>{r.code}</td><td className={`px-2 py-2 ${STRONG}`}>{r.count}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{r.owner ?? "—"}</td><td className={`px-2 py-2 ${STRONG}`}>{r.severity ?? "—"}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{r.next_action ?? "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
        {d && <p className={`text-xs ${MUTED}`}>{d.note}</p>}
      </Body>
    </section>
  );
}
