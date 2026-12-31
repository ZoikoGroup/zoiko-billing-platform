import DateInput from "../../components/DateInput";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Check, CheckCircle2, ChevronDown, Copy, Minus, X } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, FormGrid, FormModal } from "../../components/billing-ui";
import { PackDuties } from "./separation";
import { platformRolesOf } from "../../config/roles";
import { approveBlockedReason, canApproveTaxRegistry, canReadTaxRegistry, canWriteTaxRegistry } from "./access";
import { amendRulePack, getEvidenceBundle, rulePackAction, runRegression } from "./taxRegistryService";
import { getRulePackChecklist } from "./rulePackReviewService";
import { packItem } from "./itemLabels";
import {
  CountryCell, countryName, CountryFlag, DECISION_REASON_MIN, DefinitionList, EvidenceExport, InlineError, MUTED, ReasonModal, ResultSummary,
  STRONG, TaxStatusBadge, ValidationList, VersionTimeline, errorNode, formatShortDateTime, humanize,
  WithdrawnNote, useApprovalVerdict, usePeopleNames, useStepUp, useSuccessToast, useWithdraw,
} from "./shared";
import {
  ACTION_HELP, BY, GuideBar, GuidedField, GuideLayout, REJECT_START, STEP_CARDS, inboxLink, plainError, useActions, withHelp,
} from "./guide";
import { readGoldenFile } from "./launchService";
import { goldenSummary, plainProblem, plainProblems } from "./plainText";
import { RegressionPanel } from "./RegressionPanel";
import { CancelSchedule, PublishModal, ScheduleInfo } from "./ScheduleControls";
import { RollbackControls } from "./RollbackControls";
import { RetroPreviewPanel } from "./RetroScreens";
import {
  FixturesSection, REVIEWABLE, RulesSection, SignAllModal, countsText, pendingToSign, rejectBlockedReason, reviewSummary, signoffReason,
  useRulePackReview,
} from "./RulePackReviewPanel";
import { MarketList, RequiredFacts, inForceText, packCountry } from "./rulePackLabels";

/* One rule-pack version (28 Dec 2026, items 24 to 33): a progress line at the top, collapsible sections, and the actions
 * the signed-in role may take in a bar that stays at the bottom. Sources, code, checklist and fixtures all belong to this
 * version (the backend reads them from the version's own code); the backend also enforces every rule. A published or closed
 * version is read-only: a banner says since when and by whom, and only the evidence export is left (item 45). */

const EDITABLE = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED"];
const OPEN = [...REVIEWABLE, "APPROVED"];
const CLOSED = ["ACTIVE", "SUPERSEDED", "ROLLED_BACK", "REJECTED", "WITHDRAWN"];

/** The status chip; a draft beside a published version reads "Draft · not in use", so nobody takes it for the one in force. */
export function PackStatus({ pack }) {
  const used = pack.versions_in_use || [];
  const idle = used.length > 0 && OPEN.includes(pack.status);
  return <TaxStatusBadge status={pack.status} note={idle ? "not in use" : null} title={idle ? `In use now: v${used.join(", v")}` : undefined} />;
}

/** [flag] GB-VAT-DOMESTIC-SERVICES v3 [Active] #2 */
export function PackTitle({ pack }) {
  const country = packCountry(pack.markets);
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {country && <CountryFlag code={country} />}
      <span>{pack.code} v{pack.version}</span>
      <PackStatus pack={pack} />
      <span className={`text-xs font-normal ${MUTED}`}>#{pack.id}</span>
    </span>
  );
}
export const packLabel = (pack) => `${pack.code} v${pack.version} (rule pack #${pack.id})`;

