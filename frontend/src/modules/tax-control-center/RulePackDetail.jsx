import { useCallback, useEffect, useId, useState } from "react";
import { Check, ChevronDown, Minus, X } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "../../components/billing-ui";
import { platformRolesOf } from "../../config/roles";
import { approveBlockedReason, canApproveTaxRegistry, canReadTaxRegistry, canWriteTaxRegistry } from "./access";
import { amendRulePack, getEvidenceBundle, rulePackAction, runRegression } from "./taxRegistryService";
import { getRulePackChecklist } from "./rulePackReviewService";
import {
  ActionBar, DECISION_REASON_MIN, DefinitionList, EvidenceExport, InlineError, MUTED, ReasonModal, STRONG, StepLine,
  TaxStatusBadge, ValidationList, VersionTimeline, errorNode, humanize, useApprovalVerdict, useStepUp,
} from "./shared";
import { RegressionPanel } from "./RegressionPanel";
import { CancelSchedule, PublishModal, ScheduleInfo } from "./ScheduleControls";
import { RollbackControls } from "./RollbackControls";
import { RetroPreviewPanel } from "./RetroScreens";
import { FixturesSection, REVIEWABLE, RulesSection, SignAllModal, pendingToSign, rejectBlockedReason, useRulePackReview } from "./RulePackReviewPanel";
import { MarketList, RequiredFacts, inForceText } from "./rulePackLabels";

/* One rule-pack version (28 Dec 2026, items 24 to 33): a progress line at the top, collapsible sections, and the actions
 * the signed-in role may take in a bar that stays at the bottom. Sources, code, checklist and fixtures all belong to this
 * version (the backend reads them from the version's own code); the backend also enforces every rule. */

const EDITABLE = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED"];
const OPEN = [...REVIEWABLE, "APPROVED"];

/* Phase 8 PR 1: the approved code hash against the code running now. A
 * mismatch on an ACTIVE pack means quotes for its markets are refused. */
function IntegrityBanner({ pack }) {
  if (!pack.integrity || pack.integrity === "MATCH" || pack.status !== "ACTIVE") return null;
  return (
    <div role="alert" className="rounded-xl border border-red-300 bg-red-50 p-3 text-sm text-red-900 dark:border-red-700 dark:bg-red-950 dark:text-red-100">
      <strong>Quotes for this pack's markets are refused (RULE_PACK_INTEGRITY_FAILED).</strong>{" "}
      {pack.integrity === "CODE_MISSING"
        ? "The approved version's code is not running."
        : "The running code differs from the approved code hash."}{" "}
      Roll back the deploy, or register, review and publish a new pack version.
    </div>
  );
}

export const shortHash = (h) => (h ? `${h.slice(0, 12)}…` : "none");

/* Item 23 (24 Dec 2026): which coded pack a registry version runs, and a newer coded version nobody registered yet.
 * Read-only: registering a draft stays an explicit click on "Register draft". */
export function RunsCode({ pack, compact = false }) {
  const runs = pack.runs;
  if (!runs) return null;
  return (
    <span className="text-xs">
      {runs.class_name
        ? <>Runs <span className="font-medium">{runs.class_name} v{runs.code_version}</span>{" "}
            <code className={MUTED} title={runs.running_code_hash || ""}>{shortHash(runs.running_code_hash)}</code></>
        : <span className="text-red-700 dark:text-red-300">Code v{runs.code_version} is not in the running code</span>}
      {!compact && <NewerCode pack={pack} />}
    </span>
  );
}

function NewerCode({ pack }) {
  const newer = pack.newer_code_versions || [];
  if (!newer.length) return null;
  const latest = newer[newer.length - 1];
  return (
    <span className="mt-1 block font-semibold text-amber-800 dark:text-amber-200" data-newer-code={latest}>
      Newer code available: v{latest} — register a draft{newer.length > 1 ? ` (also in code: v${newer.slice(0, -1).join(", v")})` : ""}
    </span>
  );
}

