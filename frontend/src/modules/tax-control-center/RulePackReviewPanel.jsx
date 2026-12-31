import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { Lock, MessageSquare } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { canApproveTaxRegistry, canReadTaxRegistry } from "./access";
import { decideFixture, getPackFixtures, getRuleComments, addRuleComment, signAllFixtures } from "./rulePackReviewService";
import { ActionBar, DECISION_REASON_MIN, InlineError, MUTED, ReasonModal, STRONG, TaxStatusBadge, formatShortDateTime } from "./shared";
import { plainError } from "./guide";

import { platformRolesOf } from "../../config/roles";
/* Review of a draft rule pack inside the app: comment threads per rule (tax_reviewer and tax_publisher), and per fixture the
 * expected and actual values with Sign / Reject (tax_publisher only, MFA). Two sections of the panel (RulePackDetail.jsx)
 * over one loader. Once the pack is decided both are read-only: what was signed and said stays visible, with nothing to
 * press. The backend enforces every rule here and a signature never publishes or activates a pack. */

export const REVIEWABLE = ["PENDING_REVIEW", "VALIDATION_FAILED", "VALIDATED", "IN_APPROVAL"];

export const NOT_PUBLISHER = "Only a tax publisher can sign or reject a fixture.";
export const IS_AUTHOR = "You drafted this pack; a different person must sign or reject its fixtures.";
export const MISMATCH = "The code result differs from the expected values, so this cannot be signed. Reject it with a reason.";

export function signBlockedReason(user, pack, fixture) {
  if (!canApproveTaxRegistry(platformRolesOf(user))) return NOT_PUBLISHER;
  if (isAuthor(user, pack)) return IS_AUTHOR;
  if (fixture && fixture.matches === false) return MISMATCH;
  return null;
}
export function rejectBlockedReason(user, pack) {
  if (!canApproveTaxRegistry(platformRolesOf(user))) return NOT_PUBLISHER;
  if (isAuthor(user, pack)) return IS_AUTHOR;
  return null;
}
const isAuthor = (user, pack) => user?.id != null && [pack?.maker_user_id, pack?.created_by_user_id].some((id) => id != null && id === user.id);

/** Latest decision per fixture. A stale one was made on another version's results, so it does not count. */
export function latestDecisions(decisions = []) {
  const map = {};
  decisions.filter((d) => !d.stale).forEach((d) => { map[d.fixture_id] = d; });
  return map;
}

export function reviewSummary(fixtures = [], decisions = []) {
  const latest = latestDecisions(decisions);
  let signed = 0; let rejected = 0; let pending = 0;
  fixtures.forEach((f) => {
    const d = latest[f.fixture_id];
    if (!d) pending += 1; else if (d.decision === "signed") signed += 1; else rejected += 1;
  });
  return { signed, rejected, pending };
}

/** "9 signed · 0 rejected · 2 pending" */
export const countsText = (c) => `${c.signed} signed · ${c.rejected} rejected · ${c.pending} pending`;

/** Why Approve or Publish must wait for signatures, in the backend's words (rule_pack_signoff.py); null when it need not. */
export function signoffReason(counts, action) {
  if (!counts || counts.rejected + counts.pending === 0) return null;
  return `${action} needs all fixtures signed · ${counts.signed} signed${counts.rejected ? ` · ${counts.rejected} rejected` : ""} · ${counts.pending} pending`;
}

/** India: which taxes make up the line, for example " (IN-CGST 90.00 + IN-UTGST 90.00)". Empty for one-tax countries. */
const split = (l) => (l.components?.length ? ` (${l.components.map((c) => `${c.code} ${c.tax}`).join(" + ")})` : "");
const lines = (v) => (v?.lines || []).map((l, i) => (l.tax == null ? `Line ${i + 1}: ${l.outcome}, no tax worked out` : `Line ${i + 1}: ${l.outcome}, rate ${l.rate}%, tax ${l.tax}${split(l)}`));

function ValueBox({ title, value, tone, note }) {
  return (
    <div className={`rounded-lg border p-2 text-xs ${tone}`}>
      <p className="font-semibold">{title}</p>
      {note}
      {value?.error ? <p>{value.error}</p> : (
        <>
          <p>Document tax {value?.tax ?? "—"}</p>
          <ul>{lines(value).map((l) => <li key={l}>{l}</li>)}</ul>
        </>
      )}
    </div>
  );
}