function ClosedBanner({ pack }) {
  if (pack.status === "WITHDRAWN") return <div data-testid="closed-banner"><WithdrawnNote version={pack} /></div>;
  const by = (id) => (id == null ? "the system" : pack.people?.[id] || "an unknown account");
  const published = pack.published_at ? `published by ${by(pack.publisher_user_id)}` : null;
  const text = {
    ACTIVE: `Active since ${formatShortDateTime(pack.published_at)} · ${published || "published"}`,
    SUPERSEDED: `Superseded${pack.superseded_at ? ` since ${formatShortDateTime(pack.superseded_at)}` : ""}${published ? ` · ${published} on ${formatShortDateTime(pack.published_at)}` : ""}`,
    ROLLED_BACK: `Rolled back${published ? ` · ${published} on ${formatShortDateTime(pack.published_at)}` : ""}`,
    REJECTED: `Rejected${pack.checker_user_id ? ` by ${by(pack.checker_user_id)}` : ""}`,
  }[pack.status];
  const active = pack.status === "ACTIVE";
  return (
    <div data-testid="closed-banner" className={`flex items-start gap-2 rounded-xl border p-3 text-sm ${active
      ? "border-emerald-200 bg-emerald-50 text-emerald-900 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-100"
      : "border-slate-200 bg-slate-50 text-slate-800 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"}`}>
      {active && <CheckCircle2 size={18} className="mt-0.5 shrink-0" aria-hidden="true" />}
      <p><strong className="font-semibold">{text}</strong><span className="block text-xs">This version is read-only.</span></p>
    </div>
  );
}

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

export const shortHash = (h) => (h ? `${h.slice(0, 8)}…` : "none");
const bothEnds = (h) => (h.length > 17 ? `${h.slice(0, 8)}…${h.slice(-8)}` : h);

/** The first 8 characters (the whole hash on hover) and a copy button; `full` shows it whole, on one line, from lg;
 *  `ends` shows the first and the last 8 (item 194). */
export function CodeHash({ hash, label = "code hash", empty = "Not recorded", full = false, ends = false }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const t = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(t);
  }, [copied]);
  if (!hash) return <span className={MUTED}>{empty}</span>;
  const copy = () => navigator.clipboard?.writeText(hash).then(() => setCopied(true), () => {});
  return (
    <span className="inline-flex items-center gap-0.5 whitespace-nowrap">
      {full && <code className="text-[11px] max-lg:hidden">{hash}</code>}
      <code title={hash} className={`text-xs ${full ? "lg:hidden" : ""}`}>{ends ? bothEnds(hash) : shortHash(hash)}</code>
      <button type="button" onClick={copy} aria-label={`Copy the ${label}`}
        className="inline-flex h-6 w-6 items-center justify-center rounded-md text-slate-500 hover:bg-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 dark:hover:bg-white/10">
        {copied ? <Check size={14} className="text-emerald-700" aria-hidden="true" /> : <Copy size={14} aria-hidden="true" />}
      </button>
      <span role="status" className="sr-only">{copied ? "Copied" : ""}</span>
    </span>
  );
}

/* Item 23 (24 Dec 2026): which coded pack a registry version runs, and a newer coded version nobody registered yet.
 * Read-only: registering a draft stays an explicit click on "Register draft". */
export function RunsCode({ pack, compact = false }) {
  const runs = pack.runs;
  if (!runs) return null;
  return (
    <span className="text-xs">
      {runs.class_name
        ? <><span className="font-medium">{runs.class_name} · v{runs.code_version}</span>
            {!compact && <>{" "}<code className={MUTED} title={runs.running_code_hash || ""}>{shortHash(runs.running_code_hash)}</code></>}</>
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
          {!d.approved && <span className={MUTED}>— {plainProblem(d.reason)}</span>}
          {d.fallback && <span data-testid="source-fallback" className="w-full rounded-lg bg-amber-50 px-2 py-1 text-xs font-medium text-amber-950 dark:bg-amber-950 dark:text-amber-100">{d.fallback}</span>}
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
      setError(plainError(err, "Couldn't set the start date."));
    } finally {
      setBusy(false);
    }
  };
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} title="Start date (tax dates)"
               submitLabel="Save"
               description="The local legal date from which this version decides tax. Leave it empty to replace the current version from the same start.">
      <GuidedField label="In force from" htmlFor={`${id}-from`} help="The first tax date this version decides, by the date in the country it covers.">
        <DateInput id={`${id}-from`} className={FORM_CONTROL_CLASS} value={value} onChange={(e) => setValue(e.target.value)} />
      </GuidedField>
    </FormModal>
  );
}

