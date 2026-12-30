import { actionsChanged, sentTo } from "../../service/myActionsService";
import { createContext, useContext, useEffect, useLayoutEffect, useId, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ChevronDown, HelpCircle, Lock, Search, UserCheck } from "lucide-react";

import useMediaQuery, { BELOW_SM } from "../../hooks/useMediaQuery";
import { Button, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { platformRolesOf } from "../../config/roles";
import { errorReference, errorReferenceFor, rememberErrorReference } from "../../service/errorReference";
import { parseInstant } from "../../utils/billing-helpers";
import { MAKER_REASON, approveBlockedReason, canApproveTaxRegistry, canWriteTaxRegistry } from "./access";
import {
  ActionBar, CountryFilter, InlineError, MUTED, STRONG, StepLine, formatShortDate, formatShortDateTime, personLabel, statusText, useTaxPeople,
} from "./shared";
import { plainProblem } from "./plainText";

/* Items 143 to 158 (29 Dec 2026): what every Tax Control Center page shares so that it explains itself.
 *  - StickyBar: a bar that stays while a panel scrolls, solid, with a shadow once something is behind it.
 *  - GuideBar: the steps, what to do now, who can do it, and the one main button. On a phone the buttons are a footer.
 *  - GuidedField: a field with a "?" that says in one sentence what it means.
 *  - useListTools: search, remembered country, status chips with counts, "Needs my action" (sorting is in the headings).
 * Everything here only presents: who may do what is still decided by access.js and, finally, by the backend. */

// ── 143: a bar that nothing shows through ────────────────────────────────

/** The nearest ancestor that scrolls (the dialog's body), or null. */
function scrollerOf(el) {
  let node = el?.parentElement;
  while (node && node !== document.body) {
    if (/(auto|scroll)/.test(window.getComputedStyle(node).overflowY)) return node;
    node = node.parentElement;
  }
  return null;
}

/** Sticks to the top of a dialog's body. The negative offsets cover the body's own padding (Chrome sticks a bar below that
 *  padding, and the text showed in the gap), and `scroll-padding-top` keeps anything scrolled to, such as a focused
 *  field, clear of the bar. Below 640px the bar scrolls away: a phone has no room for it, and has the footer instead. */
export function StickyBar({ children, ...rest }) {
  const ref = useRef(null);
  const [stuck, setStuck] = useState(false);
  useEffect(() => {
    const bar = ref.current;
    const scroller = scrollerOf(bar);
    if (!scroller) return undefined;
    const measure = () => {
      const pinned = window.getComputedStyle(bar).position === "sticky";
      scroller.style.scrollPaddingTop = pinned ? `${bar.offsetHeight + 8}px` : "";
      setStuck(pinned && scroller.scrollTop > 0);
    };
    measure();
    scroller.addEventListener("scroll", measure, { passive: true });
    const watch = typeof ResizeObserver === "function" ? new ResizeObserver(measure) : null;
    watch?.observe(bar);
    return () => {
      scroller.removeEventListener("scroll", measure);
      watch?.disconnect();
      scroller.style.scrollPaddingTop = "";
    };
  }, []);
  return (
    <div ref={ref} data-stuck={stuck || undefined} {...rest}
      className={`-mx-4 -mt-4 space-y-3 border-b border-slate-200 bg-white px-4 pb-3 pt-4 sm:sticky sm:-top-5 sm:z-20 sm:-mx-6 sm:-mt-5 sm:px-6 sm:pt-5 dark:border-slate-700 dark:bg-slate-900 ${
        stuck ? "shadow-md shadow-slate-900/10" : ""}`}>
      {children}
    </div>
  );
}

/** The bar at the bottom of a panel. It covers the body's padding the same way. */
export function StickyFooter({ children, ...rest }) {
  return (
    <div role="region" aria-label="Actions" {...rest}
      className="sticky -bottom-4 z-20 -mx-4 -mb-4 border-t border-slate-200 bg-white px-4 pb-[calc(0.75rem+env(safe-area-inset-bottom))] pt-3 shadow-[0_-4px_12px_rgba(15,23,42,0.08)] sm:-bottom-5 sm:-mx-6 sm:-mb-5 sm:px-6 dark:border-slate-700 dark:bg-slate-900">
      {children}
    </div>
  );
}

// ── 145: what every button does ──────────────────────────────────────────

const VALIDATE = "Checks every field and lists what to fix. Nothing goes live, and you can run it again at any time.";
const SUBMIT = "Sends it to a Tax Publisher to decide. After this it can only be approved or rejected, not changed.";
const APPROVE = "Records your approval. It can't be taken back, but nothing goes live until it is published.";
const REJECT = "Closes it with your reason, which the maker sees. It can't be reopened: a corrected version has to be made.";
const WITHDRAW = "Closes this draft. The record is kept, but it can't be reopened.";
const REGRESSION = "Replays test invoices with and without this version and lists what differs. It changes nothing, and you can run it again.";

/** One line per button: what happens, and whether it can be undone. */
export const ACTION_HELP = {
  rate: {
    edit: "Change the rate, dates, source or owner. It has to be validated again afterwards.",
    adopt: "Makes an AI proposal yours to check and submit. Nothing goes live. It can't be undone, but the draft can be withdrawn.",
    validate: VALIDATE, regression: REGRESSION, submit: SUBMIT, approve: APPROVE, reject: REJECT, withdraw: WITHDRAW,
    preview: "Counts the issued invoices that a rate for past dates would have changed. It changes nothing, and you can run it again.",
    publish: "Makes this rate live for invoices on or after its start date. It can't be edited afterwards, only replaced by a new rate.",
  },
  availability: {
    edit: "Change the mode, gates or notes. It has to be validated again afterwards.",
    validate: VALIDATE, submit: SUBMIT, approve: APPROVE, reject: REJECT, withdraw: WITHDRAW,
    copy: "Opens a new draft with the same country, class, mode and gates 01 to 06. The rejected version stays as it is.",
    publish: "Makes this the market's setting for every company, now or at the time you choose. Only a new version, a pause or a rollback changes it again.",
  },
  pack: {
    report: "Adds the result of the pack's automated tests. You can replace it until the pack is submitted.",
    validate: VALIDATE, regression: REGRESSION, submit: SUBMIT, approve: APPROVE, reject: REJECT, withdraw: WITHDRAW,
    "sign-all": "Signs every example you have checked. You choose them in the next window, and each signature is recorded in your name.",
    publish: "Makes this version decide tax for its markets, now or at the time you choose. Only a new version or a rollback changes that.",
  },
  codes: {
    add: "Adds one code to this draft. You can edit or remove it until the set is submitted.",
    validate: VALIDATE, submit: SUBMIT, approve: APPROVE, reject: REJECT, withdraw: WITHDRAW,
    publish: "Lets tenants use these codes and replaces the set they use now. Only another set can change that.",
  },
  source: {
    register: "Adds the source to the register. It can't be edited afterwards; a mistake can be retired while it has no evidence.",
    capture: "Uploads the official copy. Permanent: it can't be changed later.",
    retire: "Hides the source from every picker. The record and your reason are kept. It can't be brought back, but you can register it again.",
    compare: "Checks the captured file against a SHA-256 you paste. Your check is recorded; nothing else changes.",
  },
  monitor: {
    add: "Starts checking an official page for changes. Nothing is published from it, and you can propose to stop it later.",
    check: "Looks at the page now. If it changed, a review opens. Nothing else changes.",
    raise: "Checks this source more often from now on. Going back needs a second person.",
    propose: "Asks a second person to agree to less checking. Nothing changes until they do.",
    approve: "The change takes effect at once. Another change can be proposed later.",
    reject: "The source keeps being checked as it is now. Your reason is kept.",
    captured: "Closes this review and links the new source revision. It can't be reopened.",
    dismiss: "Closes this review as not a legal change, with your reason. It can't be reopened.",
    checked: "Closes this reminder with a note of what you checked. It can't be reopened.",
    reviewed: "Records that the source was read again and sets the next date. It can't be undone.",
  },
  pause: {
    pause: "Asks a different person to stop new invoices in this country. Nothing stops until they approve. It can be resumed.",
    resume: "Asks a different person to open the country again. Nothing opens until they approve.",
    approve: "Takes effect at once for every company that sells there. It can be reversed by a new request.",
    reject: "Nothing changes. The person who asked sees your reason.",
  },
};
export const withHelp = (kind, actions) => actions.map((a) => ({ help: ACTION_HELP[kind]?.[a.key], ...a }));

/** The lines under a group of buttons that has no ActionBar: "Pause Australia: Asks a different person…". */
export function ButtonHelp({ items, label = "What do these buttons do?" }) {
  const shown = items.filter(([, text]) => text);
  if (!shown.length) return null;
  return (
    <details className="group text-xs">
      <summary className={`inline-flex min-h-6 cursor-pointer items-center gap-1 rounded font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${MUTED}`}>
        <HelpCircle size={14} aria-hidden="true" />{label}
      </summary>
      <dl className="mt-1 space-y-1">
        {shown.map(([name, text]) => (
          <div key={name}><dt className={`inline font-semibold ${STRONG}`}>{name}: </dt><dd className={`inline ${MUTED}`}>{text}</dd></div>
        ))}
      </dl>
    </details>
  );
}

// ── 155: after an action ─────────────────────────────────────────────────

/** The server's message in plain words. Its reference number, when it sent one, stays with it. */
export function plainError(err, fallback = "The action failed. Try again.") {
  const text = plainProblem(err?.message || fallback).replace(/ Fix it with Amend\.$/, "");   // said next to the form itself
  rememberErrorReference(text, errorReference(err) || errorReferenceFor(err?.message));
  return text;
}

/**
 * The actions of one panel: `act(key, fn, reason)` runs one, then calls onDone(result, key) and shows done(key, result) as a
 * toast (a text, or [text, link]). When an action with a reason fails, its dialog opens again with what was typed and the
 * error in it; other errors are in `error`. Spread `dialog` on the ReasonModal.
 */
export function useActions({ onDone, done, toast }) {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const [asking, setAsking] = useState(null);
  const act = async (key, fn, reason) => {
    setBusy(key);
    setError(null);
    try {
      const result = await fn();
      if (!result) return null;
      await onDone?.(result, key);
      const say = done?.(key, result);
      if (say) toast?.show(...[].concat(say));
      actionsChanged();
      // Item 222: who can decide it, by name. Asked after the toast, so a slow or failed answer never delays the result.
      const item = key === "submit" && Array.isArray(say) && say[1]?.to?.split("?item=")[1];
      if (item) sentTo("super_admin", item.replace(/-(\d+)$/, ":$1")).then((r) => { if (r?.text) toast?.show(`${say[0]} ${r.text}.`, say[1]); });
      return result;
    } catch (err) {
      if (reason) setAsking({ key, text: reason, error: plainError(err) }); else setError(plainError(err));
      return null;
    } finally {
      setBusy(null);
    }
  };
  return {
    busy, error, setError, act, asking: asking?.key || null, ask: (key, options) => setAsking({ key, ...options }), stopAsking: () => setAsking(null),
    withdrawRetry: asking?.key === "withdraw" ? { initial: asking.text, error: asking.error } : null,        // shown by useWithdraw's own dialog
    dialog: { open: Boolean(asking) && asking.key !== "withdraw", initial: asking?.text || "", mustAdd: Boolean(asking?.mustAdd), error: asking?.error || null },
  };
}

/** What a rejection opens with: a start to complete, refused as it stands. */
export const REJECT_START = "Please correct and send it again: ";

/** Whose step the next one is, for the end of a toast. */
export const BY = { maker: "Who: a Tax Reviewer.", checker: "Who: a Tax Publisher who didn't make it." };
/** The link of a "Submitted" toast: the inbox, at this item. `kind` is the inbox's name for it. */
export const inboxLink = (kind, id) => ({ to: `/super-admin/tax/inbox?item=${kind}-${id}`, label: "Open in Approvals inbox" });

/** "Approved. Next: Publish. Who: …" and the like, for every versioned item. `more` overrides or adds texts. */
export const versionDone = (kind, more = {}) => (key, result) => {
  const status = result?.staged_rate?.status || result?.status;
  if (more[key]) return more[key](result);
  if (key === "validate" && status !== "VALIDATED") return ["Checked. There are problems to fix: they are listed below.", { tone: "amber" }];
  return {
    validate: `Validated. Next: Submit for approval. ${BY.maker}`,
    submit: ["Submitted. Next: Approve or reject it. " + BY.checker, inboxLink(kind, result?.staged_rate?.id || result?.id)],
    approve: `Approved. Next: Publish. ${BY.checker}`,
    reject: "Rejected. The person who submitted it sees your reason. Next: they make a corrected version.",
    publish: status === "SCHEDULED" ? "Scheduled. It goes live by itself at the time you chose." : "Published. It is live. Nothing more to do.",
    withdraw: kind === "market_availability" ? "Withdrawn. The record is kept: untick Hide closed to see it." : "Withdrawn. The record is kept under Show withdrawn.",
  }[key];
};

// ── 144: the steps, what to do now, and who can do it ────────────────────

const involved = (v) => [v?.maker_user_id, v?.created_by_user_id, v?.adopted_by_user_id].filter((id) => id != null);
const rolesOfPerson = (p) => (p.platform_roles || [p.platform_role]).map((r) => String(r || "").toUpperCase());
const NOBODY = { maker: "No Tax Reviewer is set up yet. Ask a Platform Administrator to assign one.",
                 checker: "No other Tax Publisher is set up yet. Ask a Platform Administrator to assign one." };
const WHO = { maker: "A Tax Reviewer", checker: "A Tax Publisher who didn't make it", either: "A Tax Reviewer or Tax Publisher" };

/** Who can do a step ("maker" drafts and submits, "checker" approves and publishes, "either"): { you, blocked, who, people }.
 *  The same rules as access.js; `people` is null while the names load. */
export function stepAccess(role, version, user, people) {
  const roles = platformRolesOf(user);
  const writer = canWriteTaxRegistry(roles);
  const approver = canApproveTaxRegistry(roles);
  const refused = approveBlockedReason(user, version);
  const you = role === "maker" ? writer : role === "checker" ? !refused : writer || approver;
  const blocked = you ? null
    : role === "checker" ? (refused === MAKER_REASON ? "You prepared or submitted it, so a different person has to decide."
      : "Your role prepares changes. A Tax Publisher decides them.")
      : "Your role decides changes. A Tax Reviewer prepares them.";
  const wanted = role === "maker" ? ["TAX_REVIEWER"] : role === "checker" ? ["TAX_PUBLISHER"] : ["TAX_REVIEWER", "TAX_PUBLISHER"];
  const names = people?.filter((p) => p.active !== false && p.id !== user?.id && rolesOfPerson(p).some((r) => wanted.includes(r))
    && !(role === "checker" && involved(version).includes(p.id))).map(personLabel);
  return { you, blocked, who: WHO[role], people: names ?? null, nobody: NOBODY[role] || NOBODY.maker };
}

export function WhoCan({ role, version, user }) {
  const people = useTaxPeople();
  const a = stepAccess(role, version, user, people);
  if (a.you) {
    return (
      <p data-testid="who-can" className={`flex items-start gap-1.5 text-sm ${STRONG}`}>
        <UserCheck size={16} className="mt-0.5 shrink-0 text-emerald-700 dark:text-emerald-300" aria-hidden="true" />
        <span><span className="font-semibold">Who can do this:</span> You</span>
      </p>
    );
  }
  return (
    <p data-testid="who-can" className={`flex items-start gap-1.5 text-sm ${STRONG}`}>
      <Lock size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
      <span className="min-w-0 break-words">
        <span className="font-semibold">You can&apos;t do this step.</span> {a.blocked}{" "}
        <span className="font-semibold">Who can:</span>{" "}
        {a.people === null ? a.who : a.people.length ? `${a.who}: ${a.people.join(", ")}` : a.nobody}
      </span>
    </p>
  );
}

/** Who did each finished step and when: the last one in view, all of them on request. `done` is { stepIndex: { by, at } }. */
function DoneSteps({ steps, done }) {
  const rows = steps.map((s, i) => [s, done?.[i]]).filter(([, d]) => d && (d.by || d.at));
  if (!rows.length) return null;
  const text = (d) => [d.by, d.at && formatShortDateTime(d.at)].filter(Boolean).join(", ");
  const [last, lastDone] = rows[rows.length - 1];
  return (
    <details className="group text-xs" data-testid="done-steps">
      <summary className={`cursor-pointer rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${MUTED}`}>
        Last done: <span className={`font-semibold ${STRONG}`}>{last}</span> by {text(lastDone)}
        {rows.length > 1 && <span className="ml-1 underline underline-offset-2">Show all</span>}
      </summary>
      <ul className="mt-1 space-y-0.5">
        {rows.map(([s, d]) => <li key={s} className={MUTED}><span className={`font-semibold ${STRONG}`}>{s}</span>: {text(d)}</li>)}
      </ul>
    </details>
  );
}

// ── 161: what each step does, in the card that opens on a step ───────────

const step = (does, role, unlocks) => ({ does, role, unlocks });
const CHECKED = "Submit for approval.";
/** For each kind, one card per step of its step line: what it does, whose step it is and what it makes possible. */
export const STEP_CARDS = {
  rate: [
    step("Enter the percentage, its dates, the owner and the legal source.", "maker", "Validate."),
    step("Checks every field and lists what to fix. Nothing goes live.", "maker", "The regression run."),
    step("Replays test invoices with and without this rate, to show what would change.", "maker", "Submit for approval, or the retroactive preview if the rate covers past dates."),
    step("Only for past dates: counts the issued invoices that would have had a different tax. It changes none of them.", "either", CHECKED),
    step("Sends it to a different person with your reason. It can't be edited after this.", "maker", "Approve or reject."),
    step("A second person checks the rate against its source and decides.", "checker", "Publish."),
    step("Makes the rate live for invoices on or after its start date.", "checker", "The tax engine uses the rate."),
  ],
  availability: [
    step("Set the market's mode, and the result and evidence of each launch gate.", "maker", "Validate."),
    step("Checks the mode against the gates and lists what to fix. Nothing goes live.", "maker", CHECKED),
    step("Sends it to a different person with your reason. It can't be edited after this.", "maker", "Approve or reject."),
    step("A second person checks the gates and their evidence and decides.", "checker", "Publish."),
    step("Makes this the market's setting for every company, now or at the time you choose.", "checker", "Companies can use the market as its mode allows."),
  ],
  pack: [
    step("Adds a version of the coded pack to the registry as a draft. The tax engine ignores a draft.", "maker", "Attach the golden report."),
    step("Adds the result of the pack's automated tests against worked examples.", "maker", "Validate."),
    step("Only if the version must not apply from the beginning: sets its first day.", "maker", "Nothing waits for this. The pack can be validated without a date."),
    step("Checks the report, the sources and the dates, and lists what to fix.", "maker", "The regression run."),
    step("Replays test invoices with and without this version, to show what would change.", "maker", CHECKED),
    step("Sends it to a different person with your reason. It can't be edited after this.", "maker", "Signing the fixtures."),
    step("A second person checks each worked example against the law and signs it in their own name.", "checker", "Approve. It stays blocked until every fixture is signed."),
    step("A second person decides about the whole version, with a reason.", "checker", "Publish."),
    step("Makes this version decide tax for its markets, now or at the time you choose.", "checker", "The tax engine uses this version."),
  ],
  codes: [
    step("Add the codes that companies choose for what they sell.", "maker", "Validate."),
    step("Checks the codes and lists what to fix. Nothing goes live.", "maker", CHECKED),
    step("Sends the set to a different person with your reason. It can't be edited after this.", "maker", "Approve or reject."),
    step("A second person checks the codes and decides.", "checker", "Publish."),
    step("Replaces the set that companies use now.", "checker", "Companies can use these codes."),
  ],
  source: [
    step("Records which law or official page this is. No file yet.", "maker", "Capture evidence."),
    step("Uploads the official copy. It is permanent, and its SHA-256 is recorded.", "maker", "A rate can use this source."),
    step("Compares the file's SHA-256 with the one in the manifest. Nobody has to do it.", "either", "Nothing waits for this."),
    step("Choose this source as the legal source of a rate.", "maker", "The rate can be checked and approved by a different person."),
  ],
};

function StepCard({ id, steps, index, current, passed, card, done, version, user, style }) {
  const people = useTaxPeople();
  const a = stepAccess(card.role, version, user, people);
  const finished = index < current && !passed;
  const when = done && [done.by && `by ${done.by}`, done.at && formatShortDateTime(done.at)].filter(Boolean).join(", ");
  const rows = [
    ["Who can do it", a.you ? "You" : `${a.who}${a.people?.length ? `: ${a.people.join(", ")}` : ""}`],
    ["Status", finished ? `Done${when ? ` ${when}` : ""}` : passed ? "Not done: it was not needed" : index === current ? "This is the step to do now" : "Waits for the steps before it"],
    ["What it unlocks", card.unlocks],
  ];
  return (
    <div id={id} role="note" data-testid="step-card" style={style}
      className="absolute z-30 w-80 max-w-full rounded-xl border border-slate-300 bg-white p-3 text-left text-sm shadow-lg dark:border-slate-600 dark:bg-slate-800">
      <p className={`font-bold ${STRONG}`}>Step {index + 1} of {steps.length}: {steps[index]}</p>
      <p className={`mt-1 ${STRONG}`}>{card.does}</p>
      <dl className="mt-2 space-y-1">
        {rows.map(([term, text]) => (
          <div key={term} className="break-words"><dt className={`inline font-semibold ${STRONG}`}>{term}: </dt><dd className={`inline ${STRONG}`}>{text}</dd></div>
        ))}
      </dl>
    </div>
  );
}

/** The step line with a card on each step. A mouse opens it by pointing; a tap, Enter or Space opens it and closes it again. */
function Steps({ steps, cards, done, version, user, current, skipped = [], label }) {
  const id = useId();
  const box = useRef(null);
  const [open, setOpen] = useState(null);                       // { index, pinned, left, top }
  const place = (index, pinned, target) => {
    const wrap = box.current.getBoundingClientRect();
    const at = target.getBoundingClientRect();
    setOpen({ index, pinned, left: Math.max(0, Math.min(at.left - wrap.left, wrap.width - 320)), top: at.bottom - wrap.top });
  };
  if (!cards) return <StepLine steps={steps} current={current} skipped={skipped} label={label} />;
  return (
    <div ref={box} className="relative" onMouseLeave={() => setOpen(null)}
      onKeyDown={(e) => { if (e.key === "Escape" && open) { e.stopPropagation(); setOpen(null); } }}
      onBlur={(e) => { if (!box.current?.contains(e.relatedTarget)) setOpen(null); }}>
      <StepLine steps={steps} current={current} skipped={skipped} label={label} button={(i) => ({
        "aria-expanded": open?.index === i, "aria-controls": open?.index === i ? id : undefined, "aria-label": `Step ${i + 1}, ${steps[i]}: what is this?`,
        onMouseEnter: (e) => { if (open?.index !== i) place(i, false, e.currentTarget); },
        onClick: (e) => (open?.index === i && open.pinned ? setOpen(null) : place(i, true, e.currentTarget)),
      })} />
      {open && (
        <StepCard id={id} steps={steps} index={open.index} current={current} passed={skipped.includes(open.index)} card={cards[open.index]} done={done?.[open.index]}
                  version={version} user={user} style={{ left: open.left, top: open.top }} />
      )}
    </div>
  );
}

/** Secondary actions left, the main one right; on a phone the main one is full width and the rest open from "More". */
function Actions({ actions, busyKey, highlight }) {
  const phone = useMediaQuery(BELOW_SM);
  const [more, setMore] = useState(false);
  const visible = actions.filter((a) => !a.hidden);
  const main = visible.filter((a) => a.variant === "primary");
  // Item 195: the secondary buttons, then Reject in red, then the one main button at the end; all the same size.
  const others = visible.filter((a) => a.variant !== "primary");
  const rest = [...others.filter((a) => a.key !== "reject"), ...others.filter((a) => a.key === "reject")];
  if (!phone || rest.length < 2) return <ActionBar actions={[...rest, ...main]} busyKey={busyKey} fill={phone} highlight={highlight} footer />;
  return (
    <div className="space-y-2">
      {more && <div id="more-actions"><ActionBar actions={rest} busyKey={busyKey} footer /></div>}
      <div className="flex items-start gap-2">
        <Button size="sm" className="min-h-11 shrink-0" icon={ChevronDown} aria-expanded={more} onClick={() => setMore((v) => !v)}>More actions</Button>
        {main.length > 0 && <div className="min-w-0 flex-1"><ActionBar actions={main} busyKey={busyKey} fill highlight={highlight} footer /></div>}
      </div>
    </div>
  );
}

/**
 * The guide of a rate, rule pack, market, tax-code set or source: the steps at the top, and pinned at the bottom of the panel
 * (item 161) the next step in words, who can do it and its button, so they are in view however long the panel is.
 * steps / current / skipped / done / cards (STEP_CARDS): the step line. next: { what, role } for the current step, or null.
 * actions: ActionBar actions, the current step's with variant "primary". error: what went wrong, beside the button.
 * highlight: a number that goes up after a save (item 152): the next step's button is focused and ringed for a moment.
 */
/** Without the steps in `omit` (indexes): a step that this item never has (item 164). */
function without(omit, { steps, current, skipped = [], done = {}, cards }) {
  const keep = steps.map((_, i) => i).filter((i) => !omit.includes(i));
  const at = (i) => keep.filter((k) => k < i).length;
  return { steps: keep.map((i) => steps[i]), current: at(current), skipped: skipped.filter((i) => keep.includes(i)).map(at),
           done: Object.fromEntries(keep.map((i, n) => [n, done?.[i]])), cards: cards && keep.map((i) => cards[i]) };
}

export function GuideBar({ omit, label, next, version, user, actions = [], busyKey, error, ended = false,
                           highlight = 0, testId, children, ...progress }) {
  const { steps, current, skipped, done, cards } = omit?.length ? without(omit, progress) : progress;
  const phone = useMediaQuery(BELOW_SM);
  const any = actions.some((a) => !a.hidden);
  const pinned = any || Boolean(next?.role);                    // nothing to pin once nobody has anything left to do
  const [glow, setGlow] = useState(false);
  const here = useRef(null);
  useEffect(() => {
    if (!highlight) return undefined;
    setGlow(true);
    // After the form dialog closed and gave the focus back.
    const go = setTimeout(() => {
      const button = here.current?.closest('[role="dialog"]')?.querySelector("[data-main]");
      button?.scrollIntoView?.({ block: "nearest" });
      button?.focus();
    }, 50);
    const stop = setTimeout(() => setGlow(false), 4000);
    return () => { clearTimeout(go); clearTimeout(stop); };
  }, [highlight]);
  const line = { steps, cards, done, version, user, current, skipped, label };
  const what = next && <p className={`text-sm ${STRONG}`} data-testid="next-step"><span className="font-semibold">Next:</span> {next.what}</p>;
  return (
    <>
      <StickyBar data-testid={testId}>
        <span ref={here} hidden />
        {!ended && (phone ? <PhoneSteps {...line} /> : <Steps {...line} />)}
        {!pinned && what}
        {!ended && <DoneSteps steps={steps} done={done} />}
        {children}
        {!pinned && <InlineError message={error} />}
      </StickyBar>
      {pinned && (
        <FooterSlot>
          <div className="space-y-2">
            <InlineError message={error} />
            {what}
            {next?.role && <WhoCan role={next.role} version={version} user={user} />}
            {any && <Actions actions={actions} busyKey={busyKey} highlight={glow} />}
          </div>
        </FooterSlot>
      )}
    </>
  );
}

/** "Step 6 of 7: Approve", a bar that fills up, and the whole list on request. */
function PhoneSteps(line) {
  const { steps, current } = line;
  const at = Math.min(current, steps.length - 1);
  return (
    <details className="group">
      <summary className={`cursor-pointer rounded text-sm font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 ${STRONG}`}>
        {current >= steps.length ? `All ${steps.length} steps done` : `Step ${at + 1} of ${steps.length}: ${steps[at]}`}
      </summary>
      <div className="mt-2"><Steps {...line} /></div>
      <span aria-hidden="true" className="mt-2 flex gap-1">
        {steps.map((s, i) => <span key={s} className={`h-1.5 flex-1 rounded-full ${i < current ? "bg-emerald-600" : i === current ? "bg-blue-700" : "bg-slate-200 dark:bg-slate-700"}`} />)}
      </span>
    </details>
  );
}

// The footer has to be the panel's last element to stick to its bottom, while the bar is its first: GuideLayout keeps a place
// for it after the content.
const FooterContext = createContext(null);
function FooterSlot({ children }) {
  const set = useContext(FooterContext);
  useLayoutEffect(() => { set?.(children); });      // in the same paint: a button must never lag behind its step
  useLayoutEffect(() => () => set?.(null), [set]);
  return null;
}
export function GuideLayout({ children, footerTestId }) {
  const [footer, setFooter] = useState(null);
  const last = useRef(null);
  // The children are new elements on every render: only the parent's own render may pass them on, or it would never end.
  const set = useMemo(() => (node) => { if (last.current !== node) { last.current = node; setFooter(node); } }, []);
  return (
    <FooterContext.Provider value={set}>
      {children}
      {footer && <StickyFooter data-testid={footerTestId}>{footer}</StickyFooter>}
    </FooterContext.Provider>
  );
}

// ── 145: "?" next to a field label ───────────────────────────────────────

export const FIELD_HELP = {
  tier: "How strong the source is: the law itself comes first, then official data, then official guidance that explains the law.",
  method: "How the text or data reached us, for example read from the official website or typed out and checked by hand.",
  handoff: "The short reference used in the tax handoff list, such as AU-10, so everyone means the same source.",
  permission: "Whether the publisher lets us keep and show this copy. A rate can't use a source that is Denied or Unknown.",
  valid_from: "The first day the rate applies, by the date in the country where the tax is charged.",
  valid_to: "The first day the rate no longer applies. Leave it empty if the law gives no end date.",
  owner: "The person accountable for this rate.",
  product_scope: "Which products the rate covers. GENERAL means everything that has no special rate.",
  component: "The tax this rate belongs to, such as Australian GST or UK VAT.",
  tax_code: "The kind of rate, such as standard, reduced or zero.",
  rate_kind: "How the law classes the rate. It decides how the rate is named on invoices.",
  legal_source: "The law or official page that states this rate. Its evidence has to be captured before the rate can be approved.",
  supersedes: "The live rate that this one replaces. Leave it empty if this only adds a new period.",
  authority: "The official body that publishes the source, not the website's name.",
  url: "The official address that will still show this text later. It has to start with https://.",
  citation: "Where in the source the rule is, such as the Act, section and paragraph.",
  language: "The language the source is written in, as a short code such as en.",
  mode: "What the platform does for this market: only shows rates, calculates tax, or nothing.",
  gate_evidence: "Where the proof is: a source, a rule pack or a test report. The gate's own name is not proof.",
  risk_tier: "How often the page is checked for changes.",
};

/** A "?" button that shows one sentence under the label. It works by mouse, touch and keyboard. */
export function HelpTip({ label, text, id }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" title={text} aria-expanded={open} aria-controls={id} onClick={() => setOpen((v) => !v)}
        className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full text-slate-500 hover:bg-slate-100 hover:text-slate-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 dark:hover:bg-white/10">
        <HelpCircle size={15} aria-hidden="true" /><span className="sr-only">What does {label} mean?</span>
      </button>
      <p id={id} hidden={!open} className={`w-full basis-full text-xs normal-case ${STRONG}`}>{text}</p>
    </>
  );
}