const RULE_TONE = {
  IMPLEMENTED: "border-emerald-200 bg-emerald-50 text-emerald-800",
  OTHER_VERSION: "border-amber-200 bg-amber-50 text-amber-900",
};
/** Whether THIS version implements the rule (item 31). */
function RuleState({ rule }) {
  if (!rule.implementation) return null;
  return (
    <span className={`rounded-full border px-2 py-0.5 text-xs font-semibold ${RULE_TONE[rule.implementation.state] || "border-slate-200 bg-slate-50 text-slate-700"}`}>
      {rule.implementation.label}
    </span>
  );
}

function CommentThread({ rule, comments, canComment, onAdd }) {
  const id = useId();
  const [text, setText] = useState("");
  const [replyTo, setReplyTo] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const mine = comments.filter((c) => c.rule_id === rule.id);
  const send = async (e) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      await onAdd({ rule_id: rule.id, text: text.trim(), parent_id: replyTo });
      setText(""); setReplyTo(null);
    } catch (err) {
      setError(err?.message || "The comment was not saved.");
    } finally { setBusy(false); }
  };
  return (
    <li className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className={`text-sm font-semibold ${STRONG}`}>{rule.id} · {rule.topic}</h4>
        <RuleState rule={rule} />
      </div>
      <p className={`text-xs ${MUTED}`}>{rule.statement}{rule.cited_value ? ` (source value: ${rule.cited_value})` : ""}</p>
      {rule.implemented_by && <p className={`text-xs ${MUTED}`}>In code: {rule.implemented_by}</p>}
      {mine.length ? (
        <ul className="mt-2 space-y-1" aria-label={`Comments on ${rule.id}`}>
          {mine.map((c) => (
            <li key={c.id} className={`text-sm ${STRONG} ${c.parent_id ? "ml-5 border-l-2 border-slate-200 pl-2 dark:border-slate-700" : ""}`}>
              <span className={`text-xs ${MUTED}`}>{c.actor_label || "An unknown account"} · {c.actor_role === "tax_publisher" ? "Tax publisher" : "Tax reviewer"} · {formatShortDateTime(c.at)}</span>
              <br />{c.text}
              {canComment && !c.parent_id && (
                <button type="button" className="ml-2 text-xs font-medium text-brand-700 underline dark:text-brand-300"
                        onClick={() => setReplyTo(c.id)} aria-label={`Reply to comment ${c.id} on ${rule.id}`}>Reply</button>
              )}
            </li>
          ))}
        </ul>
      ) : <p className={`mt-1 text-xs ${MUTED}`}>No comments on this rule yet.</p>}
      {canComment && (
        <form onSubmit={send} className="mt-2 space-y-2">
          <InlineError message={error} />
          <Field label={replyTo ? `Reply on ${rule.id}` : `Add a comment on ${rule.id}`} htmlFor={`${id}-t`}>
            <textarea autoComplete="off" id={`${id}-t`} className={FORM_CONTROL_CLASS} rows={2} value={text} maxLength={4000}
                      onChange={(e) => setText(e.target.value)} />
          </Field>
          <div className="flex gap-2">
            <Button size="sm" type="submit" icon={MessageSquare} loading={busy} disabled={!text.trim()}>{replyTo ? "Send reply" : "Add comment"}</Button>
            {replyTo && <Button size="sm" variant="secondary" type="button" onClick={() => setReplyTo(null)}>Cancel reply</Button>}
          </div>
        </form>
      )}
    </li>
  );
}

const FILTERS = [
  { key: "all", label: "All", test: () => true },
  { key: "pending", label: "Pending", test: (_f, d) => !d },
  { key: "signed", label: "Signed", test: (_f, d) => d?.decision === "signed" },
  { key: "rejected", label: "Rejected", test: (_f, d) => d?.decision === "rejected", optional: true },
  { key: "disagree", label: "Disagree", test: (f) => !f.matches },
];

/** Fixtures "Sign all pending" may sign: no decision yet, and the code agrees with the expected values. */
export function pendingToSign({ fixtures, decisions }) {
  const latest = latestDecisions(decisions);
  return fixtures.filter((f) => !latest[f.fixture_id] && f.matches);
}