/** Text typed only to get past the form (item 163). */
const FILLER = /^(test(ing)?|tests?\s*\d*|abc\w{0,4}|asdf\w*|qwerty|x{3,}|to-?do|tbd|n\/?a|none|null|dummy|sample|example|placeholder|foo(bar)?|suite|commit|deadbeef|abc1234|1234567\d*|(.)\4{3,})$/i;
export const isPlaceholder = (text) => { const t = String(text || "").trim(); return FILLER.test(t) || /^https?:\/\/(www\.)?example\./i.test(t); };
const SHA_TEXT = /^[0-9a-f]{7,40}$/i;
const RUN_URL = /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/actions\/runs\/\d+/;
/** Warnings only: a report can be about an earlier commit on purpose. */
export function commitWarning(commit, running) {
  const c = String(commit || "").trim().toLowerCase();
  if (!c) return null;
  if (!SHA_TEXT.test(c)) return "This doesn't look like a commit: it is 7 to 40 characters, only 0-9 and a-f. Copy it from the CI run.";
  return running && !running.startsWith(c) && !c.startsWith(running) ? `The server runs another commit (${running.slice(0, 12)}). Use the CI run of the version that is running, or say why not in the notes.` : null;
}
export const runUrlWarning = (url) => (String(url || "").trim() && !RUN_URL.test(String(url).trim())
  ? "This isn't the address of a CI run. It looks like https://github.com/…/actions/runs/ and a number." : null);
const Hint = ({ children, testId }) => <p role="status" data-testid={testId} className="mt-1 text-xs font-medium text-amber-900 dark:text-amber-200">{children}</p>;

function GoldenReportModal({ open, pack, running, onClose, onDone }) {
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
  // Item 239: the JSON the golden tests write in CI fills the form; the person still reads it and presses Attach.
  const [file, setFile] = useState(null);                     // {name, warnings, on_main}
  useEffect(() => { if (open) setFile(null); }, [open]);
  const readFile = async (chosen) => {
    setBusy(true); setError(null); setFile(null);
    try {
      const r = await readGoldenFile(pack.id, chosen);
      setForm((f) => ({ ...f, suite: r.report.suite, commit: r.report.commit, passed: String(r.report.passed), failed: String(r.report.failed), ci_run_url: r.report.ci_run_url || "" }));
      setFile({ name: chosen.name, warnings: r.warnings || [], on_main: r.on_main });
    } catch (err) { setError(plainError(err, "The report could not be read.")); } finally { setBusy(false); }
  };
  const submit = async () => {
    const filler = [["Suite", form.suite], ["Commit", form.commit], ["CI run URL", form.ci_run_url]].find(([, v]) => isPlaceholder(v));
    if (filler) { setError(`${filler[0]} is only a placeholder ("${String(filler[1]).trim()}"). Copy the real value from the CI run.`); return; }
    setBusy(true);
    setError(null);
    const report = { suite: form.suite, commit: form.commit, passed: Number(form.passed), failed: Number(form.failed),
                     ...(form.ci_run_url ? { ci_run_url: form.ci_run_url } : {}), ...(form.notes ? { notes: form.notes } : {}) };
    try {
      onDone(await amendRulePack(pack.id, { golden_test_report: report }));
    } catch (err) {
      setError(plainError(err, "Couldn't attach the report."));
    } finally {
      setBusy(false);
    }
  };
  const HELP = { suite: "The name of the test run, for example the test file.", commit: "The code version the tests ran on, as shown in the CI run.",
                 passed: "How many worked examples gave the right tax.", failed: "How many gave a different tax. It must be 0 before the pack can be validated.",
                 ci_run_url: "The address of the test run, so the approver can open it." };
  const NOTE = { ci_run_url: "GitHub → Actions → the green 'CI — Test Gate' run for the merged pull request → copy the page address." };
  const warning = { commit: commitWarning(form.commit, running), ci_run_url: runUrlWarning(form.ci_run_url) };
  const field = (key, label, props = {}) => (
    <GuidedField label={label} htmlFor={`${base}-${key}`} required={props.required} help={HELP[key]} hint={NOTE[key]}>
      <input autoComplete="off" id={`${base}-${key}`} className={FORM_CONTROL_CLASS} value={form[key]} onChange={set(key)} {...props} />
      {key === "commit" && running && (
        <p className={`mt-1 flex flex-wrap items-center gap-x-2 text-xs ${MUTED}`} data-testid="running-commit">
          <span>The server runs <code title={running}>{running.slice(0, 12)}</code></span>
          <button type="button" className="min-h-6 font-semibold text-brand-700 underline underline-offset-2 max-sm:min-h-11 dark:text-brand-300"
                  onClick={() => setForm((f) => ({ ...f, commit: running }))}>Use this<span className="sr-only"> commit</span></button>
        </p>
      )}
      {warning[key] && <Hint testId={`${key}-warning`}>{warning[key]}</Hint>}
    </GuidedField>
  );
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} title="Attach the golden-test report"
               submitLabel="Attach" description="From the CI run of the pack's golden tests on the release commit.">
      <div>
        <label htmlFor={`${base}-file`} className={`mb-1 block text-sm font-semibold ${STRONG}`}>Report file from CI (JSON)</label>
        <input id={`${base}-file`} type="file" accept=".json,application/json" disabled={busy} className={FORM_CONTROL_CLASS}
               onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) readFile(f); }} />
        <p className={`mt-1 text-xs ${MUTED}`}>GitHub → Actions → the green run on main → Artifacts → golden reports. It fills in the fields below; check them, then attach.</p>
        {file && <p role="status" data-testid="golden-read" className="mt-1 text-xs font-medium text-emerald-900 dark:text-emerald-200">Read from {file.name}.{file.on_main ? " The commit is on main." : ""}</p>}
        {file?.warnings.map((w) => <Hint key={w} testId="golden-file-warning">{w}</Hint>)}
      </div>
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