export function SourceDependencies({ deps }) {
  if (!deps?.length) return <p className={`text-sm ${MUTED}`}>No source dependencies declared.</p>;
  return (
    <ul className="space-y-1 text-sm">
      {deps.map((d) => (
        <li key={d.handoff_ref} className="flex flex-wrap items-center gap-2">
          <TaxStatusBadge status={d.approved ? "PASSED" : "FAILED"} />
          <span className={STRONG}><strong>{d.handoff_ref}</strong>{d.title ? ` ${d.title}` : ""}</span>
          {!d.approved && <span className={MUTED}>— {d.reason}</span>}
        </li>
      ))}
    </ul>
  );
}

function StartDateModal({ open, pack, onClose, onDone }) {
  const id = useId();
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => { if (open) { setValue(pack?.valid_from || ""); setError(null); } }, [open, pack]);
  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      onDone(await amendRulePack(pack.id, { valid_from: value || null }));
    } catch (err) {
      setError(err?.message || "Couldn't set the start date.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} title="Start date (tax dates)"
               submitLabel="Save"
               description="The local legal date from which this version decides tax. Leave it empty to replace the current version from the same start.">
      <Field label="In force from" htmlFor={`${id}-from`}>
        <input id={`${id}-from`} type="date" className={FORM_CONTROL_CLASS} value={value} onChange={(e) => setValue(e.target.value)} />
      </Field>
    </FormModal>
  );
}

function GoldenReportModal({ open, pack, onClose, onDone }) {
  const base = useId();
  const blank = { suite: "", commit: "", passed: "", failed: "0", ci_run_url: "", notes: "" };
  const [form, setForm] = useState(blank);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    if (open) { setError(null); setForm(pack?.golden_test_report ? { ...blank, ...pack.golden_test_report } : blank); }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, pack]);
  const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
  const submit = async () => {
    setBusy(true);
    setError(null);
    const report = { suite: form.suite, commit: form.commit, passed: Number(form.passed), failed: Number(form.failed),
                     ...(form.ci_run_url ? { ci_run_url: form.ci_run_url } : {}), ...(form.notes ? { notes: form.notes } : {}) };
    try {
      onDone(await amendRulePack(pack.id, { golden_test_report: report }));
    } catch (err) {
      setError(err?.message || "Couldn't attach the report.");
    } finally {
      setBusy(false);
    }
  };
  const field = (key, label, props = {}) => (
    <Field label={label} htmlFor={`${base}-${key}`} required={props.required}>
      <input id={`${base}-${key}`} className={FORM_CONTROL_CLASS} value={form[key]} onChange={set(key)} {...props} />
    </Field>
  );
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} title="Attach the golden-test report"
               submitLabel="Attach" description="From the CI run of the pack's golden tests on the release commit.">
      <FormGrid>
        {field("suite", "Suite", { required: true, maxLength: 255 })}
        {field("commit", "Commit", { required: true, minLength: 7, maxLength: 64 })}
        {field("passed", "Passed", { required: true, type: "number", min: 0 })}
        {field("failed", "Failed", { required: true, type: "number", min: 0 })}
      </FormGrid>
      {field("ci_run_url", "CI run URL", { type: "url" })}
      {field("notes", "Notes")}
    </FormModal>
  );
}


// ── progress ─────────────────────────────────────────────────────────────

export const STEPS = ["Register", "Attach golden report", "Start date (optional)", "Validate", "Run regression", "Submit",
                      "Sign fixtures", "Approve", "Publish"];
const REPORT = 1, START = 2, VALIDATE = 3, REGRESSION = 4, SUBMIT = 5, SIGN = 6, APPROVE = 7, PUBLISH = 8, DONE = 9;