/** The kit's Field with a "?" beside the label (the button is outside the label, so the field keeps its plain name). */
export function GuidedField({ label, htmlFor, required, error, hint, help, children, className = "" }) {
  const helpId = useId();
  return (
    <div className={`min-w-0 ${className}`}>
      <div className="mb-1 flex flex-wrap items-center gap-x-1">
        <label htmlFor={htmlFor} className="block text-xs font-semibold uppercase tracking-wider text-slate-600 dark:text-slate-300">
          {label}{required && <span className="ml-0.5 text-red-600">*</span>}
        </label>
        {help && <HelpTip label={label} text={help} id={helpId} />}
      </div>
      {children}
      {error ? <p className="mt-1.5 text-xs font-medium text-red-600" role="alert">{error}</p>
        : hint ? <p className={`mt-1.5 text-xs ${MUTED}`}>{hint}</p> : null}
    </div>
  );
}

// ── 153: finding things in a list ────────────────────────────────────────

const COUNTRY_KEY = "zoiko.tcc.country";
/** The last country chosen on any Tax Control Center list. Private windows can refuse storage: then it is just not kept. */
export function rememberedCountry() {
  try { return window.localStorage.getItem(COUNTRY_KEY) || ""; } catch { return ""; }
}
export function rememberCountry(code) {
  try { if (code) window.localStorage.setItem(COUNTRY_KEY, code); else window.localStorage.removeItem(COUNTRY_KEY); } catch { /* not kept */ }
}
/** [country, setCountry]: one choice shared by every list, kept for the next visit. */
export function useCountryChoice() {
  const [country, set] = useState(rememberedCountry);
  return [country, (code) => { set(code); rememberCountry(code); }];
}