const DONE_TEXT = {
  report: () => `Report attached. Next: Validate. ${BY.maker}`,
  start: () => `Start date saved. Next: Validate. ${BY.maker}`,
  validate: (p) => (p.status === "VALIDATED" ? `${p.code} v${p.version} validated. Next: Run regression. ${BY.maker}`
    : ["Checked. There are problems to fix: they are listed below.", { tone: "amber" }]),
  regression: () => "Regression finished. Its result is under Checklist, and the next step is at the bottom.",
  withdraw: (p) => `${p.code} v${p.version} withdrawn. The record is kept under Show withdrawn.`,
  approve: (p) => `${p.code} v${p.version} approved. Next: Publish. ${BY.checker}`,
  reject: (p) => `${p.code} v${p.version} rejected. The person who submitted it sees your reason.`,
  submit: (p) => [`${p.code} v${p.version} submitted. Next: Sign the fixtures, then approve. ${BY.checker}`, inboxLink("rule_pack", p.id)],
  publish: (p) => (p.status === "SCHEDULED" ? `${p.code} v${p.version} scheduled · goes live ${p.activate_at_local} (${p.activate_tz})`
    : `${p.code} v${p.version} published · now Active`),
};

const REVIEWER = "maker";
const OTHER_PUBLISHER = "checker";
/** Item 164: no single time zone means there is no one start date to set; null when a start date makes sense. */
export function noStartDate(pack) {
  if (pack.default_timezone !== null || pack.valid_from) return null;
  const country = packCountry(pack.markets);
  return `Start date: not needed. ${country ? `${countryName(country)} spans several time zones` : "This pack covers places in several time zones"}; each company's sale types set their own start date.`;
}

/** What to do now, and whose step it is ("maker" or "checker"; the step bar turns that into people). */
export function nextStep(pack, live, step) {
  if (step === DONE) return { what: "Nothing: it goes live at the scheduled time." };
  const f = live?.fixtures;
  return {
    [REPORT]: { what: "Attach the golden-test report.", role: REVIEWER },
    [VALIDATE]: { what: `Validate it.${pack.valid_from || noStartDate(pack) ? "" : " Set a start date first if it must not apply from the beginning."}`, role: REVIEWER },
    [REGRESSION]: { what: "Run the regression.", role: REVIEWER },
    [SUBMIT]: { what: "Submit it for approval, with a reason.", role: REVIEWER },
    [SIGN]: { what: f?.rejected ? `${f.rejected} fixture(s) rejected, ${f.pending} pending: settle them before approving.` : `Sign the fixtures (${f?.pending} pending), then approve.`, role: OTHER_PUBLISHER },
    [APPROVE]: { what: "Approve or reject it, with a reason.", role: OTHER_PUBLISHER },
    [PUBLISH]: { what: "Publish it, with a reason.", role: OTHER_PUBLISHER },
  }[step];
}

// ── sections ─────────────────────────────────────────────────────────────