const taxText = (v) => (v?.tax == null ? "no tax worked out" : `tax ${v.tax}`);

const EXPECTED_TITLE = { signed: "Expected (signed)", rejected: "Expected (rejected)" };

/** Who decided, and when, on one line (item 168): "Signed by Name (email) · 28 Dec 2026, 10:48", with the reason on request. */
function DecisionNote({ decision }) {
  const [shown, setShown] = useState(false);
  const signed = decision.decision === "signed";
  // Why a fixture was rejected is what the maker needs, so it is never folded.
  const open = shown || !signed;
  return (
    <div className="my-1" data-testid={`decision-${decision.fixture_id}`}>
      <p className={`text-xs ${MUTED}`}>
        <span className={`font-semibold ${signed ? "text-emerald-800 dark:text-emerald-200" : "text-red-800 dark:text-red-200"}`}>{signed ? "Signed" : "Rejected"}</span>
        {" "}by {decision.actor_label || "an unknown account"} · {formatShortDateTime(decision.at)}
        {signed && decision.reason && (
          <button type="button" onClick={() => setShown((v) => !v)} aria-expanded={shown} aria-label={`${shown ? "Hide" : "Show"} the reason for ${decision.fixture_id}`}
            className="ml-2 font-semibold text-brand-700 underline dark:text-brand-300">{shown ? "Hide reason" : "Show reason"}</button>
        )}
      </p>
      {open && decision.reason && <p className={`mt-0.5 break-words text-xs ${STRONG}`}>Reason: {decision.reason}</p>}
    </div>
  );
}

function FixtureRow({ fixture, decision, blocked, onDecide, busyKey }) {
  const [shown, setShown] = useState(!fixture.matches);
  const key = (a) => `${a}-${fixture.fixture_id}`;
  const signReason = fixture.matches === false ? MISMATCH : null;
  return (
    <li className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      {/* The result chip is always here, right of the title, on every fixture and every width (item 37). */}
      <div className="flex items-start justify-between gap-3">
        <h4 className={`min-w-0 text-sm font-semibold ${STRONG}`}>{fixture.fixture_id} · {fixture.title}</h4>
        <span className="shrink-0" data-testid={`result-${fixture.fixture_id}`}><TaxStatusBadge status={fixture.matches ? "PASSED" : "FAILED"} /></span>
      </div>
      <p className={`mt-1 text-xs ${MUTED}`}>
        {fixture.matches ? `Expected and actual agree: ${taxText(fixture.expected)}.` : "Expected and actual differ."}
        <button type="button" onClick={() => setShown((v) => !v)} aria-expanded={shown} aria-label={`${shown ? "Hide" : "Show"} values of ${fixture.fixture_id}`}
          className="ml-2 font-semibold text-brand-700 underline dark:text-brand-300">{shown ? "Hide values" : "Show values"}</button>
      </p>
      {shown && (
        <div className="mt-2 grid gap-2 sm:grid-cols-2">
          <ValueBox title={EXPECTED_TITLE[decision?.decision] || "Expected (pending signature)"} value={fixture.expected}
                    note={decision && <DecisionNote decision={decision} />} tone="border-slate-200 dark:border-slate-700" />
          <ValueBox title={fixture.code_version ? `Actual (version ${fixture.code_version} code today)` : "Actual (code today)"} value={fixture.actual}
                    tone={fixture.matches ? "border-emerald-300 dark:border-emerald-700" : "border-red-300 dark:border-red-700"} />
        </div>
      )}
      {decision && !shown && <DecisionNote decision={decision} />}
      {!blocked && (
        <div className="mt-2">
          <ActionBar busyKey={busyKey} actions={[
            { key: key("sign"), label: `Sign ${fixture.fixture_id}`, reason: signReason, hidden: decision?.decision === "signed", onClick: () => onDecide(fixture, "sign") },
            { key: key("reject"), label: `Reject ${fixture.fixture_id}`, onClick: () => onDecide(fixture, "reject") },
          ]} />
        </div>
      )}
    </li>
  );
}

const EMPTY = { comments: [], rules: [], commentable: false, fixtures: [], decisions: [] };

