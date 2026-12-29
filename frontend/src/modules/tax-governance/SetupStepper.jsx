import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Check, Circle, Clock } from "lucide-react";

import { StepTrack } from "../../components/saas-ui";
import { regimeIs } from "./regime";
import { listActivations, listRegimeChanges, listRegistrations } from "./governanceService";
import { mayEditBilling } from "../../components/EditorOnly";

/* Setup stepper per seller entity (23 Dec 2026). Five steps from "details complete" to "governed tax on". Everything is derived
 * from data the screens already load: the entity row, its registrations, activations and regime changes. Nothing here writes. */

const DEAD = new Set(["WITHDRAWN", "REJECTED", "EXPIRED", "SUPERSEDED", "REVOKED", "CANCELLED", "CANCELED"]);
const live = (rows) => (rows || []).filter((r) => !DEAD.has(String(r.status || "").toUpperCase()));
const BASE = "/billing/tax/governance";
/** The Regime page opened on this company (28 Dec 2026, item 68). */
export const regimeLink = (entityId) => `${BASE}/regime?entity=${entityId}`;

// Who acts on each step, in one or two words (for the compact step track).
const ACTOR = ["You", "You", "You", "Zoiko", "You, then Zoiko"];

export const STEP_LABELS = ["Complete entity", "Add tax registration", "Request activation", "Zoiko approves", "Governed tax on"];

/** `progress` = { registrations, activations, changes } (arrays, or null when they could not be read). Returns five steps:
 *  { n, label, state: "done" | "waiting" | "todo" | "unknown", who, hint, to?, action? }. Only the first step that is not done
 *  carries an action; later ones stay "to do" with no button. */
export function setupSteps(entity, { incomplete, progress, acts: mayAct = true }) {
  const you = mayAct ? "You (Org Admin)" : "Your Org Admin";           // a Finance Approver reads this list, they do not set tax up (item 125)
  const regs = progress?.registrations == null ? null : live(progress.registrations);
  const acts = progress?.activations == null ? null : live(progress.activations);
  const changes = progress?.changes == null ? null : progress.changes;
  const governed = regimeIs(entity.tax_regime, "GOVERNED");
  const approved = acts ? acts.some((a) => String(a.status).toUpperCase() === "APPROVED") : null;
  const regimePending = changes ? changes.some((c) => String(c.status).toUpperCase() === "PROPOSED") : false;

  const steps = [
    { label: STEP_LABELS[0], done: !incomplete, who: you, to: `${BASE}/entities`, action: "Complete entity details",
      hint: "A real legal name and country are needed before anything else." },
    { label: STEP_LABELS[1], done: regs ? regs.length > 0 : null, who: you, to: `${BASE}/registrations`, action: "Add registration",
      hint: "Where you are registered to charge tax, with your tax ID." },
    { label: STEP_LABELS[2], done: acts ? acts.length > 0 : null, who: you, to: `${BASE}/activations`, action: "Request activation",
      hint: "Ask Zoiko to turn tax on for a country, tax type and kind of sale." },
    { label: STEP_LABELS[3], done: approved, who: "Zoiko's tax approver", to: `${BASE}/activations`, action: "See activation status",
      hint: "Zoiko checks the registration and approves the activation." },
    { label: STEP_LABELS[4], done: governed, who: `${mayAct ? "You request" : "Your Org Admin requests"} it; Zoiko's tax approver approves`, to: regimeLink(entity.id), action: "Switch to Governed",
      hint: "Switch the entity to governed tax so invoices use the activation." },
  ];
  // A step is never Done after an earlier one that is not: a later "yes" is shown as to do (it would not mean anything yet).
  // An entity already on governed tax has passed every step, whatever the lists say.
  if (governed) steps.forEach((s) => { s.done = true; });
  else {
    let gap = false;
    steps.forEach((s) => { if (gap && s.done === true) s.done = false; if (s.done !== true) gap = true; });
  }
  let next = steps.findIndex((s) => s.done !== true);
  if (next === -1) next = steps.length;
  return steps.map((s, i) => {
    const n = i + 1;
    const actor = mayAct ? ACTOR[i] : ACTOR[i].replace("You", "Org Admin");
    if (s.done === true) return { n, label: s.label, state: "done", who: s.who, actor, hint: s.hint };
    if (s.done === null) return { n, label: s.label, state: "unknown", who: s.who, actor, hint: "Couldn't check this yet." };
    const isNext = i === next;
    // Waiting = the next move is someone else's: Zoiko approving an activation, or Zoiko approving a regime switch.
    const waiting = isNext && ((i === 3 && acts && acts.length > 0) || (i === 4 && regimePending));
    return { n, label: s.label, state: waiting ? "waiting" : "todo", who: s.who, actor, hint: s.hint, current: isNext,
      ...(isNext && mayAct ? { to: s.to, action: i === 4 && regimePending ? "See the request" : s.action } : {}) };
  });
}