/** Opens the item of a link such as /super-admin/tax/rates?open=36 (from the inbox). `fetchOne(id)` is for a list that may not hold it. */
export function useOpenFromLink(items, setOpen, fetchOne) {
  const [params, setParams] = useSearchParams();
  const wanted = params.get("open");
  const fetchRef = useRef(fetchOne);
  fetchRef.current = fetchOne;
  const hit = wanted && items.find((r) => String(r.id) === wanted);
  useEffect(() => {
    if (!wanted) return undefined;
    let cancelled = false;
    const show = (row) => { if (!cancelled && row) { setOpen(row); setParams({}, { replace: true }); } };
    if (hit) show(hit); else fetchRef.current?.(wanted).then(show).catch(() => {});
    return () => { cancelled = true; };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, Boolean(hit)]);
}

/** The newest of a version's own dates. */
export function changedAt(row) {
  const at = [row.last_change?.at, row.retirement?.at, row.withdrawal?.at, row.superseded_at, row.published_at, row.approved_at,
              row.submitted_at, row.validated_at, row.updated_at, row.retrieved_at, row.created_at].filter(Boolean);
  return at.reduce((a, b) => (!a || parseInstant(b) > parseInstant(a) ? b : a), null);
}

/** Drafts wait for a Tax Reviewer; decisions and publishing for a Tax Publisher who didn't make the version. */
export function needsMyAction(user) {
  const writer = canWriteTaxRegistry(platformRolesOf(user));
  return (row) => (["PENDING_REVIEW", "VALIDATION_FAILED", "CONFLICT_ESCALATED", "VALIDATED"].includes(row.status) && writer)
    || (["IN_APPROVAL", "APPROVED"].includes(row.status) && !approveBlockedReason(user, row));
}