/** The review of one version: its data, and the calls that change it. `version` goes up after each change. */
export function useRulePackReview(pack, user, stepUp, onDecided) {
  const [data, setData] = useState(EMPTY);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [version, setVersion] = useState(0);
  const available = canReadTaxRegistry(platformRolesOf(user));
  const latestLoad = useRef(0);

  const load = useCallback(async () => {
    const mine = ++latestLoad.current;
    try {
      const [c, f] = await Promise.all([getRuleComments(pack.id), getPackFixtures(pack.id)]);
      if (mine !== latestLoad.current) return;          // a newer load, or a decision made since, wins
      setData({ comments: c.items || [], rules: c.rules || [], commentable: Boolean(c.commentable),
                fixtures: f.fixtures || [], decisions: f.decisions || [] });
      setError(null);
    } catch (err) {
      setError(plainError(err, "Couldn't load the review."));
    } finally { setLoaded(true); }
  }, [pack.id]);
  // The status too: once the version is decided the server closes the comments.
  useEffect(() => { if (available) load(); else setData(EMPTY); }, [available, load, pack.status]);

  const record = async (key, fn) => {
    setBusy(key); setError(null);
    try {
      const done = await stepUp.run(fn);
      if (done) {
        // The card changes with the server's answer; the reload (which runs every case again) follows behind it.
        const made = (done.items || [done]).filter((d) => d?.fixture_id);
        setData((d) => ({ ...d, decisions: [...d.decisions, ...made] }));
        setVersion((n) => n + 1);
        onDecided?.(made.length, key);
        load();
      }
    } catch (err) {
      setError(plainError(err, "The decision was not recorded."));
    } finally { setBusy(null); }
  };
  return {
    data, loaded, error, busy, version, available,
    addComment: async (body) => { await addRuleComment(pack.id, body); await load(); },
    decide: (fixture, decision, reason) => record(`${decision}-${fixture.fixture_id}`,
      (body) => decideFixture(pack.id, fixture.fixture_id, { decision, ...(reason ? { reason } : {}), ...body })),
    signAll: (ids, reason) => record("sign-all", (body) => signAllFixtures(pack.id, { fixture_ids: ids, reason, ...body })),
  };
}

const NO_ACCESS = "Only tax staff can see the review of a rule pack.";

export function RulesSection({ pack, review }) {
  const [showEmpty, setShowEmpty] = useState(false);
  const { data, loaded, available } = review;
  const canComment = data.commentable && REVIEWABLE.includes(pack.status);
  if (!available) return <p className={`text-sm ${MUTED}`}>{NO_ACCESS}</p>;
  if (!loaded) return <p className={`text-sm ${MUTED}`}>Loading the review…</p>;
  if (!data.rules.length) return <p className={`text-sm ${MUTED}`}>No draft rules are recorded for this pack&apos;s market.</p>;
  const stated = data.rules.filter((r) => r.cited_value);
  const empty = data.rules.filter((r) => !r.cited_value);
  const threads = (rules) => (
    <ul className="space-y-2">
      {rules.map((r) => <CommentThread key={r.id} rule={r} comments={data.comments} canComment={canComment} onAdd={review.addComment} />)}
    </ul>
  );
  const notes = empty.filter((r) => data.comments.some((c) => c.rule_id === r.id)).length;
  return (
    <div className="space-y-3">
      {threads(stated)}
      {empty.length > 0 && (
        <div>
          <button type="button" onClick={() => setShowEmpty((v) => !v)} aria-expanded={showEmpty}
            className="min-h-11 text-sm font-semibold text-brand-700 underline dark:text-brand-300">
            {showEmpty ? "Hide" : "Show"} {empty.length} EMPTY rules (no value read from a source yet{notes ? `; ${notes} with comments` : ""})
          </button>
          {showEmpty && threads(empty)}
        </div>
      )}
    </div>
  );
}

