import { useEffect, useMemo, useState } from "react";
import { Link, Navigate, useLocation } from "react-router-dom";
import { CheckCircle2, Clock, HelpCircle, RotateCw, XCircle } from "lucide-react";
import { getStoredUser } from "../../api/client";
import { SuccessMessage } from "../../components/billing-shared";
import { Skeleton, StatusPill } from "../../components/billing-ui";
import useMyWork from "../../hooks/useMyWork";
import { mayFollowLink } from "../../config/roles";
import { ageText, fullDate, money } from "../approvals/approvalsUi";
import RequestList, { TogetherResult } from "../approvals/RequestList";
import useDecisions from "../approvals/useDecisions";
import { waitText } from "./waitText";
import WhatCanIDo from "./WhatCanIDo";

/* My work (item 294, 30 Dec 2026): the Finance Approver's home. What waits for them, what others have, and what they decided.
 * Everything is the live approvals inbox; the server decides who may do what. Nothing here approves by itself. */

const LINK = "font-semibold text-blue-800 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600";
const sums = (list) => (list || []).map((s) => money(s.amount, s.currency)).join(" + ");

function Group({ group, now, actions }) {
  const n = group.items.length;
  return (
    <section aria-labelledby={`work-${group.key}`} data-testid={`work-${group.key}`} className="space-y-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
        <h3 id={`work-${group.key}`} className="text-base font-semibold text-slate-900">{group.title} <span className="font-normal text-slate-600">({n})</span></h3>
        <p className="text-sm text-slate-700">{n > 1 ? "oldest has waited" : "waiting"} {waitText(group.oldest, now)}{group.at_stake.length ? ` · ${sums(group.at_stake)}` : ""}</p>
      </div>
      <RequestList items={group.items} now={now} together {...actions} />
    </section>
  );
}

function Others({ rows, now }) {
  const [all, setAll] = useState(false);
  const shown = all ? rows : rows.slice(0, 5);
  return (
    <section id="others" aria-labelledby="others-title" data-testid="work-others" className="scroll-mt-24 rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
      <h2 id="others-title" className="text-lg font-semibold text-slate-900">Waiting on others</h2>
      {rows.length === 0 ? <p className="mt-1 text-sm text-slate-700">Nobody else has a step open. What your Org Admin or Zoiko must do next shows here.</p> : (
        <ul className="mt-2 divide-y divide-slate-100">
          {shown.map((r) => (
            <li key={r.key} className="py-2.5 text-sm">
              <p className="wrap-anywhere font-medium text-slate-900">{r.link && mayFollowLink("finance_approver", r.link) ? <Link to={r.link} className="hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">{r.title}</Link> : r.title}</p>
              {r.summary ? <p className="wrap-anywhere text-slate-700">{r.summary}</p> : null}
              <p className="wrap-anywhere text-slate-700"><span className="font-medium text-amber-900">Next: {r.waits_for}</span>{r.created_at ? <> · <span title={fullDate(r.created_at)}>{ageText(r.created_at, now)}</span></> : null}</p>
            </li>
          ))}
        </ul>
      )}
      {rows.length > 5 ? <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} className={`mt-1 min-h-11 text-sm ${LINK}`}>{all ? "Show fewer" : `Show all ${rows.length}`}</button> : null}
    </section>
  );
}