/** The sortable "Last change" column that every list has. */
export const LAST_CHANGE = { key: "changed", label: "Last change", nowrap: true, sort: "date", sortValue: changedAt, render: (r) => formatShortDate(changedAt(r)) };

/**
 * Filters loaded rows: { rows, toolbar, active }. `country`/`setCountry` come from useCountryChoice (some lists also
 * send the country to the server); `countryOf` returns one code or a list; `statusOf` a status that TaxStatusBadge knows.
 */
export function useListTools({ items, noun, searchText, countryOf, country, setCountry, countryCodes, statusOf = (r) => r.status, statusLabel = statusText,
                               needsMe, more, extra, initialSearch = "" }) {
  const [search, setSearch] = useState(initialSearch);
  const [status, setStatus] = useState("");
  const [mine, setMine] = useState(false);
  const base = useId();
  const inCountry = items.filter((r) => { if (!country || !countryOf) return true; const c = countryOf(r); return Array.isArray(c) ? c.includes(country) : c === country; });
  const words = search.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = inCountry.filter((r) => { const text = String(searchText(r)).toLowerCase(); return words.every((w) => text.includes(w)); });
  const waiting = needsMe ? found.filter(needsMe) : [];
  const pool = mine && needsMe ? waiting : found;
  const counts = new Map();
  for (const r of pool) counts.set(statusOf(r), (counts.get(statusOf(r)) || 0) + 1);
  if (status && !counts.has(status)) counts.set(status, 0);
  const rows = pool.filter((r) => !status || statusOf(r) === status);
  const active = Boolean(search || status || mine || (country && countryOf));
  const clear = () => { setSearch(""); setStatus(""); setMine(false); if (countryOf) setCountry(""); };
  const chip = (on) => `inline-flex min-h-9 items-center gap-1 rounded-full border px-3 text-xs font-semibold focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 max-sm:min-h-11 ${
    on ? "border-blue-700 bg-blue-700 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:bg-slate-900 dark:text-slate-200"}`;
  const toolbar = (
    <div className="mb-4 space-y-3" role="search" aria-label={`Find ${noun}`}>
      <div className="grid grid-cols-1 items-end gap-3 sm:grid-cols-2 lg:flex lg:flex-wrap">
        <label className="min-w-0 text-sm lg:w-64" htmlFor={`${base}-search`}>
          <span className={`mb-1 block text-xs font-semibold uppercase tracking-wider ${MUTED}`}>Search</span>
          <span className="relative block">
            <Search size={16} aria-hidden="true" className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-500" />
            <input autoComplete="off" id={`${base}-search`} type="search" value={search} onChange={(e) => setSearch(e.target.value)} className={`${FORM_CONTROL_CLASS} !pl-9`} placeholder="Type a word or number" />
          </span>
        </label>
        {countryOf && <CountryFilter id={`${base}-country`} value={country} onChange={setCountry}
          codes={[...(countryCodes || items.flatMap((r) => countryOf(r))), country]} />}
        {extra}
        {more}
      </div>
      <div className="flex flex-wrap items-center gap-2" role="group" aria-label="Filter by status">
        {needsMe && <button type="button" className={chip(mine)} aria-pressed={mine} onClick={() => setMine((v) => !v)}>Needs my action {waiting.length}</button>}
        {[...counts].map(([s, n]) => (
          <button key={s} type="button" className={chip(status === s)} aria-pressed={status === s} onClick={() => setStatus(status === s ? "" : s)}>
            {statusLabel(s)} {n}
          </button>
        ))}
        {active && <button type="button" className="min-h-9 rounded px-2 text-xs font-semibold text-brand-700 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50 dark:text-brand-300" onClick={clear}>Clear filters</button>}
      </div>
      <p className="sr-only" aria-live="polite">{rows.length} {noun} shown</p>
    </div>
  );
  return { rows, toolbar, active };
}