export function FixturesSection({ pack, user, review }) {
  const [filter, setFilter] = useState("all");
  const [rejecting, setRejecting] = useState(null);
  const { data, loaded, error, busy, available } = review;
  const latest = useMemo(() => latestDecisions(data.decisions), [data.decisions]);
  const summary = useMemo(() => reviewSummary(data.fixtures, data.decisions), [data]);
  if (!available) return <p className={`text-sm ${MUTED}`}>{NO_ACCESS}</p>;
  const open = REVIEWABLE.includes(pack.status);
  const blocked = open ? rejectBlockedReason(user, pack) : "Decided";
  const count = (f) => data.fixtures.filter((x) => f.test(x, latest[x.fixture_id])).length;
  const current = FILTERS.find((f) => f.key === filter);
  const rows = data.fixtures.filter((x) => current.test(x, latest[x.fixture_id]));
  return (
    <div className="space-y-3">
      <p className={`text-xs ${MUTED}`}>Signatures are recorded in the audit log as gate-04 evidence. A signature never approves or publishes the pack.</p>
      <InlineError message={error} />
      {!loaded ? <p className={`text-sm ${MUTED}`}>Loading the review…</p> : (
        <>
          {/* The section title shows the counts; this says them again only to screen readers, when they change. */}
          <p role="status" className="sr-only">
            {countsText(summary)}
          </p>
          {open && blocked && data.fixtures.length > 0 && (
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" disabled aria-describedby={`sign-blocked-${pack.id}`}>Sign or reject fixtures</Button>
              <p id={`sign-blocked-${pack.id}`} className={`flex items-center gap-1.5 text-xs ${MUTED}`}><Lock size={13} aria-hidden="true" />{blocked}</p>
            </div>
          )}
          {data.decisions.some((d) => d.stale) && (
            <p className={`text-xs ${MUTED}`}>Earlier decisions made on another version&apos;s results are kept in the audit log and do not count here. Decide those fixtures again.</p>
          )}
          {data.fixtures.length === 0 ? <p className={`text-sm ${MUTED}`}>No signable fixture exists for this pack.</p> : (
            <>
              <div role="group" aria-label="Filter fixtures" className="flex flex-wrap gap-1.5">
                {FILTERS.filter((f) => !f.optional || count(f) || filter === f.key).map((f) => (
                  <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => setFilter(f.key)}
                    className={`rounded-full border px-3 py-1 text-xs font-semibold max-sm:min-h-11 ${filter === f.key ? "border-brand-600 bg-brand-600 text-white" : `border-slate-200 dark:border-slate-700 ${STRONG}`}`}>
                    {f.label} ({count(f)})
                  </button>
                ))}
              </div>
              {rows.length === 0 ? <p className={`text-sm ${MUTED}`}>No fixture matches this filter.</p> : (
                <ul className="space-y-2" aria-label="Fixtures">
                  {rows.map((f) => (
                    <FixtureRow key={f.fixture_id} fixture={f} decision={latest[f.fixture_id]} blocked={blocked} busyKey={busy}
                                onDecide={(fx, d) => (d === "reject" ? setRejecting(fx) : review.decide(fx, "sign"))} />
                  ))}
                </ul>
              )}
            </>
          )}
        </>
      )}
      <ReasonModal open={Boolean(rejecting)} busy={false} error={null} title={rejecting ? `Reject ${rejecting.fixture_id}` : ""}
                   submitLabel="Reject fixture" onCancel={() => setRejecting(null)}
                   onSubmit={(reason) => { const f = rejecting; setRejecting(null); review.decide(f, "reject", reason); }} />
    </div>
  );
}

/** One confirmation that lists every fixture, one reason, one audit entry each (item 33). */
export function SignAllModal({ packId, item, open, fixtures, onCancel, onSubmit }) {
  return (
    <ReasonModal item={item} open={open} help={{ staff: true, action: "request", type: "fixture_signing", ids: [packId] }} busy={false} error={null} minLength={DECISION_REASON_MIN}
                 title={`Sign ${fixtures.length} pending fixture${fixtures.length === 1 ? "" : "s"}`} submitLabel="Sign all listed"
                 description="You sign every fixture listed here. Each gets its own audit entry with this reason. Signing needs MFA."
                 onCancel={onCancel} onSubmit={(reason) => onSubmit(reason, fixtures.map((f) => f.fixture_id))}>
      <ul className={`max-h-64 space-y-1 overflow-y-auto text-sm ${STRONG}`} aria-label="Fixtures to sign" tabIndex={0}>
        {fixtures.map((f) => (
          <li key={f.fixture_id}><strong>{f.fixture_id}</strong> · {f.title} <span className={`text-xs ${MUTED}`}>({taxText(f.expected)})</span></li>
        ))}
      </ul>
    </ReasonModal>
  );
}