/** A change that is waiting for Zoiko on an entity that is already governed: a PROPOSED activation or regime change.
 *  Returns { to } for the "View request" button, or null. (The five steps stay Done: governed tax is on.) */
export function pendingChange(entity, progress) {
  if (!regimeIs(entity.tax_regime, "GOVERNED") || !progress) return null;
  const proposed = (rows) => (rows || []).some((r) => String(r.status || "").toUpperCase() === "PROPOSED");
  if (proposed(progress.changes)) return { to: regimeLink(entity.id) };
  if (proposed(progress.activations)) return { to: `${BASE}/activations` };
  return null;
}

const ICON = { done: Check, waiting: Clock, todo: Circle, unknown: Circle };
const CHIP = {
  done: "bg-emerald-100 text-emerald-900", waiting: "bg-amber-100 text-amber-900",
  todo: "bg-slate-100 text-slate-800", unknown: "bg-slate-100 text-slate-800",
};
const WORD = { done: "Done", waiting: "Waiting", todo: "To do", unknown: "Unknown" };

export function useSetupProgress(entities) {
  const [byId, setById] = useState({});
  useEffect(() => {
    let cancelled = false;
    const read = (fn) => Promise.resolve().then(fn).then((r) => r?.items || []).catch(() => null);   // null = could not be read
    Promise.all(entities.map(async (e) => [e.id, {
      registrations: await read(() => listRegistrations({ seller_entity_id: e.id })),
      activations: await read(() => listActivations({ seller_entity_id: e.id })),
      changes: await read(() => listRegimeChanges({ seller_entity_id: e.id })),
    }])).then((pairs) => { if (!cancelled) setById(Object.fromEntries(pairs)); });
    return () => { cancelled = true; };
  }, [entities]);
  return byId;
}

/** The compact track state: the first step that is not done and not unknown is "next" (your turn) unless it is waiting for Zoiko. */
export function trackSteps(steps) {
  return steps.map((s) => ({ ...s, state: s.current && s.state === "todo" ? "next" : s.state }));
}

export function SetupStepper({ entity, incomplete, progress, name, variant = "list" }) {
  if (!progress) return <p className="mt-2 text-sm text-slate-700 dark:text-slate-300">Checking setup…</p>;
  const steps = setupSteps(entity, { incomplete, progress, acts: mayEditBilling() });
  if (variant === "horizontal" || variant === "vertical") {
    return (
      <div data-testid={`stepper-${entity.id}`}>
        <StepTrack steps={trackSteps(steps)} orientation={variant} label={`Setup steps for ${name}`} />
      </div>
    );
  }
  const doneCount = steps.filter((s) => s.state === "done").length;
  const nextStep = steps.find((s) => s.state !== "done");
  return (
    <div data-testid={`stepper-${entity.id}`}>
      <p className="mt-3 text-sm font-semibold text-slate-900 dark:text-slate-100">
        Setup: {doneCount} of {steps.length} steps done
        {nextStep ? <span className="font-normal text-slate-700 dark:text-slate-300"> — next: {nextStep.label} ({nextStep.who})</span> : null}
      </p>
      <ol aria-label={`Setup steps for ${name}`} className="mt-2 space-y-2">
        {steps.map((s) => {
          const Icon = ICON[s.state];
          return (
            <li key={s.n} data-state={s.state} className="flex flex-wrap items-start justify-between gap-2 rounded-lg border border-slate-200 p-2.5 dark:border-slate-700">
              <div className="flex min-w-0 items-start gap-2.5">
                <span aria-hidden="true" className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${CHIP[s.state]}`}>
                  {s.state === "done" ? <Icon size={14} /> : s.n}
                </span>
                <div className="min-w-0">
                  <p className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                    {s.label}{" "}
                    <span className={`ml-1 rounded-full px-2 py-0.5 text-xs font-semibold ${CHIP[s.state]}`}>{WORD[s.state]}</span>
                  </p>
                  <p className="text-xs text-slate-700 dark:text-slate-300">
                    {s.state === "done" ? s.hint : s.state === "waiting" ? `Waiting for ${s.who}.` : `${s.hint} Who acts: ${s.who}.`}
                  </p>
                </div>
              </div>
              {s.action ? (
                <Link to={s.to} className="rounded-lg bg-blue-700 px-3 py-1.5 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-blue-200">
                  {s.action}
                </Link>
              ) : null}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