/** The step a version is on. `live` is the checklist response (null while it loads). */
export function packStep(pack, live) {
  const s = pack.status;
  if (["ACTIVE", "SUPERSEDED", "ROLLED_BACK", "SCHEDULED"].includes(s)) return DONE;
  if (s === "APPROVED") return PUBLISH;
  if (s === "IN_APPROVAL") {
    if (live && !live.regression_current) return REGRESSION;
    return live && live.fixtures.signed < live.fixtures.total ? SIGN : APPROVE;
  }
  if (!pack.golden_test_report) return REPORT;
  if (s !== "VALIDATED") return VALIDATE;
  return live && !live.regression_current ? REGRESSION : SUBMIT;
}

/** Steps behind the current one that were passed over: never shown as done. */
export function skippedSteps(pack, live, step) {
  return [
    !pack.valid_from && step > START ? START : null,
    live && live.fixtures.signed < live.fixtures.total && step > SIGN ? SIGN : null,
  ].filter((i) => i !== null);
}

const REVIEWER = "A Tax Reviewer";
const OTHER_PUBLISHER = "A Tax Publisher who did not draft or submit it";
export function nextStep(pack, live, step) {
  if (pack.status === "REJECTED") return { what: "Nothing: this version was rejected." };
  if (step === DONE) return { what: pack.status === "SCHEDULED" ? "Nothing: it goes live at the scheduled time." : "Nothing: publishing is done." };
  const f = live?.fixtures;
  return {
    [REPORT]: { what: "Attach the golden-test report.", who: REVIEWER },
    [VALIDATE]: { what: `Validate it.${pack.valid_from ? "" : " Set a start date first if it must not apply from the beginning."}`, who: REVIEWER },
    [REGRESSION]: { what: "Run the regression.", who: REVIEWER },
    [SUBMIT]: { what: "Submit it for approval, with a reason.", who: REVIEWER },
    [SIGN]: { what: f?.rejected ? `${f.rejected} fixture(s) rejected, ${f.pending} pending: settle them before approving.` : `Sign the fixtures (${f?.pending} pending).`, who: OTHER_PUBLISHER },
    [APPROVE]: { what: "Approve or reject it, with a reason.", who: OTHER_PUBLISHER },
    [PUBLISH]: { what: "Publish it, with a reason.", who: OTHER_PUBLISHER },
  }[step];
}

// ── sections ─────────────────────────────────────────────────────────────

