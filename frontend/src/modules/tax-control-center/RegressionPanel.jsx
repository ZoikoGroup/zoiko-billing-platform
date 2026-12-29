import { useCallback, useEffect, useState } from "react";

import { Button } from "../../components/billing-ui";
import { canWriteTaxRegistry } from "./access";
import { ACTION_HELP, plainError } from "./guide";
import { regressionSummary } from "./plainText";
import { InlineError, MUTED, ResultSummary, STRONG, TaxStatusBadge, formatRate, formatShortDateTime } from "./shared";
import { getRegression, runRegression } from "./taxRegistryService";

import { platformRolesOf } from "../../config/roles";
/* Historical regression (Phase 7 PR 2): replays anonymised invoice fixtures
 * through the engine before and after this version and lists every change.
 * Approval is refused without a current report; the backend decides. */

const cases = (n) => `${n} case${n === 1 ? "" : "s"}`;
/** Why cases count as "new", in plain words (28 Dec 2026, item 38). */
export function newCasesText(report, kind) {
  const n = report.new_cases.length;
  if (!n) return null;
  if (n < report.cases) return `${cases(n)} had no earlier result to compare with, so ${n === 1 ? "it is" : "they are"} new.`;
  return `No earlier published ${kind === "rule_pack" ? "pack for this country" : "rate"} to compare with, so ${
    n === 1 ? "the 1 case is" : `all ${n} cases are`} new.`;
}

const taxText = (v) => v ?? "no tax worked out";
const rateText = (side) => (side.lines?.[0]?.rate == null ? "no rate" : formatRate(side.lines[0].rate));

/** `closed`: the version is already decided, so nothing asks for a new run. `rate` and `tax` ("GST") are what is proposed,
 *  for the summary in words. `onStatus(current, report)` tells the parent. */
export function RegressionPanel({ kind, id, user, onStatus, reloadKey = 0, onRan, hideRun = false, closed = false, rate = null, tax = "" }) {
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const load = useCallback(() => {
    getRegression(kind, id).then(setData).catch((err) => setError(plainError(err, "Couldn't load the regression report.")));
  }, [kind, id]);
  useEffect(() => { load(); }, [load, reloadKey]);
  const run = async () => {
    setBusy(true);
    setError(null);
    try { await runRegression(kind, id); load(); onRan?.(); } catch (err) { setError(plainError(err, "The regression failed.")); }
    finally { setBusy(false); }
  };
  const report = data?.report;
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const current = data && !data.current_problem;
  // Tells the parent (the Rates progress line) whether the regression is current.
  useEffect(() => { if (data && onStatus) onStatus(Boolean(current), data.report); }, [data, current, onStatus]);
  return (
    <div className="space-y-2" aria-label="Regression report" role="group">
      <h3 className={`text-sm font-bold ${STRONG}`}>Historical regression</h3>
      {/* On its own line: beside the text it covered the end of it on narrow panels. */}
      {data && (current || !closed) && <p><TaxStatusBadge status={current ? "REGRESSION_CURRENT" : "REGRESSION_MISSING"} /></p>}
      <InlineError message={error} />
      {data?.current_problem && !closed && <p className="text-xs text-amber-900 dark:text-amber-200">Approval is refused until it is current: {data.current_problem}. {canWrite ? "Press Run regression." : "A Tax Reviewer runs it."}</p>}
      {report && (
        <div className={`space-y-2 text-sm ${STRONG}`}>
          <ResultSummary summary={regressionSummary(report, { rate, tax })} testId="regression-summary" />
          <p className="break-words">
            {cases(report.cases)} from {(report.fixture_sets || []).join(", ")} · {report.changed.length} changed ·
            {" "}{report.unchanged} unchanged · {report.new_cases.length} new · run {formatShortDateTime(report.generated_at)}
          </p>
          {newCasesText(report, kind) && <p className={`mt-1 text-xs ${MUTED}`}>{newCasesText(report, kind)}</p>}
          {report.changed.length > 0 && (
            <ul className={`mt-1 text-xs ${MUTED}`} aria-label="Changed cases">
              {report.changed.map((c) => (
                <li key={c.case}>
                  <strong>{c.case}</strong>: tax {taxText(c.before.tax)} → {taxText(c.after.tax)}
                  {c.before.lines?.[0]?.rate !== c.after.lines?.[0]?.rate ? ` (${rateText(c.before)} → ${rateText(c.after)})` : ""}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {!hideRun && canWrite && (
        <Button size="sm" loading={busy} title={ACTION_HELP.rate.regression} onClick={run}>{report ? "Run regression again" : "Run regression"}</Button>
      )}
    </div>
  );
}