function Decided({ rows, now }) {
  return (
    <section aria-labelledby="decided-title" data-testid="work-decided" className="rounded-2xl border border-slate-200 bg-white p-4 sm:p-5">
      <h2 id="decided-title" className="text-lg font-semibold text-slate-900">You decided recently</h2>
      {rows.length === 0 ? <p className="mt-1 text-sm text-slate-700">Your last 10 decisions show here.</p> : (
        <>
          <ul className="mt-2 divide-y divide-slate-100">
            {rows.map((r) => (
              <li key={r.key} data-testid={`mine-${r.key}`} className="flex flex-wrap items-start justify-between gap-x-3 gap-y-1 py-2.5 text-sm">
                <div className="min-w-0">
                  <p className="wrap-anywhere font-medium text-slate-900">{r.link ? <Link to={r.link} className="hover:underline focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">{r.title}</Link> : r.title}</p>
                  <p className="text-slate-700">{r.amount != null ? `${money(r.amount, r.currency)} · ` : ""}<span title={fullDate(r.decided_at)}>{ageText(r.decided_at, now)}</span></p>
                </div>
                <StatusPill tone={r.status === "approved" ? "green" : "red"} icon={r.status === "approved" ? CheckCircle2 : XCircle}>{r.status === "approved" ? "Approved" : "Rejected"}</StatusPill>
              </li>
            ))}
          </ul>
          <Link to="/billing/approvals?tab=decided" className={`mt-1 inline-flex min-h-11 items-center text-sm ${LINK}`}>See every decision</Link>
        </>
      )}
    </section>
  );
}

export default function MyWorkPage() {
  const role = getStoredUser()?.role;
  const { data, error, reload } = useMyWork(role === "finance_approver");
  const { hash } = useLocation();
  const [done, setDone] = useState(null);
  const [help, setHelp] = useState(false);
  const { setReview, decide, panels } = useDecisions({ reload, onDone: setDone });
  const now = useMemo(() => Date.now(), [data]);    // eslint-disable-line react-hooks/exhaustive-deps
  const loaded = Boolean(data);
  useEffect(() => { if (loaded && hash) document.getElementById(hash.slice(1))?.scrollIntoView?.(); }, [hash, loaded]);
  if (role !== "finance_approver") return <Navigate to="/billing/my-actions" replace />;       // it is the Finance Approver's home
  const count = data?.figures?.waiting ?? 0;
  const actions = { onReview: setReview, onDecide: decide, onDone: (r) => { setDone(<TogetherResult {...r} />); reload(); } };
  return (
    <div className="mx-auto max-w-6xl space-y-6" data-testid="my-work">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">My work</h1>
          {data && count > 0 ? <p className="mt-1 text-sm text-slate-700" data-testid="work-count">{count === 1 ? "1 request needs" : `${count} requests need`} your decision. The oldest has waited {waitText(data.figures.oldest, now)}.</p> : null}
        </div>
        <button type="button" onClick={() => setHelp(true)} className="inline-flex min-h-11 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 md:min-h-10">
          <HelpCircle size={16} aria-hidden="true" /> What can I do here?
        </button>
      </header>
      <WhatCanIDo open={help} onClose={() => setHelp(false)} />
      <SuccessMessage message={done} onDismiss={() => setDone(null)} />
      {error ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-900">
          <span><strong>Your work could not be loaded.</strong> {error}</span>
          <button type="button" onClick={reload} className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-red-300 bg-white px-3 font-semibold md:min-h-9"><RotateCw size={14} aria-hidden="true" /> Retry</button>
        </div>
      ) : null}
      {!data && !error ? (
        <div role="status" aria-label="Loading your work" data-testid="work-skeleton" className="space-y-3">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-40 w-full" />)}</div>
      ) : null}
      {data ? (
        <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_340px]">
          <section aria-labelledby="waiting-title" className="min-w-0 space-y-6">
            <h2 id="waiting-title" className="flex items-center gap-2 text-lg font-semibold text-slate-900"><Clock size={18} aria-hidden="true" className="text-blue-700" /> Waiting for you</h2>
            {data.waiting.length ? data.waiting.map((g) => <Group key={g.key} group={g} now={now} actions={actions} />)
              : <p data-testid="work-nothing" className="!mt-2 text-sm text-slate-800">Nothing needs you. We'll show new requests here.</p>}
          </section>
          <div className="min-w-0 space-y-6">
            <Others rows={data.others} now={now} />
            <Decided rows={data.decided} now={now} />
          </div>
        </div>
      ) : null}
      {panels}
    </div>
  );
}