function Section({ title, summary, open, onToggle, sectionRef, children }) {
  const id = useId();
  return (
    <section ref={sectionRef} className="rounded-xl border border-slate-200 dark:border-slate-700" aria-label={title}>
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


export function PackDetail({ pack, user, onChanged, startAt }) {
  const [reporting, setReporting] = useState(false);
  const [publishing, setPublishing] = useState(null);        // null, or what was typed before an error
  const [dating, setDating] = useState(false);
  const [signingAll, setSigningAll] = useState(false);
  const [open, setOpen] = useState({ overview: true, fixtures: true });
  const [live, setLive] = useState(null);
  const [liveError, setLiveError] = useState(null);
  const [regressionRuns, setRegressionRuns] = useState(0);
  const [regressionReport, setRegressionReport] = useState(null);
  const onRegression = useCallback((current, report) => setRegressionReport(current ? report : null), []);
  const stepUp = useStepUp();
  const toast = useSuccessToast();
  const actions = useActions({ toast, done: (key, r) => DONE_TEXT[key]?.(r),
    onDone: (r, key) => (key === "regression" ? setRegressionRuns((n) => n + 1) : onChanged(r)) });
  const { act, busy, asking: reasonFor } = actions;
  const nameOf = usePeopleNames(pack.people);
  const review = useRulePackReview(pack, user, stepUp, (n, key) => toast.show(key.startsWith("reject") ? "Fixture rejected. The pack can't be approved until it is settled."
    : `${n === 1 ? "Fixture" : `${n} fixtures`} signed. Next: Approve, once every fixture is signed. ${BY.checker}`));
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

  // Item 165: "Sign the N fixtures" in the inbox opens the panel at them, once they are on the page.
  const fixtures = useRef(null);
  useEffect(() => {
    if (startAt !== "fixtures" || !review.loaded) return;
    fixtures.current?.scrollIntoView?.({ block: "start" });
    fixtures.current?.querySelector("button")?.focus({ preventScroll: true });
  }, [startAt, review.loaded]);

  const regression = () => act("regression", async () => (await runRegression("rule_pack", pack.id)) || {});

  const withdraw = useWithdraw({ version: pack, kind: "rule_pack", item: packItem(pack), editable: EDITABLE, canWrite, user, noun: "rule pack version", actions,
    onWithdraw: (reason) => act("withdraw", () => rulePackAction(pack.id, "withdraw", { reason }), reason) });
  const closed = CLOSED.includes(s);
  // The decisions on screen count at once; the checklist's own counts arrive a moment later.
  const counts = review.loaded && review.data.fixtures.length ? reviewSummary(review.data.fixtures, review.data.decisions) : live?.fixtures;
  const now = live && counts ? { ...live, fixtures: { ...counts, total: counts.signed + counts.rejected + counts.pending } } : live;
  const unsigned = (action) => signoffReason(counts, action);
  // The inbox's answer about signatures may be older than the last click here: ours replaces it.
  const verdictReason = verdict.reason?.startsWith("Approve needs all fixtures") ? null : verdict.reason;
  const country = packCountry(pack.markets);
  const step = packStep(pack, now);
  const next = nextStep(pack, now, step);
  const primary = (n) => (step === n ? "primary" : "secondary");
  const toggle = (k) => () => setOpen((o) => ({ ...o, [k]: !o[k] }));
  const section = (k) => ({ open: Boolean(open[k]), onToggle: toggle(k) });
  const pending = pendingToSign(review.data);
  const sources = pack.live_sources || pack.source_dependencies || [];
  const by = (id) => (id == null ? "the system" : nameOf(id));
  const done = {
    0: { by: by(pack.created_by_user_id), at: pack.created_at }, [VALIDATE]: pack.validated_at && { at: pack.validated_at },
    [REGRESSION]: regressionReport && { at: regressionReport.generated_at },
    [SUBMIT]: pack.submitted_at && { by: by(pack.maker_user_id), at: pack.submitted_at },
    [APPROVE]: pack.approved_at && { by: by(pack.checker_user_id), at: pack.approved_at },
  };
  const tax = pack.markets?.[0]?.tax_type || "";
  const undated = noStartDate(pack);
  const reportLabel = report ? "Replace golden-test report" : "Attach golden-test report";

  return (
    <GuideLayout footerTestId="pack-actions">
      {closed ? <ClosedBanner pack={pack} /> : (
        <GuideBar cards={STEP_CARDS.pack} error={actions.error} testId="pack-progress" steps={STEPS} omit={undated ? [START] : undefined} current={step} skipped={skippedSteps(pack, now, step)} done={done} label="Steps for this rule pack"
          next={next} version={pack} user={user} busyKey={busy || review.busy} actions={!OPEN.includes(s) ? [] : withHelp("pack", [
            { key: "report", label: reportLabel, variant: "primary", hidden: !editable || step !== REPORT, onClick: () => setReporting(true) },
            { key: "validate", label: "Validate", variant: primary(VALIDATE), hidden: !editable,
              onClick: () => act("validate", () => rulePackAction(pack.id, "validate")) },
            { key: "regression", label: live?.regression_current ? "Run regression again" : "Run regression", variant: primary(REGRESSION),
              hidden: !canWrite || !REVIEWABLE.includes(s), onClick: regression },
            { key: "submit", label: "Submit for approval", variant: primary(SUBMIT), hidden: !canWrite || s !== "VALIDATED",
              onClick: () => actions.ask("submit") },
            { key: "sign-all", label: `Sign all pending (${pending.length})`, variant: primary(SIGN),
              hidden: !REVIEWABLE.includes(s) || Boolean(rejectBlockedReason(user, pack)) || !pending.length, onClick: () => setSigningAll(true) },
            { key: "approve", label: "Approve", variant: primary(APPROVE), hidden: !canApprove || s !== "IN_APPROVAL",
              reason: verdictReason || unsigned("Approve"), disabled: verdict.loading,
              onClick: () => actions.ask("approve") },
            { key: "reject", label: "Reject", hidden: !canApprove || s !== "IN_APPROVAL", onClick: () => actions.ask("reject", { text: REJECT_START, mustAdd: true }) },
            { key: "publish", label: "Publish", variant: primary(PUBLISH), hidden: !canApprove || s !== "APPROVED", reason: fallback || unsigned("Publish"),
              onClick: () => setPublishing({}) },
            withdraw.action,
          ])}>
          {undated && <p className={`text-sm ${MUTED}`} data-testid="no-start-date">{undated}</p>}
          {now?.fixtures.total > 0 && <p className={`text-sm ${MUTED}`} data-testid="fixture-counts">Fixtures: {countsText(now.fixtures)}</p>}
        </GuideBar>
      )}
      {closed && <InlineError message={actions.error} />}
      <InlineError message={liveError} />
      <IntegrityBanner pack={pack} />
      <ValidationList title="Validation errors" items={plainProblems(pack.validation_errors)} />
      <ScheduleInfo version={pack} />
      <CancelSchedule version={pack} kind="rule_pack" user={user} stepUp={stepUp} onChanged={onChanged} />
      <RollbackControls kind="rule_pack" version={pack} user={user} stepUp={stepUp} onChanged={onChanged} />

      <PackDuties pack={pack} user={user} />

      <div className="space-y-3">
        <Section title="Overview" summary={`${pack.code} v${pack.version}`} {...section("overview")}>
          <div className="grid gap-x-8 gap-y-2 lg:grid-cols-[auto_minmax(0,1fr)]">
            <DefinitionList columns={1} rows={[
              ["Pack", `${pack.code} v${pack.version}`],
              country && ["Country", <CountryCell key="c" code={country} />],
              ["Code hash (approved)", <CodeHash key="h" full hash={pack.code_hash} label="approved code hash" />],
              ["Code hash (running)", <CodeHash key="r" full hash={pack.running_code_hash} label="running code hash" empty="Not running" />],
              ["Integrity", pack.integrity ? <TaxStatusBadge key="i" status={`INTEGRITY_${pack.integrity}`} /> : null],
              ["Markets", <MarketList key="m" markets={pack.markets} />],
              ["In force for tax dates", inForceText(pack)],
            ]} />
            <DefinitionList columns={1} rows={[
              ["Status", <PackStatus key="s" pack={pack} />],
              ["Runs code", pack.runs ? <RunsCode key="rc" pack={pack} /> : null],
              ["Rounding", `${humanize(pack.rounding_rule)} · ${humanize(pack.rounding_mode)}`],
              ["Required facts", <RequiredFacts key="f" facts={pack.required_facts} />],
              ["Notes", pack.notes],
            ]} />
          </div>
          {editable && (
            <div className="flex flex-wrap gap-2">
              {step !== REPORT && <Button size="sm" onClick={() => setReporting(true)}>{reportLabel}</Button>}
              {!undated && <Button size="sm" onClick={() => setDating(true)}>{pack.valid_from ? "Change start date" : "Set start date"}</Button>}
            </div>
          )}
        </Section>

        <Section title="Sources" summary={sources.length ? `${sources.filter((d) => d.approved).length} of ${sources.length} passed` : "None declared"} {...section("sources")}>
          <p className={`text-xs ${MUTED}`}>What version {pack.runs?.code_version || pack.version} declares, checked now.{closed ? "" : " All must pass before it can be submitted, approved or published."}</p>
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
            {report && <div className="mt-2"><ResultSummary summary={goldenSummary(report)} testId="golden-summary" /></div>}
          </div>
          <RegressionPanel kind="rule_pack" id={pack.id} user={user} reloadKey={regressionRuns} hideRun closed={closed} tax={tax} onStatus={onRegression} />
        </Section>

        <Section sectionRef={fixtures} title="Fixtures" summary={counts ? countsText(counts) : ""} {...section("fixtures")}>
          <FixturesSection pack={pack} user={user} review={review} />
        </Section>

        <Section title="Rules" summary={review.loaded ? `${review.data.rules.length} draft rules, ${review.data.comments.length} comment${review.data.comments.length === 1 ? "" : "s"}` : ""} {...section("rules")}>
          <RulesSection pack={pack} review={review} />
        </Section>

        <Section title="History" {...section("history")}><VersionTimeline version={pack} /></Section>

        <Section title="Evidence" summary="Export and printable summary" {...section("evidence")}>
          <EvidenceExport noun="rule pack" filename={`tax-evidence-rule_pack-${pack.id}`}
                          fetchBundle={(format) => getEvidenceBundle("rule_pack", pack.id, format)} />
        </Section>
        {OPEN.includes(s) && <RetroPreviewPanel kind="rule_pack" id={pack.id} user={user} regression={regressionReport} />}
      </div>

      <SignAllModal packId={pack.id} item={packItem(pack)} open={signingAll} fixtures={pending} onCancel={() => setSigningAll(false)}
                    onSubmit={(reason, ids) => { setSigningAll(false); review.signAll(ids, reason); }} />
      <PublishModal kind="rule_pack" item={packItem(pack)} open={Boolean(publishing)} initial={publishing?.form} version={pack} noun="rule pack" busy={false} error={publishing?.error}
                    onCancel={() => setPublishing(null)}
                    onSubmit={(when, form) => { setPublishing(null);
                      act("publish", () => stepUp.run((body) => rulePackAction(pack.id, "publish", { ...when, ...body }))
                        .catch((err) => { setPublishing({ form, error: plainError(err) }); return null; })); }} />
      <StartDateModal open={dating} pack={pack} onClose={() => setDating(false)}
                      onDone={(updated) => { setDating(false); onChanged(updated); toast.show(DONE_TEXT.start()); }} />
      <ReasonModal {...actions.dialog} help={["submit", "approve", "publish"].includes(reasonFor) ? { staff: true, action: reasonFor, type: "rule_pack", ids: [pack.id] } : null} item={packItem(pack)} busy={false}
                   minLength={reasonFor === "submit" ? 3 : DECISION_REASON_MIN}
                   title={{ reject: "Reject this rule pack", approve: "Approve this rule pack" }[reasonFor] || "Submit for approval"}
                   description={reasonFor === "approve" ? `Check the details, the regression run and the retroactive preview on this page first. Approving needs MFA. ${ACTION_HELP.pack.approve}` : ACTION_HELP.pack[reasonFor]}
                   submitLabel={{ reject: "Reject", approve: "Approve" }[reasonFor] || "Submit"} onCancel={actions.stopAsking}
                   onSubmit={(reason) => { const action = reasonFor; actions.stopAsking();
                     act(action, () => (action === "approve"
                       ? stepUp.run((body) => rulePackAction(pack.id, "approve", { reason, ...body }))
                       : rulePackAction(pack.id, action, { reason })), reason); }} />
      <GoldenReportModal open={reporting} pack={pack} running={live?.running_commit} onClose={() => setReporting(false)}
                         onDone={(updated) => { setReporting(false); onChanged(updated); toast.show(DONE_TEXT.report()); }} />
      {withdraw.modal}
      {stepUp.modal}
      {toast.element}
    </GuideLayout>
  );
}