function Section({ title, summary, open, onToggle, children }) {
  const id = useId();
  return (
    <section className="rounded-xl border border-slate-200 dark:border-slate-700" aria-label={title}>
      <h3>
        <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={id}
          className="flex min-h-11 w-full items-center justify-between gap-3 rounded-xl px-3 py-2 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
          <span className="min-w-0">
            <span className={`text-sm font-bold ${STRONG}`}>{title}</span>
            {summary && <span className={`ml-2 text-xs ${MUTED}`}>{summary}</span>}
          </span>
          <ChevronDown size={16} aria-hidden="true" className={`shrink-0 text-slate-500 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>
      </h3>
      <div id={id} hidden={!open} className="space-y-4 px-3 pb-3">{children}</div>
    </section>
  );
}

const CHECK = {
  OK: { icon: Check, text: "Done", tone: "text-emerald-700 dark:text-emerald-300" },
  FAILED: { icon: X, text: "Not done", tone: "text-red-700 dark:text-red-300" },
  MANUAL: { icon: Minus, text: "Check by hand", tone: "text-slate-500 dark:text-slate-400" },
};
/** Items the checklist itself decides, and how many are done. */
export const checklistSummary = (items = []) => {
  const auto = items.filter((i) => i.state !== "MANUAL");
  return `${auto.filter((i) => i.state === "OK").length} of ${auto.length} done, ${items.length - auto.length} to check by hand`;
};

export function Checklist({ data }) {
  if (!data) return <p className={`text-sm ${MUTED}`}>Loading the checklist…</p>;
  return (
    <div>
      <p className={`mb-2 text-xs ${MUTED}`}>Written from what version {data.code_version} declares. ✓ and ✗ come from live data; — is for the tax lead to judge.</p>
      <ul className="space-y-1.5 text-sm" aria-label="Sign-off checklist">
        {data.items.map((i) => {
          const c = CHECK[i.state] || CHECK.MANUAL;
          return (
            <li key={i.key} className="flex items-start gap-2" data-check={i.state}>
              <c.icon size={16} aria-hidden="true" className={`mt-0.5 shrink-0 ${c.tone}`} />
              <span className={STRONG}><span className="sr-only">{c.text}: </span>{i.label}
                {i.detail && <span className={`block text-xs ${MUTED}`}>{i.detail}</span>}</span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}


export function PackDetail({ pack, user, onChanged }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [reasonFor, setReasonFor] = useState(null);
  const [reporting, setReporting] = useState(false);
  const [publishing, setPublishing] = useState(false);
  const [dating, setDating] = useState(false);
  const [signingAll, setSigningAll] = useState(false);
  const [open, setOpen] = useState({ overview: true, fixtures: true });
  const [live, setLive] = useState(null);
  const [liveError, setLiveError] = useState(null);
  const [regressionRuns, setRegressionRuns] = useState(0);
  const stepUp = useStepUp();
  const review = useRulePackReview(pack, user, stepUp);
  const fallback = approveBlockedReason(user, pack);
  const verdict = useApprovalVerdict("rule_pack", pack, fallback);
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const canApprove = canApproveTaxRegistry(platformRolesOf(user));
  const s = pack.status;
  const report = pack.golden_test_report;
  const editable = canWrite && EDITABLE.includes(s);
  const canRead = canReadTaxRegistry(platformRolesOf(user));

  const loadLive = useCallback(() => getRulePackChecklist(pack.id)
    .then((d) => { setLive(d); setLiveError(null); })
    .catch((err) => setLiveError(err?.message || "Couldn't load the checklist.")), [pack.id]);
  // Anything that changes the version, a signature or a regression run changes the checklist.
  useEffect(() => { if (canRead) loadLive(); }, [canRead, loadLive, pack, review.version, regressionRuns]);

  const act = async (key, fn) => {
    setBusy(key);
    setError(null);
    try {
      const result = await fn();
      if (result) onChanged(result);
    } catch (err) {
      setError(err?.message || "The action failed.");
    } finally {
      setBusy(null);
    }
  };
  const regression = async () => {
    setBusy("regression");
    setError(null);
    try { await runRegression("rule_pack", pack.id); setRegressionRuns((n) => n + 1); } catch (err) {
      setError(err?.message || "The regression failed.");
    } finally { setBusy(null); }
  };

  const step = packStep(pack, live);
  const next = nextStep(pack, live, step);
  const primary = (n) => (step === n ? "primary" : "secondary");
  const toggle = (k) => () => setOpen((o) => ({ ...o, [k]: !o[k] }));
  const section = (k) => ({ open: Boolean(open[k]), onToggle: toggle(k) });
  const pending = pendingToSign(review.data);
  const sources = pack.live_sources || pack.source_dependencies || [];
  const reportLabel = report ? "Replace golden-test report" : "Attach golden-test report";

  return (
    <>
      <InlineError message={error} />
      <IntegrityBanner pack={pack} />
      <div className="space-y-2" data-testid="pack-progress">
        {s !== "REJECTED" && <StepLine steps={STEPS} current={step} skipped={skippedSteps(pack, live, step)} label="Steps for this rule pack" />}
        {next && (
          <p className={`text-sm ${STRONG}`} data-testid="next-step">
            <span className="font-semibold">Next:</span> {next.what}{next.who ? ` ${next.who} can do this.` : ""}
          </p>
        )}
        <InlineError message={liveError} />
      </div>
      <ValidationList title="Validation errors" items={pack.validation_errors} />
      <ScheduleInfo version={pack} />
      <CancelSchedule version={pack} kind="rule_pack" user={user} stepUp={stepUp} onChanged={onChanged} />
      <RollbackControls kind="rule_pack" version={pack} user={user} stepUp={stepUp} onChanged={onChanged} />

      <div className="space-y-3">
        <Section title="Overview" summary={`${pack.code} v${pack.version}`} {...section("overview")}>
          <DefinitionList rows={[
            ["Pack", `${pack.code} v${pack.version}`], ["Status", <TaxStatusBadge key="s" status={s} />],
            ["Code hash (approved)", <code key="h" className="break-all" title={pack.code_hash || ""}>{pack.code_hash || "Not recorded"}</code>],
            ["Code hash (running)", <code key="r" className="break-all">{pack.running_code_hash || "Not running"}</code>],
            ["Integrity", pack.integrity ? <TaxStatusBadge key="i" status={`INTEGRITY_${pack.integrity}`} /> : null],
            ["Runs code", pack.runs ? <RunsCode key="rc" pack={pack} /> : null],
            ["Markets", <MarketList key="m" markets={pack.markets} />],
            ["In force for tax dates", inForceText(pack)],
            ["Rounding", `${humanize(pack.rounding_rule)} · ${humanize(pack.rounding_mode)}`],
            ["Required facts", <RequiredFacts key="f" facts={pack.required_facts} />],
            ["Notes", pack.notes],
          ]} />
          {editable && (
            <div className="flex flex-wrap gap-2">
              {step !== REPORT && <Button size="sm" onClick={() => setReporting(true)}>{reportLabel}</Button>}
              <Button size="sm" onClick={() => setDating(true)}>{pack.valid_from ? "Change start date" : "Set start date"}</Button>
            </div>
          )}
        </Section>

        <Section title="Sources" summary={sources.length ? `${sources.filter((d) => d.approved).length} of ${sources.length} passed` : "None declared"} {...section("sources")}>
          <p className={`text-xs ${MUTED}`}>What version {pack.runs?.code_version || pack.version} declares, checked now. All must pass before it can be submitted, approved or published.</p>
          <SourceDependencies deps={sources} />
        </Section>

        <Section title="Checklist" summary={live ? checklistSummary(live.items) : ""} {...section("checklist")}>
          <Checklist data={live} />
          <div>
            <h4 className={`mb-1 text-sm font-bold ${STRONG}`}>Golden-test report</h4>
            {report ? (
              <p className={`text-sm ${STRONG}`}>
                {report.suite} at {report.commit}: {report.passed} passed, {report.failed} failed
                {report.ci_run_url && <> · <a href={report.ci_run_url} target="_blank" rel="noreferrer" className="text-brand-700 underline dark:text-brand-300">CI run</a></>}
              </p>
            ) : <p className={`text-sm ${MUTED}`}>Not attached yet.</p>}
          </div>
          <RegressionPanel kind="rule_pack" id={pack.id} user={user} reloadKey={regressionRuns} hideRun />
        </Section>

        <Section title="Fixtures" summary={live ? `${live.fixtures.signed} signed, ${live.fixtures.rejected ? `${live.fixtures.rejected} rejected, ` : ""}${live.fixtures.pending} pending` : ""} {...section("fixtures")}>
          <FixturesSection pack={pack} user={user} review={review} />
        </Section>

        <Section title="Rules" summary={review.loaded ? `${review.data.rules.length} draft rules, ${review.data.comments.length} comment${review.data.comments.length === 1 ? "" : "s"}` : ""} {...section("rules")}>
          <RulesSection review={review} />
        </Section>

        <Section title="History" {...section("history")}><VersionTimeline version={pack} /></Section>

        <Section title="Evidence" summary="Export and printable summary" {...section("evidence")}>
          <EvidenceExport noun="rule pack" filename={`tax-evidence-rule_pack-${pack.id}`}
                          fetchBundle={(format) => getEvidenceBundle("rule_pack", pack.id, format)} />
        </Section>
        {OPEN.includes(s) && <RetroPreviewPanel kind="rule_pack" id={pack.id} user={user} />}
      </div>

      {OPEN.includes(s) && (
        <div role="region" aria-label="Actions" data-testid="pack-actions"
             // The negative offsets cover the dialog body's own padding, so nothing shows below the bar.
             className="sticky -bottom-4 z-10 -mx-4 -mb-4 border-t border-slate-200 bg-white px-4 pb-[calc(0.75rem+env(safe-area-inset-bottom))] pt-3 sm:-bottom-5 sm:-mx-6 sm:-mb-5 sm:px-6 dark:border-slate-700 dark:bg-slate-900">
          <ActionBar busyKey={busy || review.busy} actions={[
            { key: "report", label: reportLabel, variant: "primary", hidden: !editable || step !== REPORT, onClick: () => setReporting(true) },
            { key: "validate", label: "Validate", variant: primary(VALIDATE), hidden: !editable,
              onClick: () => act("validate", () => rulePackAction(pack.id, "validate")) },
            { key: "regression", label: live?.regression_current ? "Run regression again" : "Run regression", variant: primary(REGRESSION),
              hidden: !canWrite || !REVIEWABLE.includes(s), onClick: regression },
            { key: "submit", label: "Submit for approval", variant: primary(SUBMIT), hidden: !canWrite || s !== "VALIDATED",
              onClick: () => setReasonFor("submit") },
            { key: "sign-all", label: `Sign all pending (${pending.length})`, variant: primary(SIGN),
              hidden: !REVIEWABLE.includes(s) || Boolean(rejectBlockedReason(user, pack)) || !pending.length, onClick: () => setSigningAll(true) },
            { key: "approve", label: "Approve", variant: primary(APPROVE), hidden: !canApprove || s !== "IN_APPROVAL",
              reason: verdict.loading ? null : verdict.reason, disabled: verdict.loading,
              onClick: () => setReasonFor("approve") },
            { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL", onClick: () => setReasonFor("reject") },
            { key: "publish", label: "Publish", variant: primary(PUBLISH), hidden: !canApprove || s !== "APPROVED", reason: fallback,
              onClick: () => setPublishing(true) },
          ]} />
        </div>
      )}

      <SignAllModal open={signingAll} fixtures={pending} onCancel={() => setSigningAll(false)}
                    onSubmit={(reason, ids) => { setSigningAll(false); review.signAll(ids, reason); }} />
      <PublishModal open={publishing} version={pack} noun="rule pack" busy={false} error={null}
                    onCancel={() => setPublishing(false)}
                    onSubmit={(when) => { setPublishing(false);
                      act("publish", () => stepUp.run((body) => rulePackAction(pack.id, "publish", { ...when, ...body }))); }} />
      <StartDateModal open={dating} pack={pack} onClose={() => setDating(false)}
                      onDone={(updated) => { setDating(false); onChanged(updated); }} />
      <ReasonModal open={Boolean(reasonFor)} busy={false} error={null}
                   minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
                   title={{ reject: "Reject this rule pack", approve: "Approve this rule pack" }[reasonFor] || "Submit for approval"}
                   description={reasonFor === "approve" ? "Check the details, the regression run and the retroactive preview on this page first. Approving needs MFA." : undefined}
                   submitLabel={{ reject: "Reject", approve: "Approve" }[reasonFor] || "Submit"} onCancel={() => setReasonFor(null)}
                   onSubmit={(reason) => { const action = reasonFor; setReasonFor(null);
                     act(action, () => (action === "approve"
                       ? stepUp.run((body) => rulePackAction(pack.id, "approve", { reason, ...body }))
                       : rulePackAction(pack.id, action, { reason }))); }}>
        {reasonFor === "approve" && live && live.fixtures.signed < live.fixtures.total && (
          <p role="note" className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            {live.fixtures.signed} of {live.fixtures.total} fixtures are signed.
          </p>
        )}
      </ReasonModal>
      <GoldenReportModal open={reporting} pack={pack} onClose={() => setReporting(false)}
                         onDone={(updated) => { setReporting(false); onChanged(updated); }} />
      {stepUp.modal}
    </>
  );
}
