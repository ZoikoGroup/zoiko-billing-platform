import { useCallback, useEffect, useId, useMemo, useState } from "react";
import { MessageSquare, PenLine } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { canApproveTaxRegistry, canReadTaxRegistry } from "./access";
import { decideFixture, getPackFixtures, getRuleComments, addRuleComment } from "./rulePackReviewService";
import { ActionBar, InlineError, MUTED, ReasonModal, STRONG, TaxStatusBadge, formatDateTime, useStepUp } from "./shared";

import { platformRolesOf } from "../../config/roles";
/* Part 1b: review of a draft rule pack inside the app. Comment threads per rule (tax_reviewer and tax_publisher),
 * and per fixture the expected and actual values side by side with Sign / Reject (tax_publisher only, MFA).
 * Shown only while the pack is not yet decided; the backend enforces every rule here and a signature never
 * publishes or activates a pack. */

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

const lines = (v) => (v?.lines || []).map((l, i) => (l.tax == null ? `Line ${i + 1}: ${l.outcome}, no tax worked out` : `Line ${i + 1}: ${l.outcome}, rate ${l.rate}%, tax ${l.tax}`));

function ValueBox({ title, value, tone }) {
  return (
    <div className={`rounded-lg border p-2 text-xs ${tone}`}>
      <p className="font-semibold">{title}</p>
      {value?.error ? <p>{value.error}</p> : (
        <>
          <p>Document tax {value?.tax ?? "—"}</p>
          <ul>{lines(value).map((l) => <li key={l}>{l}</li>)}</ul>
        </>
      )}
    </div>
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
      <h4 className={`text-sm font-semibold ${STRONG}`}>{rule.id} · {rule.topic}</h4>
      <p className={`text-xs ${MUTED}`}>{rule.statement}{rule.cited_value ? ` (source value: ${rule.cited_value})` : ""}</p>
      {mine.length ? (
        <ul className="mt-2 space-y-1" aria-label={`Comments on ${rule.id}`}>
          {mine.map((c) => (
            <li key={c.id} className={`text-sm ${STRONG} ${c.parent_id ? "ml-5 border-l-2 border-slate-200 pl-2 dark:border-slate-700" : ""}`}>
              <span className={`text-xs ${MUTED}`}>{c.actor_role === "tax_publisher" ? "Tax publisher" : "Tax reviewer"} #{c.actor_id}, {formatDateTime(c.at)}</span>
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
            <textarea id={`${id}-t`} className={FORM_CONTROL_CLASS} rows={2} value={text} maxLength={4000}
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

function FixtureRow({ fixture, decision, user, pack, onDecide, busyKey }) {
  const signReason = signBlockedReason(user, pack, fixture);
  const rejectReason = rejectBlockedReason(user, pack);
  const key = (a) => `${a}-${fixture.fixture_id}`;
  return (
    <li className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className={`text-sm font-semibold ${STRONG}`}>{fixture.fixture_id} · {fixture.title}</h4>
        {decision && <TaxStatusBadge status={decision.decision === "signed" ? "PASSED" : "FAILED"} />}
      </div>
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <ValueBox title="Expected (pending signature)" value={fixture.expected} tone="border-slate-200 dark:border-slate-700" />
        <ValueBox title={fixture.code_version ? `Actual (version ${fixture.code_version} code today)` : "Actual (code today)"} value={fixture.actual}
                  tone={fixture.matches ? "border-emerald-300 dark:border-emerald-700" : "border-red-300 dark:border-red-700"} />
      </div>
      <p className={`mt-1 text-xs ${MUTED}`}>
        {fixture.matches ? "Expected and actual agree." : "Expected and actual differ."}
        {decision && ` Last decision: ${decision.decision} by #${decision.actor_id}, ${formatDateTime(decision.at)}${decision.reason ? ` (${decision.reason})` : ""}.`}
      </p>
      <div className="mt-2">
        <ActionBar busyKey={busyKey} actions={[
          { key: key("sign"), label: `Sign ${fixture.fixture_id}`, variant: "primary", reason: signReason,
            onClick: () => onDecide(fixture, "sign") },
          { key: key("reject"), label: `Reject ${fixture.fixture_id}`, reason: rejectReason,
            onClick: () => onDecide(fixture, "reject") },
        ]} />
      </div>
    </li>
  );
}

export function RulePackReviewPanel({ pack, user }) {
  const [data, setData] = useState({ comments: [], rules: [], commentable: false, fixtures: [], decisions: [] });
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  const [rejecting, setRejecting] = useState(null);
  const stepUp = useStepUp();
  const reviewable = REVIEWABLE.includes(pack.status);
  const canRead = canReadTaxRegistry(platformRolesOf(user));

  const load = useCallback(async () => {
    try {
      const [c, f] = await Promise.all([getRuleComments(pack.id), getPackFixtures(pack.id)]);
      setData({ comments: c.items || [], rules: c.rules || [], commentable: Boolean(c.commentable),
                fixtures: f.fixtures || [], decisions: f.decisions || [] });
      setError(null);
    } catch (err) {
      setError(err?.message || "Couldn't load the review.");
    } finally { setLoaded(true); }
  }, [pack.id]);
  useEffect(() => { if (reviewable && canRead) load(); }, [reviewable, canRead, load]);

  const summary = useMemo(() => reviewSummary(data.fixtures, data.decisions), [data]);
  if (!reviewable || !canRead) return null;

  const add = async (body) => { await addRuleComment(pack.id, body); await load(); };
  const decide = async (fixture, decision, reason) => {
    setBusy(`${decision}-${fixture.fixture_id}`); setError(null);
    try {
      const done = await stepUp.run((body) => decideFixture(pack.id, fixture.fixture_id, { decision, ...(reason ? { reason } : {}), ...body }));
      if (done) await load();
    } catch (err) {
      setError(err?.message || "The decision was not recorded.");
    } finally { setBusy(null); }
  };

  return (
    <section aria-labelledby={`review-${pack.id}`} className="space-y-3">
      <h3 id={`review-${pack.id}`} className={`flex items-center gap-1.5 text-sm font-bold ${STRONG}`}>
        <PenLine size={15} aria-hidden="true" /> Review in the app
      </h3>
      <p className={`text-xs ${MUTED}`}>Comments and fixture signatures are recorded in the audit log as gate-04 evidence. A signature never approves or publishes the pack.</p>
      <InlineError message={error} />
      <p role="status" className={`text-sm font-medium ${STRONG}`}>
        Review status: {summary.signed} signed, {summary.rejected} rejected, {summary.pending} pending
      </p>
      {!loaded && <p className={`text-sm ${MUTED}`}>Loading the review…</p>}
      {loaded && (
        <>
          <h4 className={`text-sm font-semibold ${STRONG}`}>Rules</h4>
          {data.rules.length === 0 ? <p className={`text-sm ${MUTED}`}>No draft rules are recorded for this pack's market.</p> : (
            <ul className="space-y-2">
              {data.rules.map((r) => <CommentThread key={r.id} rule={r} comments={data.comments} canComment={data.commentable} onAdd={add} />)}
            </ul>
          )}
          <h4 className={`text-sm font-semibold ${STRONG}`}>Fixtures</h4>
          {data.decisions.some((d) => d.stale) && (
            <p className={`text-xs ${MUTED}`}>Earlier decisions made on another version's results are kept in the audit log and do not count here. Decide those fixtures again.</p>
          )}
          {data.fixtures.length === 0 ? <p className={`text-sm ${MUTED}`}>No signable fixture exists for this pack.</p> : (
            <ul className="space-y-2">
              {data.fixtures.map((f) => (
                <FixtureRow key={f.fixture_id} fixture={f} decision={latestDecisions(data.decisions)[f.fixture_id]} user={user} pack={pack}
                            busyKey={busy} onDecide={(fx, d) => (d === "reject" ? setRejecting(fx) : decide(fx, "sign"))} />
              ))}
            </ul>
          )}
        </>
      )}
      <ReasonModal open={Boolean(rejecting)} busy={false} error={null} title={rejecting ? `Reject ${rejecting.fixture_id}` : ""}
                   submitLabel="Reject fixture" onCancel={() => setRejecting(null)}
                   onSubmit={(reason) => { const f = rejecting; setRejecting(null); decide(f, "reject", reason); }} />
      {stepUp.modal}
    </section>
  );
}
