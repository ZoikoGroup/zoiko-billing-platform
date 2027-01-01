import { reasonReady } from "../../utils/reasonRules";
import SmartReason from "../../components/SmartReason";
import DateInput from "../../components/DateInput";
import FullLabelSelect from "../../components/FullLabelSelect";
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useRef, useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { Ban, Check, CheckCircle2, ChevronDown, CircleDashed, Clock, Lock, Plus } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, ReasonButton, Select } from "../../components/billing-ui";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { InlineError } from "../tax-control-center/shared";
import {
  AU_TERRITORIES, UK_NATIONS, callingCode, companyStatesFor, emailProblem, nextShortCode, possibleDuplicate, postcodeField, postcodeWarning, suggestedLegalName,
  withCallingCode,
} from "../../utils/addressHelp";
import { phoneInput, phoneProblem } from "../../utils/phone-rules";
import { numberCheck } from "../../utils/companyNumbers";
import TestNumberNote from "../../components/TestNumberNote";
import useCapabilities from "../../hooks/useCapabilities";
import { countryName, suggestedTimezone, timezoneOptions } from "../../utils/geo";
import CountryFlag from "../../components/CountryFlag";
import { actionsChanged } from "../../service/myActionsService";
import { onNewNotifications } from "../../service/notificationsLive";
import { flagVars } from "../../utils/countryTheme";
import AddressAssist, { Suggest } from "./AddressAssist";
import { LEGAL_FORM_OPTIONS, plainNameForm } from "./EntityScreens";
import { canPropose, describeError, isOrgAdmin, SectionTitle } from "./common";
import {
  askToOpenSetup, confirmSetupCustomers, createLegalEntity, getCountrySetup, listSetupCountries, listSetupTaxCodes, proposeSetupProducts,
  recordSetupRegistration, requestSetupSaleTypes, setEntityNumbering, updateLegalEntity,
} from "./governanceService";
import CountrySummary, { OtherCountries, doneText, waitingText } from "./CountrySummary";
import MigrationPanel from "./MigrationPanel";
import { BulkCodeBar, TickBox, useTicks, whyNotSend } from "./bulkTaxCodes";
import { HSN_SAC_MESSAGES, checkHsnSac } from "./indiaGst";
import { CHECK_DAY_WARNING, EFFECTIVE_DATE_HINT, effectiveDateLabel, looksLikeCheckDay } from "./registrationDate";
import { applyOldCountry } from "./smartHelpService";

/* UK Part D, D3 and D4: "Set up a country". One page: choose the country, the company, its VAT number, what it sells,
 * product tax codes, customer tax addresses, then the request to switch governed tax on. Every step calls the existing
 * services, so each request still waits for the people who must approve it. Nothing here approves or switches on. */

/** While somebody else has a step, the page looks again this often (item 329). */
const LIVE_MS = 20000;
// The inside of a step is always a white panel, so its text does not turn light in dark mode.
const STRONG = "text-slate-900";
const MUTED = "text-slate-600";
const CARD = "rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900";
const HEAD = "text-slate-900 dark:text-slate-100";

const STATUS = {
  ready: { word: "Ready", tone: "bg-emerald-100 text-emerald-900", Icon: Plus },
  preparing: { word: "Preparing", tone: "bg-amber-100 text-amber-900", Icon: Clock },
  not_available: { word: "Not available yet", tone: "bg-slate-100 text-slate-800", Icon: Ban },
};
const SALE_STATE = {
  not_requested: "Not requested", waiting: "Waiting for approval", approved: "Approved", rejected: "Rejected",
  withdrawn: "Withdrawn", replaced: "Replaced",
};
const NOT_KNOWN = { value: "", label: "Not known yet" };
const AU_STATES = [NOT_KNOWN, ...companyStatesFor("AU")];
// The region list of a company, and of a customer's address (which can be in one of Australia's external territories).
const REGIONS = { GB: ["UK region", [NOT_KNOWN, ...UK_NATIONS]], AU: ["State or territory", AU_STATES],
  IN: ["State or Union territory", [NOT_KNOWN, ...companyStatesFor("IN")]] };
const STATE_REQUIRED = ["AU", "IN"];
const postcodeLabel = (cc) => (cc === "IN" ? "PIN code" : "Postcode");
const CUSTOMER_REGIONS = { ...REGIONS, AU: [REGIONS.AU[0], [...AU_STATES, ...AU_TERRITORIES]] };
const today = () => new Date().toISOString().slice(0, 10);

function Chip({ status }) {
  const s = STATUS[status] || STATUS.not_available;
  return <span className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold ${s.tone}`}><s.Icon size={12} aria-hidden="true" />{s.word}</span>;
}

// Which step is open. The step to work on next opens by itself; any step can be opened or closed by its header.
const StepsContext = createContext({ active: 1, isOpen: () => true, toggle: () => {}, timeline: null, compact: false, canEdit: false });

const MARKER = {
  done: "bg-emerald-600 text-white",
  waiting: "bg-amber-500 text-white",
  active: "bg-blue-700 text-white",
  locked: "bg-slate-200 text-slate-500",
  todo: "bg-white text-slate-700 ring-1 ring-inset ring-slate-300",
};
const BADGE = {
  done: ["Done", "bg-emerald-50 text-emerald-800 ring-emerald-200"],
  waiting: ["Waiting for approval", "bg-amber-50 text-amber-900 ring-amber-200"],
  active: ["Next step", "bg-blue-50 text-blue-800 ring-blue-200"],
  locked: ["Not started", "bg-slate-50 text-slate-600 ring-slate-200"],
  todo: ["To do", "bg-slate-50 text-slate-700 ring-slate-200"],
};

function Step({ n, title, done, waiting, locked = false, summary, children, id }) {
  const { active, isOpen, toggle, timeline, compact, canEdit } = useContext(StepsContext);
  const now = timeline?.find((t) => t.n === n);               // item 329: what it needs, who has it and since when, from the server
  const state = done ? "done" : waiting || now?.state === "waiting" ? "waiting" : locked ? "locked" : n === active ? "active" : "todo";
  const open = isOpen(n);
  const bodyId = `${id}-s${n}-body`;
  const [word, badge] = BADGE[state];
  const line = state === "waiting" && now?.waits_for ? waitingText(now) : state === "done" ? (compact && now ? doneText(now) : summary) : now?.need || summary;
  const button = !open && !done && !compact && canEdit && now?.state === "todo" ? now.button : null;
  return (
    <section aria-labelledby={`${id}-s${n}`} data-testid={`setup-step-${n}`}
      className={compact ? "scroll-mt-20" : `scroll-mt-20 rounded-xl border bg-white shadow-sm transition-shadow dark:bg-slate-900 ${state === "active" ? "border-blue-300 shadow-md dark:border-blue-500" : "border-slate-200 dark:border-slate-700"}`}>
      <h3 id={`${id}-s${n}`} className="m-0">
        <button type="button" aria-expanded={open} aria-controls={bodyId} onClick={() => toggle(n)}
          className={`flex min-h-11 w-full items-center gap-3 rounded-xl px-4 text-left hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-blue-600 dark:hover:bg-slate-800 dark:focus-visible:ring-blue-300 ${compact ? "py-2" : "py-3"}`}>
          <span aria-hidden="true" className={`flex ${compact ? "h-6 w-6" : "h-8 w-8"} shrink-0 items-center justify-center rounded-full text-sm font-semibold ${MARKER[state]}`}>
            {state === "done" ? <Check size={16} /> : state === "waiting" ? <Clock size={16} /> : state === "locked" ? <Lock size={14} /> : n}
          </span>
          <span className="min-w-0 flex-1">
            <span className={`block text-sm font-semibold ${HEAD}`}><span className="sr-only">Step {n}: </span>{title}</span>
            {line && <span data-testid={`step-line-${n}`} className={`block text-xs ${state === "waiting" ? "break-words font-medium text-amber-900 dark:text-amber-200" : `${state === "done" ? "truncate" : "break-words"} font-normal text-slate-600 dark:text-slate-300`}`}>{line}</span>}
          </span>
          <span className={`hidden shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset sm:inline-flex ${badge}`}>{word}</span>
          <ChevronDown size={18} aria-hidden="true" className={`shrink-0 text-slate-400 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>
      </h3>
      {button && <div className="px-4 pb-3 sm:pl-[3.75rem]"><Button size="sm" className="min-h-11 w-full sm:min-h-0 sm:w-auto" onClick={() => toggle(n)}>{button}</Button></div>}
      <div id={bodyId} className={open ? "space-y-3 rounded-b-xl border-t border-slate-100 bg-white px-4 pb-4 pt-3 text-sm text-slate-900 sm:pl-[3.75rem]" : "hidden"}>
        {children}
      </div>
    </section>
  );
}

function Progress({ done, total }) {
  const pct = Math.round((done / total) * 100);
  return (
    <div className={`p-4 ${CARD}`} data-testid="setup-progress">
      <div className="flex items-center justify-between text-sm">
        <span className={`font-medium ${HEAD}`}>{done === total ? "Setup complete" : `${done} of ${total} steps complete`}</span>
        <span className="text-slate-600 dark:text-slate-300">{pct}%</span>
      </div>
      <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-100" role="progressbar" aria-label="Setup progress"
        aria-valuemin={0} aria-valuemax={total} aria-valuenow={done}>
        <div className="h-full rounded-full bg-emerald-600 transition-all" style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function Result({ items, label }) {
  if (!items?.length) return null;
  const word = { created: "Sent", exists: "Already done", refused: "Not possible", error: "Failed" };
  return (
    <ul className="space-y-1 text-sm" aria-label={`${label} results`}>
      {items.map((r, i) => (
        <li key={i} className={r.result === "error" || r.result === "refused" ? "text-red-800" : "text-emerald-900"}>
          {(r.label || r.name || label)}: {word[r.result] || r.result}{r.message ? `. ${r.message}` : ""}
          {(r.warnings || []).map((w) => <span key={w} className="block text-amber-900">{w}</span>)}
        </li>
      ))}
    </ul>
  );
}

/** Where the page opens: ?country=&entity= from a link, else what the server says was worked on last. */
function startAt(r, params) {
  const linked = (params.get("country") || "").toUpperCase();
  const known = (r.items || []).find((c) => c.country === linked && c.status !== "not_available");
  if (known) return { country: linked, seller_entity_id: params.get("entity") };
  return linked ? null : r.resume;
}

/** The countries that can be set up, side by side, with where each one is; and the way to start another (item 203). */
function CountrySwitcher({ countries, country, open, onChoose, onAnother }) {
  const shown = countries.filter((c) => c.status !== "not_available");
  // the open country counts the company on the screen, so its number always matches the progress bar below
  const at = (c) => (c.country === country && open ? open : c.progress);
  const word = (c) => (at(c)?.finished ? "Complete" : at(c) ? `In progress ${at(c).done}/${at(c).total}`
    : c.status === "ready" ? "Ready to set up" : "Preparing");
  return (
    <nav aria-label="Countries" data-testid="country-switcher" className="flex flex-wrap items-center gap-2">
      {shown.map((c) => {
        const on = c.country === country;
        const done = Boolean(at(c)?.finished);
        const Icon = done ? CheckCircle2 : at(c) ? CircleDashed : c.status === "ready" ? Plus : Clock;
        return (
          <button key={c.country} type="button" aria-current={on ? "true" : undefined} data-selected={on || undefined} onClick={() => onChoose(c)} style={flagVars(c.country)}
            className={`flag-accent inline-flex min-h-11 items-center gap-2 rounded-full border bg-white px-3 text-sm text-slate-900 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 dark:bg-slate-900 dark:text-slate-100 dark:focus-visible:ring-blue-300 sm:min-h-9 ${
              on ? "border-slate-500 font-semibold dark:border-slate-400" : "border-slate-300 dark:border-slate-600"}`}>
            <CountryFlag code={c.country} name={c.name} />
            <span>{c.name}</span>
            <span className="inline-flex items-center gap-1 text-xs font-normal text-slate-700 dark:text-slate-200">·<Icon size={13} aria-hidden="true" className={done ? "text-emerald-700 dark:text-emerald-400" : undefined} /> {word(c)}</span>
            {on ? <Check size={14} aria-hidden="true" data-testid="chosen" /> : null}
          </button>
        );
      })}
      <button type="button" onClick={onAnother} className="inline-flex min-h-11 items-center gap-1 rounded-full px-3 text-sm font-semibold text-blue-800 underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-9">
        <Plus size={14} aria-hidden="true" /> Set up another country
      </button>
    </nav>
  );
}

/** Only what is still needed, each with its button and who it waits for (item 218). The server works it out. */
function WhatsLeft({ left, onGo }) {
  if (!left) return null;
  return (
    <section aria-labelledby="whats-left" data-testid="whats-left" className={`p-4 ${CARD}`}>
      <h3 id="whats-left" className={`text-sm font-semibold ${HEAD}`}>{left.length ? `What's left (${left.length})` : "Nothing left to do"}</h3>
      {left.length === 0 ? <p className={`mt-1 text-sm ${MUTED}`}>This company is set up. Open any step to look at it.</p> : (
        <ul className="mt-2 divide-y divide-slate-100 dark:divide-slate-700">
          {left.map((x) => (
            <li key={x.key} data-testid={`left-${x.key}`} className="flex flex-col gap-2 py-2 text-sm sm:flex-row sm:items-center sm:justify-between">
              <span className="min-w-0">
                <span className={`block break-words ${HEAD}`}>{x.label}</span>
                {x.waits_for ? <span className="block text-xs font-medium text-amber-900 dark:text-amber-200">Waiting for: {x.waits_for}</span>
                  : <span className="block text-xs text-slate-600 dark:text-slate-300">You can do this now · step {x.step}</span>}
                {x.advice ? <span className="block text-xs text-slate-700 dark:text-slate-200">{x.advice}</span> : null}
              </span>
              {x.waits_for ? null : <Button size="sm" variant="primary" className="min-h-11 shrink-0 sm:min-h-0" onClick={() => onGo(x.step)}>{x.button}</Button>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const progressText = (p) => (p.finished ? "Set up" : `In progress: ${p.done} of ${p.total} steps`);

export function CountrySetupScreen({ user }) {
  const id = useId();
  const editable = canPropose(user?.role);
  const admin = isOrgAdmin(user?.role);
  const [params] = useSearchParams();
  const { key: visit } = useLocation();                       // a link to another step, from the panel on this same page
  const [linkedStep, setLinkedStep] = useState(null);
  const [countries, setCountries] = useState(null);
  const [country, setCountry] = useState("");
  const [entityId, setEntityId] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    listSetupCountries().then((r) => {
      setCountries(r.items || []);
      setOthers(r.others || null);
      // Item 73: open where the person left off: the company in the link, or else the one last worked on.
      const at = startAt(r, params);
      if (at) { setCountry(at.country); setEntityId(String(at.seller_entity_id || "")); }
      const step = Number(params.get("step"));
      if (at && step >= 1 && step <= 7) { setOpened({ [step]: true }); setLinkedStep(step); }
      // Item 203: nothing left in this country, so the list to pick the next one is open.
      else if (at && (r.items || []).find((c) => c.country === at.country)?.progress?.finished && !r.others) setOpened({ 1: true });
    }).catch((e) => setError(describeError(e, "Countries could not be loaded.")));
  }, [visit]);   // eslint-disable-line react-hooks/exhaustive-deps
  const shownFor = useRef("");                                // an answer for a country or company that was left is dropped
  shownFor.current = `${country}:${entityId}`;
  const load = useCallback(() => {
    if (!country) { setData(null); return; }
    const mine = `${country}:${entityId}`;
    getCountrySetup(country, entityId || undefined).then((d) => { if (shownFor.current === mine) setData(d); })
      .catch((e) => { if (shownFor.current === mine) setError(describeError(e, "The setup could not be loaded.")); });
  }, [country, entityId]);
  useEffect(() => { load(); }, [load, reload]);
  const refresh = () => { setReload((n) => n + 1); actionsChanged(); };
  // Item 329: while a step waits for somebody else the page looks again by itself, and at once when a notification arrives.
  const [news, setNews] = useState("");
  const latest = useRef(null);
  latest.current = data;
  const waiting = Boolean(data?.left?.some((x) => x.waits_for));
  useEffect(() => {
    if (!waiting) return undefined;
    const mine = `${country}:${entityId}`;
    const look = async () => {
      if (document.hidden) return;
      let next;
      try { next = await getCountrySetup(country, entityId || undefined); } catch { return; }      // the next look tries again
      const before = latest.current;
      if (shownFor.current !== mine || JSON.stringify(next) === JSON.stringify(before)) return;
      const doneNow = (next.summary?.timeline || []).filter((t) => t.state === "done" && before?.summary?.timeline?.find((b) => b.n === t.n)?.state !== "done");
      setData(next);
      if (doneNow.length) { setNews(`${doneNow.map((t) => t.label).join(", ")}: done.`); actionsChanged(); }
    };
    const timer = setInterval(look, LIVE_MS);
    const off = onNewNotifications(look);
    document.addEventListener("visibilitychange", look);
    return () => { clearInterval(timer); off(); document.removeEventListener("visibilitychange", look); };
  }, [waiting, country, entityId]);
  const choose = (c) => { setCountry(c.country); setEntityId(String(c.progress?.seller_entity_id || "")); setOpened({}); setError(null); setPicking(false); };
  const root = useRef(null);
  const goTo = (n) => {
    setOpened((o) => ({ ...o, [n]: true }));
    requestAnimationFrame(() => {
      const el = root.current?.querySelector(`[data-testid="setup-step-${n}"]`);
      el?.scrollIntoView?.({ block: "start", behavior: "smooth" });
      el?.querySelector("button")?.focus?.({ preventScroll: true });
    });
  };

  // a link to a step also scrolls to it, once the company it names is on the screen
  useEffect(() => {
    if (!linkedStep || !data || String(data.company?.id || "") !== entityId) return;
    goTo(linkedStep);
    setLinkedStep(null);
  }, [data, entityId, linkedStep]);   // eslint-disable-line react-hooks/exhaustive-deps

  const chosen = countries?.find((c) => c.country === country);
  const steps = data?.steps;
  const companies = (data?.companies || []).filter((c) => (c.country_code || "").toUpperCase() === country);

  // Done, or sent and waiting: the next step is the first one that is neither.
  const settled = [
    !!chosen && chosen.status !== "not_available",
    !!steps?.company?.done,
    !!steps?.registration?.done || !!steps?.registration?.record,
    !!steps?.sale_types?.done || !!steps?.sale_types?.items?.some((x) => x.state === "waiting"),
    !!steps?.products?.done,
    !!steps?.customers?.done,
    !!steps?.review?.done,
  ];
  const doneCount = [
    settled[0], !!steps?.company?.done, !!steps?.registration?.done, !!steps?.sale_types?.done,
    !!steps?.products?.done, !!steps?.customers?.done, !!steps?.review?.done,
  ].filter(Boolean).length;
  const active = settled.findIndex((x) => !x) + 1 || 7;
  const [opened, setOpened] = useState({});
  // Item 329: once automatic tax is on, the summary is the page and the steps fold into a timeline.
  const summary = data?.summary?.automatic || data?.summary?.complete ? data.summary : null;
  const isOpen = (n) => opened[n] ?? (!summary && n === active);
  const toggle = (n) => setOpened((o) => ({ ...o, [n]: !isOpen(n) }));
  const [others, setOthers] = useState(null);
  const [picking, setPicking] = useState(false);
  const another = () => {
    if (!others) { goTo(1); return; }
    setPicking(true);
    requestAnimationFrame(() => {
      const el = root.current?.querySelector('[data-testid="other-countries"]');
      el?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
      el?.focus?.({ preventScroll: true });
    });
  };

  return (
    <StepsContext.Provider value={{ active, isOpen, toggle, timeline: data?.summary?.timeline, compact: Boolean(summary), canEdit: editable }}>
    <div ref={root} className="mx-auto max-w-4xl space-y-4" data-testid="country-setup">
      <SectionTitle id={`${id}-title`} title="Set up a country">
        Set up a company once, and every invoice gets the right tax automatically. Nothing changes for your invoices until
        the final step is approved.
      </SectionTitle>
      {countries?.length > 0 && <CountrySwitcher countries={countries} country={country} open={data?.company ? { done: doneCount, total: 7, finished: doneCount === 7 } : null} onChoose={choose} onAnother={another} />}
      <p role="status" data-testid="setup-news" className="sr-only">{news}</p>
      {picking && !summary && others && <OtherCountries items={others} onChoose={choose} />}
      {summary ? <CountrySummary data={data} canEdit={editable} isAdmin={admin} onGo={goTo} onDone={refresh} /> : (
        <>
          {country && <Progress done={doneCount} total={7} />}
          {steps && <WhatsLeft left={data.left} onGo={goTo} />}
        </>
      )}
      {!editable && (
        <p role="note" className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
          You can see this setup. Only an organization admin or a billing admin can change it.
        </p>
      )}
      <InlineError message={error} />

      <div className={summary ? `divide-y divide-slate-100 dark:divide-slate-700 ${CARD}` : "space-y-4"} data-testid="setup-steps">
      {summary && <h3 className={`px-4 py-3 text-sm font-semibold ${HEAD}`}>The 7 setup steps</h3>}
      <Step n={1} id={id} title="Choose the country" done={!!chosen && chosen.status !== "not_available"}
        summary={chosen ? `${chosen.name} · ${(STATUS[chosen.status] || STATUS.not_available).word}` : "Where the company is registered for tax"}>
        {!countries ? <p role="status">Loading countries…</p> : (
          <fieldset>
            <legend className="sr-only">Country</legend>
            <ul className="grid gap-2 sm:grid-cols-2">
              {countries.map((c) => {
                const off = c.status === "not_available";
                return (
                  <li key={c.country}>
                    <label style={flagVars(c.country)} data-off={off || undefined} data-selected={country === c.country || undefined}
                      className={`flag-accent flex min-h-12 items-center justify-between gap-2 rounded-lg border bg-white p-3 focus-within:ring-2 focus-within:ring-blue-600 ${country === c.country ? "border-slate-500" : "border-slate-200"} ${off ? "cursor-not-allowed" : "cursor-pointer"}`}>
                      <span className="flex items-center gap-2">
                        <input type="radio" name={`${id}-country`} value={c.country} checked={country === c.country} disabled={off}
                          onChange={() => choose(c)} />
                        <CountryFlag code={c.country} name={c.name} />
                        <span className={`font-medium ${off ? "text-slate-600" : STRONG}`}>{c.name}
                          {c.progress && <span className="block text-xs font-normal text-slate-600">{progressText(c.progress)} · {c.progress.company}</span>}
                        </span>
                      </span>
                      <Chip status={c.status} />
                    </label>
                  </li>
                );
              })}
            </ul>
          </fieldset>
        )}
        {chosen && chosen.status !== "ready" && chosen.missing?.length > 0 && (
          <div role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950">
            <p className="font-semibold">{chosen.status === "preparing" ? "Zoiko is still preparing this country." : "Not available yet."}</p>
            <ul className="mt-1 list-disc pl-5">{chosen.missing.map((m) => <li key={m}>{m}</li>)}</ul>
            {chosen.status === "preparing" && <p className="mt-1">You can complete your steps now. Tax is not worked out until Zoiko finishes.</p>}
          </div>
        )}
      </Step>

      {data?.config && (
        <>
          <CompanyStep id={id} data={data} companies={companies} entityId={entityId} setEntityId={setEntityId}
            editable={admin} country={country} onDone={(newId) => { setEntityId(String(newId)); refresh(); }} />
          {steps && (
            <>
              <RegistrationStep id={id} data={data} country={country} entityId={entityId} editable={admin} onDone={refresh} />
              <SaleTypesStep id={id} data={data} country={country} entityId={entityId} editable={admin} onDone={refresh} />
              <ProductsStep key={`p-${entityId}`} id={id} step={steps.products} currency={data.config.currency} needsSac={!!data.config.needs_sac} entityId={entityId} tax={`${data.config.name === "United Kingdom" ? "UK" : data.config.name} ${data.config.tax_label || "tax"}`} editable={editable} onDone={refresh} />
              <CustomersStep key={`c-${entityId}`} id={id} step={steps.customers} tax={`${data.config.name === "United Kingdom" ? "UK" : data.config.name} ${data.config.tax_label || "tax"}`} country={country} config={data.config} entityId={entityId} towns={data.known_towns} editable={editable} onDone={refresh} />
              <ReviewStep id={id} data={data} user={user} editable={admin} onDone={refresh} />
            </>
          )}
        </>
      )}
      </div>
      {summary && others && <OtherCountries items={others} onChoose={choose} />}
    </div>
    </StepsContext.Provider>
  );
}

const EMPTY_COMPANY = { legal_name: "", legal_form: "", entity_code: "", address_line1: "", city: "", subdivision_code: "", postal_code: "", timezone: "", contact_email: "", contact_phone: "" };

function CompanyStep({ id, data, companies, entityId, setEntityId, editable, country, onDone }) {
  const [adding, setAdding] = useState(false);
  const [checking, setChecking] = useState(false);
  const [form, setForm] = useState(EMPTY_COMPANY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const company = data.company;
  const name = data.config.name;
  const inName = data.config.in_name || `the ${name}`;
  const needsState = STATE_REQUIRED.includes(country);
  const all = data.companies || [];
  const codes = all.map((c) => c.entity_code).filter(Boolean);
  const listed = all.find((c) => c.id === company?.id);        // the list has the code and whether it issued invoices
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const start = () => { setForm({ ...EMPTY_COMPANY, entity_code: nextShortCode(country, codes), timezone: suggestedTimezone(country, "") }); setError(null); setChecking(false); setAdding(true); };
  const save = async () => {
    setBusy(true); setError(null);
    try {
      const row = await createLegalEntity({ ...Object.fromEntries(Object.entries(form).filter(([, v]) => v !== "")), country_code: country });
      setAdding(false); setChecking(false); onDone(row.id);
    } catch (e) { setError(describeError(e, "The company could not be added.")); setChecking(false); }
    finally { setBusy(false); }
  };
  const codeTaken = codes.some((c) => c.toUpperCase() === form.entity_code.trim().toUpperCase());
  const twin = possibleDuplicate(form.legal_name, all);
  const fullName = plainNameForm(form.legal_form) ? null : suggestedLegalName(form.legal_name, country);
  const prefixed = withCallingCode(form.contact_phone, country);
  const emailBad = emailProblem(form.contact_email);
  const phoneBad = phoneProblem(form.contact_phone, { country: name });
  const input = (k, label, { required = true, note, ...rest } = {}) => (
    <Field key={k} label={label} htmlFor={`${id}-${k}`} required={required}>
      <input id={`${id}-${k}`} className={FORM_CONTROL_CLASS} required={required} {...(k === "postal_code" ? postcodeField(form[k], country, (v) => set({ [k]: v })) : { value: form[k], onChange: (e) => set({ [k]: e.target.value }) })} {...rest} />
      {note}
    </Field>
  );
  const stateLabel = companyStatesFor(country).find((x) => x.value === form.subdivision_code)?.label;
  const summary = [["Legal name", form.legal_name], ["Legal form", form.legal_form && LEGAL_FORM_OPTIONS.find((o) => o.value === form.legal_form)?.label], ["Short code", form.entity_code], ["Street address", form.address_line1], ["Town or city", form.city],
    [REGIONS[country]?.[0] || "State", stateLabel], [postcodeLabel(country), form.postal_code], ["Country", name], ["Timezone", form.timezone], ["Contact email", form.contact_email], ["Contact phone", form.contact_phone]];
  return (
    <Step n={2} id={id} title="Company" done={!!data.steps?.company?.done}
      summary={company?.name || company?.legal_name || "The company that issues the invoices"}>
      <p className={MUTED}>The company that issues your invoices in {inName}.</p>
      {data.config.company_note && <p role="note" data-testid="company-note" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm text-amber-950">{data.config.company_note}</p>}
      {companies.length > 0 ? (
        <Field label="Company" htmlFor={`${id}-entity`}>
          <Select id={`${id}-entity`} value={entityId} onChange={setEntityId} placeholder="Choose a company"
            options={companies.map((c) => ({ value: c.id, label: `${c.name} · ${name}` }))} />
        </Field>
      ) : <p>You have no company in {inName} yet.</p>}
      {editable && listed && AUTOMATIC_CODE.test(listed.entity_code || "") && !listed.has_issued_invoices && (
        <CodeSuggestion code={listed.entity_code} next={nextShortCode(country, codes)} entityId={company.id} onDone={() => onDone(company.id)} />
      )}
      {company?.missing_fields?.length > 0 && (
        <CompleteCompany id={id} company={company} editable={editable} onDone={() => onDone(company.id)} />
      )}
      {editable && !adding && <Button variant="secondary" onClick={start}>Add a company in {inName}</Button>}
      {adding && !checking && (
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); setError(null); if (codeTaken) { setError(`Short code ${form.entity_code} is already used. Choose another one.`); return; } setChecking(true); }} aria-label="New company">
          {input("legal_name", "Legal name", { note: <>
            {twin && <Suggest warn>You already have {twin.legal_name || twin.name}. Add a second one only if it is another company.</Suggest>}
            {fullName && <Suggest action={`Use "${fullName}"`} onClick={() => set({ legal_name: fullName })}>Type the name as registered.</Suggest>}
          </> })}
          <Field label="Legal form" htmlFor={`${id}-legal_form`}>
            <Select id={`${id}-legal_form`} value={form.legal_form} onChange={(legal_form) => set({ legal_form })} placeholder="" options={LEGAL_FORM_OPTIONS} />
          </Field>
          {input("entity_code", `Short code (for example ${country === "GB" ? "UK1" : `${country}1`})`, { "aria-invalid": codeTaken || undefined,
            note: codeTaken ? <Suggest warn action={`Use ${nextShortCode(country, codes)}`} onClick={() => set({ entity_code: nextShortCode(country, codes) })}>This short code is already used.</Suggest>
              : <Suggest>Suggested. It is part of your invoice numbers; you can change it.</Suggest> })}
          {input("address_line1", "Street address", { autoComplete: "off" })}
          {input("city", "Town or city", { autoComplete: "off" })}
          {REGIONS[country] && (
            <Field label={REGIONS[country][0] + (needsState ? "" : " (optional)")} htmlFor={`${id}-subdivision`} required={needsState}>
              <FullLabelSelect id={`${id}-subdivision`} className={FORM_CONTROL_CLASS} required={needsState} value={form.subdivision_code}
                onChange={(e) => {
                  const state = e.target.value;
                  const own = form.timezone && form.timezone !== suggestedTimezone(country, form.subdivision_code);
                  set({ subdivision_code: state, ...(own ? {} : { timezone: suggestedTimezone(country, state) }) });
                }}>
                {REGIONS[country][1].map((r) => <option key={r.value} value={r.value}>{r.value ? r.label : needsState ? `Choose a ${REGIONS[country][0].replace("State", "state")}` : r.label}</option>)}
              </FullLabelSelect>
            </Field>
          )}
          {input("postal_code", postcodeLabel(country), { autoComplete: "off" })}
          <AddressAssist company className="sm:col-span-2" towns={data.known_towns}
            address={{ line1: form.address_line1, city: form.city, subdivision_code: form.subdivision_code, postal_code: form.postal_code, country_code: country }}
            onApply={({ line1, country_code: _cc, ...patch }) => set(line1 === undefined ? patch : { address_line1: line1, ...patch })} />
          <Field label="Timezone" htmlFor={`${id}-timezone`}>
            <Select id={`${id}-timezone`} value={form.timezone} onChange={(timezone) => set({ timezone })} placeholder="Choose a timezone" options={timezoneOptions(country)} />
            {form.timezone && form.timezone === suggestedTimezone(country, form.subdivision_code)
              ? <Suggest>Suggested from the {country === "AU" ? "state" : "country"}. It decides the date of an invoice; you can change it.</Suggest>
              : !form.timezone ? <Suggest>{country === "AU" ? "Choose the state and it is suggested here." : "It decides the date of an invoice."}</Suggest> : null}
          </Field>
          {input("contact_email", "Contact email (optional)", { required: false, type: "email", "aria-invalid": emailBad ? true : undefined, note: emailBad ? <Suggest warn>{emailBad}</Suggest> : null })}
          <Field label="Contact phone (optional)" htmlFor={`${id}-contact_phone`}>
            <input id={`${id}-contact_phone`} className={FORM_CONTROL_CLASS} type="tel" value={form.contact_phone} placeholder={callingCode(country)}
              aria-invalid={phoneBad ? true : undefined} onChange={phoneInput((e) => set({ contact_phone: e.target.value }))} />
            {phoneBad ? <Suggest warn>{phoneBad}</Suggest> : null}
            {prefixed && !phoneBad ? <Suggest action={`Use ${prefixed}`} onClick={() => set({ contact_phone: prefixed })}>Add the country code.</Suggest> : null}
          </Field>
          <div className="flex items-end gap-2 sm:col-span-2">
            <Button type="submit" variant="primary">Check and add</Button>
            <Button onClick={() => setAdding(false)}>Cancel</Button>
          </div>
          <div className="sm:col-span-2"><InlineError message={error} /></div>
        </form>
      )}
      {adding && checking && (
        <div role="group" aria-label="Check the new company" data-testid="company-summary" className="space-y-3 rounded-lg border border-blue-200 bg-blue-50/50 p-3">
          <p className={`font-semibold ${STRONG}`}>Check the details. They are printed on every invoice of this company.</p>
          <dl className="grid gap-x-4 gap-y-1 sm:grid-cols-[10rem_1fr]">
            {summary.filter(([, v]) => v).map(([k, v]) => <div key={k} className="contents"><dt className="text-slate-600">{k}</dt><dd className="mb-1 break-words font-medium text-slate-900 sm:mb-0">{v}</dd></div>)}
          </dl>
          {twin && <p className="text-amber-900">You already have {twin.legal_name || twin.name}.</p>}
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" loading={busy} onClick={save}>Add company</Button>
            <Button disabled={busy} onClick={() => setChecking(false)}>Change something</Button>
          </div>
          <InlineError message={error} />
        </div>
      )}
    </Step>
  );
}

// Item 318: the code of the company every new organization starts with.
const AUTOMATIC_CODE = /^PRIMARY\d*$/i;

/** One click, and only before the first invoice: the server refuses a change after that. */
function CodeSuggestion({ code, next, entityId, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const use = async () => {
    setBusy(true); setError(null);
    try { await updateLegalEntity(entityId, { entity_code: next }); onDone(); }
    catch (e) { setError(describeError(e, "The short code could not be changed.")); }
    finally { setBusy(false); }
  };
  return (
    <div data-testid="code-suggestion">
      <Suggest action={busy ? "Saving…" : `Use ${next}`} onClick={busy ? undefined : use}>The short code of this company is {code}. It is part of your invoice numbers, and it can't change after the first invoice.</Suggest>
      <InlineError message={error} />
    </div>
  );
}

function RegistrationStep({ id, data, country, entityId, editable, onDone }) {
  const [number, setNumber] = useState("");
  const { testOrganization } = useCapabilities();
  const check = numberCheck({ value: number, country, testOrganization });          // item 381: said while typing
  const [from, setFrom] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const step = data.steps.registration;
  const rec = step.record;
  const cfg = data.config;
  const blocked = !data.steps.company.done;
  const refused = step.refused;
  // D-UKD-13: recorded, but the company record (which invoices print) has no number: ask for the same number again.
  const notPrinted = !!rec && rec.state === "recorded" && step.printed_on_invoices === false;
  const save = async () => {
    setBusy(true); setError(null);
    try { await recordSetupRegistration(country, { seller_entity_id: Number(entityId), registration_number: number, valid_from: from || rec?.valid_from }); setNumber(""); onDone(); }
    catch (e) { setError(describeError(e, "The number could not be saved.")); }
    finally { setBusy(false); }
  };
  const form = (
    <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save(); }} aria-label={cfg.number_label}>
      <Field label={cfg.number_label} htmlFor={`${id}-vrn`} required hint={cfg.number_hint} error={check.problem}>
        <input id={`${id}-vrn`} className={FORM_CONTROL_CLASS} required value={number} autoComplete="off"
          aria-invalid={check.problem ? true : undefined} onChange={(e) => setNumber(e.target.value)} />
        <TestNumberNote check={check} />
      </Field>
      {!rec && (
        <Field label={effectiveDateLabel(country)} htmlFor={`${id}-vfrom`} required hint={EFFECTIVE_DATE_HINT}>
          <DateInput id={`${id}-vfrom`} className={FORM_CONTROL_CLASS} required value={from} max={today()} onChange={(e) => setFrom(e.target.value)} />
          {looksLikeCheckDay(from) && <p role="status" className="mt-1 text-xs font-medium text-amber-900">{CHECK_DAY_WARNING}</p>}
        </Field>
      )}
      <div className="sm:col-span-2"><Button type="submit" variant="primary" loading={busy} disabled={Boolean(check.problem)}>{rec ? "Confirm number" : "Save number"}</Button></div>
      <div className="sm:col-span-2"><InlineError message={error} /></div>
    </form>
  );
  return (
    <Step n={3} id={id} title={cfg.number_label} done={step.done} waiting={rec?.state === "waiting"} locked={blocked}
      summary={rec ? `${rec.number}${rec.waiting_for ? " · waiting for approval" : ""}` : blocked ? "Complete step 2 first" : "Add your registration number"}>
      {blocked ? <p className={MUTED}>Complete step 2 first.</p> : rec ? (
        <div className="space-y-2">
          <p>Recorded: <span className="font-mono">{rec.number}</span>, from {formatDisplayDate(rec.valid_from, country)}.</p>
          {rec.waiting_for && <p className="text-amber-900">Waiting for: {rec.waiting_for}.</p>}
          {!step.checker_on && <p className={MUTED}>Not checked with {cfg.checker}: the number's format was checked, but {cfg.checker} was not asked.</p>}
          {notPrinted && (
            <>
              <p role="status" className="text-amber-900" data-testid="confirm-number">
                This number is not on the company record yet, so invoices would not show it. Enter the full number once to confirm it.
              </p>
              {editable && form}
            </>
          )}
        </div>
      ) : editable ? (
        <div className="space-y-3">
          {refused && <p role="status" className="text-red-800">{refused.number} was not approved{refused.reason ? `: ${refused.reason}` : ""}. Enter the number again.</p>}
          <p className={MUTED}>Your Finance Approver checks it before it is used.</p>
          {form}
        </div>
      ) : <p className={MUTED}>No number recorded yet. An organization admin adds it.</p>}
    </Step>
  );
}

function saleSummary(items) {
  const approved = items.filter((s) => s.state === "approved").length;
  const waiting = items.filter((s) => s.state === "waiting").length;
  if (!approved && !waiting) return "Choose what you sell";
  return [approved && `${approved} approved`, waiting && `${waiting} waiting`].filter(Boolean).join(" · ");
}

function SaleTypesStep({ id, data, country, entityId, editable, onDone }) {
  const step = data.steps.sale_types;
  const [picked, setPicked] = useState([]);
  const [from, setFrom] = useState(today());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [results, setResults] = useState(null);
  const blocked = !data.steps.registration.record;
  const open = step.items.filter((s) => ["not_requested", "rejected", "withdrawn", "replaced"].includes(s.state));
  const send = async () => {
    setBusy(true); setError(null);
    try {
      const r = await requestSetupSaleTypes(country, { seller_entity_id: Number(entityId), sale_types: picked, effective_from: from });
      setResults(r.items); setPicked([]); onDone();
    } catch (e) { setError(describeError(e, "The request could not be sent.")); }
    finally { setBusy(false); }
  };
  const waiting = step.items.some((s) => s.state === "waiting");
  return (
    <Step n={4} id={id} title="What you sell" done={step.done} waiting={!step.done && waiting} locked={blocked}
      summary={blocked ? "Complete step 3 first" : saleSummary(step.items)}>
      {blocked ? <p className={MUTED}>Complete step 3 first.</p> : (
        <>
          <p className={MUTED}>Tick what you sell and send it for approval. Zoiko&apos;s Tenant Tax Approver decides each one. Goods are not covered yet.</p>
          {data.config.sales_note && <p role="note" data-testid="sales-note" className="text-sm text-amber-900">{data.config.sales_note}</p>}
          <ul className="space-y-2">
            {step.items.map((s) => {
              const can = editable && open.includes(s);
              return (
                <li key={s.key} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 p-3">
                  <label className="flex items-center gap-2">
                    <input type="checkbox" disabled={!can} checked={["approved", "waiting"].includes(s.state) || picked.includes(s.key)}
                      onChange={(e) => setPicked((p) => e.target.checked ? [...p, s.key] : p.filter((k) => k !== s.key))} />
                    <span>{s.label}</span>
                  </label>
                  <span className="text-xs font-semibold">
                    {s.waiting_for ? `Waiting for: ${s.waiting_for}` : SALE_STATE[s.state] || s.state}
                    {s.advice ? <span className="block font-normal text-slate-700">{s.advice}</span> : null}
                    {s.state === "rejected" && s.reason ? <span className="block font-normal text-red-800">Reason: {s.reason}</span> : null}
                  </span>
                </li>
              );
            })}
          </ul>
          {editable && open.length > 0 && (
            <div className="flex flex-wrap items-end gap-3">
              <Field label="Start date" htmlFor={`${id}-afrom`} hint="Tax is worked out for invoices with a tax date on or after this date.">
                <DateInput compact id={`${id}-afrom`} className={FORM_CONTROL_CLASS} value={from} onChange={(e) => setFrom(e.target.value)} />
              </Field>
              <ReasonButton onClick={send} loading={busy} reason={picked.length === 0 ? "Tick a new sale type to send it for approval." : !from ? "Choose a start date first." : null}>Send for approval</ReasonButton>
            </div>
          )}
          <InlineError message={error} />
          <Result items={results} label="Sale type" />
        </>
      )}
    </Step>
  );
}

/** Products or customers this company does not bill (28 Dec 2026, item 58): out of its count, shown on request, and never said
 * to be another company's when nobody has billed them yet. */
function OthersToggle({ noun, step, open, onToggle, tax }) {
  const others = step.others;
  if (!others?.total) return null;
  const list = others.items || [];
  const unbilled = list.some((i) => i.billed_by === "none");
  const billedElsewhere = list.some((i) => i.billed_by === "other") || others.missing === 0;
  return (
    <div className="space-y-2" data-testid={`other-${noun}`}>
      <button type="button" onClick={onToggle} aria-expanded={open}
        className="text-left text-sm font-semibold text-blue-800 underline underline-offset-2">
        {open ? `Show only this company's ${noun}` : `Show all organization ${noun}`} ({others.total} other{others.missing ? `, ${others.missing} not finished` : ""})
      </button>
      {open && billedElsewhere && <p role="note" className={MUTED}>These are billed by other companies and aren&apos;t affected by {tax}.</p>}
      {open && unbilled && <p role="note" className={MUTED}>Not billed by any company yet: finish the ones this company will bill.</p>}
    </div>
  );
}
const BILLED_BY = { other: "Billed by another company", none: "Not billed yet" };
const rowsOf = (step, all) => (all ? [...step.items, ...(step.others?.items || [])] : step.items);

function ProductsStep({ id, step, tax, currency, needsSac, entityId, editable, onDone }) {
  const [all, setAll] = useState(false);
  // Item 217: this company's own products first, then the ones in its currency nobody sells yet; the rest on request.
  const likely = (step.others?.items || []).filter((i) => i.billed_by === "none" && currency && i.currency === currency);
  const usual = [...step.items, ...likely];
  const rows = all ? rowsOf(step, true) : usual;
  const [codes, setCodes] = useState([]);
  const [choice, setChoice] = useState({});
  const [sacs, setSacs] = useState({});                      // India: the service code of each product
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { listSetupTaxCodes().then((r) => setCodes(r.items || [])).catch(() => setCodes([])); }, []);
  const missing = rows.filter((i) => i.state === "missing");
  // Item 217: a suggestion is shown beside the list and counts only once the person takes it.
  const suggested = missing.filter((i) => i.suggested_code && !choice[i.product_id]);
  const take = (list) => setChoice((c) => ({ ...c, ...Object.fromEntries(list.map((i) => [i.product_id, String(i.suggested_code.tax_code_id)])) }));
  // A product that has an approved tax code and only lacks its service code keeps that tax code.
  const chosen = (i) => choice[i.product_id] || (i.current_tax_code_id ? String(i.current_tax_code_id) : "");
  const sac = (i) => (sacs[i.product_id] || "").trim();
  const isService = (i) => codes.find((c) => String(c.tax_code_id) === chosen(i))?.supply_category !== "GOODS";
  const sacBad = (i) => needsSac && sac(i) && checkHsnSac(sac(i), isService(i));
  const isReady = (i) => Boolean(chosen(i) && (!needsSac || (sac(i) && !sacBad(i))));
  // Item 388: the ticked products are sent, or else every one listed here. One that was opened with "Show all" goes along only with a code.
  const { ticked, isTicked, tick, tickAll } = useTicks(missing);
  const toSend = ticked.length ? ticked : missing.filter((i) => chosen(i) || usual.some((u) => u.product_id === i.product_id));
  const coded = toSend.filter(isReady).length;
  const send = async () => {
    setBusy(true); setError(null);
    const items = toSend.map((i) => ({ product_id: i.product_id, tax_code_id: Number(chosen(i)), ...(needsSac ? { hsn_sac_code: sac(i) } : {}) }));
    try {
      const r = await proposeSetupProducts(items, entityId);
      const name = Object.fromEntries(rows.map((i) => [i.product_id, i.name]));
      setResults(r.items.map((x) => ({ ...x, name: name[x.product_id] })));
      const done = new Set(r.items.filter((x) => x.result !== "error").map((x) => String(x.product_id)));      // one that failed keeps what was chosen
      const keep = (all_) => Object.fromEntries(Object.entries(all_).filter(([k]) => !done.has(k)));
      setChoice(keep); setSacs(keep); tickAll(false); onDone();
    } catch (e) { setError(describeError(e, "The tax codes could not be sent.")); }
    finally { setBusy(false); }
  };
  const picking = editable && missing.length > 1;
  const sentNow = (results || []).filter((r) => r.result === "created").length;
  const sent = step.items.filter((i) => i.state === "waiting").length, need = Math.max(step.missing - sent, 0);
  return (
    <Step n={5} id={id} title="Products" done={step.done} waiting={!step.done && step.missing > 0 && !step.items.some((i) => i.state === "missing")}
      summary={step.total === 0 ? "This company has not billed a product yet" : `Products this company sells: ${need} ${need === 1 ? "needs" : "need"} a tax code${sent ? `, ${sent} waiting for approval` : ""}`}>
      <p className={MUTED}>{step.total === 0 ? (likely.length ? `This company has not billed a product yet. These are priced in ${currency}, so it probably sells them. Choose a tax code for the ones it will sell.` : "This company has not billed a product yet. Open all products to give the ones it will sell a tax code.") :
        step.missing === 0 ? `Every product this company sells has an approved tax code (${step.total}).` :
        `Products this company sells: ${need} of ${step.total} ${need === 1 ? "needs" : "need"} a tax code${sent ? `, and ${sent} ${sent === 1 ? "is" : "are"} waiting for approval` : ""}. ${need ? "Choose one for each, and your Finance Approver approves it. " : ""}Until then, invoices for these products are held.`}</p>
      {needsSac && <p className={MUTED}>Each product also needs its service code (SAC): 6 digits that start with 99. It is printed on the invoice.</p>}
      {editable && suggested.length > 1 && (
        <Button size="sm" variant="secondary" onClick={() => take(suggested)}>Use the {suggested.length} suggested tax codes</Button>
      )}
      {editable && missing.length > 1 && codes.length > 0 && (
        <BulkCodeBar rows={missing} ticked={ticked} codes={codes} chosen={chosen} onClear={() => tickAll(false)}
          onSet={(list, code) => setChoice((c) => ({ ...c, ...Object.fromEntries(list.map((i) => [i.product_id, code])) }))} />
      )}
      <OthersToggle noun="products" step={step} open={all} onToggle={() => setAll((v) => !v)} tax={tax} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Products without an approved tax code</caption>
            <thead><tr className="text-left">
              {picking && <th scope="col" className="w-11 pr-2"><TickBox label="Select all products" checked={ticked.length === missing.length} some={ticked.length > 0} onChange={(on) => tickAll(on)} /></th>}
              <th scope="col" className="py-2 pr-3">Product</th><th scope="col" className="py-2 pr-3">Tax code</th>{needsSac && <th scope="col" className="py-2">SAC</th>}</tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.product_id} className="border-t border-slate-200">
                  {picking && <td className="pr-2 align-middle">{p.state === "missing" ? <TickBox label={`Select ${p.name}`} checked={isTicked(p)} onChange={(on, range) => tick(p, on, range)} /> : null}</td>}
                  <td className="py-2 pr-3">{p.name}{p.code ? <span className={`block text-xs ${MUTED}`}>{p.code}</span> : null}
                    {p.billed_by ? <span className="block text-xs font-medium text-slate-700">{BILLED_BY[p.billed_by]}</span> : null}
                    {p.currency && currency && p.currency !== currency ? <span className="block text-xs text-slate-600">Priced in {p.currency}</span> : null}</td>
                  <td className="py-2">
                    {p.state === "waiting" ? <span className="text-amber-900">Waiting for: {p.waiting_for || "your Finance Approver"}</span> : (<>
                      <Select aria-label={`Tax code for ${p.name}`} disabled={!editable} placeholder="Choose a tax code"
                        value={chosen(p)} onChange={(v) => setChoice((c) => ({ ...c, [p.product_id]: v }))}
                        options={codes.map((c) => ({ value: c.tax_code_id, label: `${c.code}: ${c.name}` }))} />
                      {editable && p.suggested_code && !choice[p.product_id] && (
                        <Suggest action={`Use ${p.suggested_code.code}`} onClick={() => take([p])}>Suggested: {p.suggested_code.name}, because of {p.suggested_code.why}.</Suggest>
                      )}
                    </>)}
                  </td>
                  {needsSac && (
                    <td className="py-2 align-top">
                      {p.state === "waiting" ? null : (<>
                        <input aria-label={`SAC for ${p.name}`} className={FORM_CONTROL_CLASS} inputMode="numeric" maxLength={6} autoComplete="off" disabled={!editable}
                          aria-invalid={sacBad(p) ? true : undefined} value={sacs[p.product_id] || ""}
                          onChange={(e) => setSacs((s) => ({ ...s, [p.product_id]: e.target.value.replace(/\D/g, "") }))} />
                        {sacBad(p) ? <Suggest warn>{HSN_SAC_MESSAGES[sacBad(p)]}</Suggest> : null}
                      </>)}
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editable && missing.length > 0 && (
        <div className="space-y-2">
          {toSend.length > 1 && <p className="text-sm font-medium text-slate-800" data-testid="code-count">{coded} of {toSend.length}{ticked.length ? " selected" : ""} products have a tax code{needsSac ? " and SAC" : ""}</p>}
          <ReasonButton onClick={send} loading={busy} reason={whyNotSend(toSend, isReady, needsSac, ticked.length > 0)}>
            {ticked.length ? `Send ${ticked.length} selected for approval` : "Send tax codes for approval"}</ReasonButton>
        </div>
      )}
      <InlineError message={error} />
      {sentNow > 1 && <p role="status" className="text-sm font-medium text-emerald-900">{sentNow} tax codes were sent as one request. Your Finance Approver decides them.</p>}
      <Result items={sentNow > 1 ? results.filter((r) => r.result !== "created") : results} label="Product" />
    </Step>
  );
}

const PART_KEYS = ["country_code", "subdivision_code", "postal_code", "city", "line1"];

function CustomerRow({ id, c, value, set, row, editable, towns, held }) {
  const cc = value(c, "country_code");
  const known = Boolean(c.suggested?.country_code) && !row?.changeCountry;
  const region = CUSTOMER_REGIONS[cc];
  const [first, setFirst] = useState(true);
  return (
    <li data-testid={`customer-${c.customer_id}`} className="rounded-lg border border-slate-200 p-3">
      <p className={`font-medium ${STRONG}`}>{c.name}{c.billed_by ? <span className="ml-2 text-xs font-medium text-slate-700">{BILLED_BY[c.billed_by]}</span> : null}
        {held ? <span className="ml-2 inline-flex rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-950">Will be held: {held}</span> : null}</p>
      <p className={`text-xs ${MUTED}`}>
        {known ? <>{countryName(cc) || cc}{editable ? <>{" "}<button type="button" className="font-semibold text-blue-800 underline" onClick={() => set(c.customer_id, { changeCountry: true })}>Change country</button></> : null}</> : null}
        {c.suggested?.address_text ? <span className="block">On the customer: {c.suggested.address_text}</span> : null}
      </p>
      <div className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
        {!known && (
          <Field label="Country code" htmlFor={`${id}-cc-${c.customer_id}`}>
            <input id={`${id}-cc-${c.customer_id}`} className={FORM_CONTROL_CLASS} maxLength={2} disabled={!editable}
              value={cc} onChange={(e) => set(c.customer_id, { country_code: e.target.value.toUpperCase(), subdivision_code: "" })} />
          </Field>
        )}
        <Field label="Street address" htmlFor={`${id}-l1-${c.customer_id}`}>
          <input autoComplete="off" id={`${id}-l1-${c.customer_id}`} className={FORM_CONTROL_CLASS} disabled={!editable} value={value(c, "line1")}
            onChange={(e) => set(c.customer_id, { line1: e.target.value })} />
        </Field>
        <Field label="Town or city" htmlFor={`${id}-ct-${c.customer_id}`}>
          <input autoComplete="off" id={`${id}-ct-${c.customer_id}`} className={FORM_CONTROL_CLASS} disabled={!editable}
            value={value(c, "city")} onChange={(e) => set(c.customer_id, { city: e.target.value })} />
        </Field>
        {region && (
          <Field label={region[0]} htmlFor={`${id}-rg-${c.customer_id}`}>
            <Select id={`${id}-rg-${c.customer_id}`} disabled={!editable} placeholder={null} options={region[1]}
              value={value(c, "subdivision_code")} onChange={(v) => {
                const island = cc === "AU" && AU_TERRITORIES.find((t) => t.value === v);
                set(c.customer_id, { subdivision_code: v, ...(island ? { postal_code: island.postcode, city: value(c, "city") || island.name } : {}) });
              }} />
          </Field>
        )}
        <Field label={postcodeLabel(cc)} htmlFor={`${id}-pc-${c.customer_id}`}>
          <input autoComplete="off" id={`${id}-pc-${c.customer_id}`} className={FORM_CONTROL_CLASS} disabled={!editable}
            {...postcodeField(value(c, "postal_code"), cc, (v) => set(c.customer_id, { postal_code: v }))} />
        </Field>
      </div>
      <AddressAssist className="mt-2" towns={towns} disabled={!editable}
        address={{ ...Object.fromEntries(PART_KEYS.map((k) => [k, value(c, k)])), line1: value(c, "line1") || (first && !value(c, "postal_code") ? c.suggested?.address_text : "") }}
        onApply={(patch) => { setFirst(false); set(c.customer_id, patch); }} />
      <label className="mt-2 flex min-h-11 items-center gap-2 sm:min-h-0">
        <input type="checkbox" disabled={!editable || !cc} checked={!!row?.confirm} onChange={(e) => set(c.customer_id, { confirm: e.target.checked })} />
        <span>Confirm</span>
      </label>
    </li>
  );
}

/** A row has what the tax rules use: the country, a town or postcode, and the state where there is a list (item 214). */
const complete = (c, value) => Boolean(value(c, "country_code") && value(c, "postal_code") && value(c, "city")
  && (!REGIONS[value(c, "country_code")] || value(c, "subdivision_code")));

function CustomersStep({ id, step, country, config, entityId, towns, editable, onDone }) {
  const [all, setAll] = useState(false);
  const here = step.here || { total: step.total, missing: step.missing, items: step.items };
  const elsewhere = step.elsewhere || { missing: 0, items: [] };
  const outside = step.outside || { total: 0, missing: 0, items: [], confirmed: [] };          // item 271: billed by this company, in another country
  const incomplete = step.incomplete || { total: 0, items: [] };                                // item 274: only a country so far
  const shown = [...here.items, ...outside.items, ...incomplete.items, ...(all ? elsewhere.items : [])];
  const [asking, setAsking] = useState(false);
  const old = [...here.items, ...outside.items].filter((c) => c.suggested?.country_code);
  const [rows, setRows] = useState({});
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  const value = (c, k) => rows[c.customer_id]?.[k] ?? (c.suggested?.[k] || "");
  const set = (cid, patch) => setRows((r) => ({ ...r, [cid]: { ...r[cid], ...patch } }));
  const ticked = shown.filter((c) => rows[c.customer_id]?.confirm);
  const ready = here.items.filter((c) => complete(c, value));
  const send = async (list) => {
    setBusy(true); setError(null);
    const items = list.map((c) => ({ customer_id: c.customer_id, country_code: value(c, "country_code"),
      subdivision_code: value(c, "subdivision_code") || undefined, postal_code: value(c, "postal_code") || undefined,
      city: value(c, "city") || undefined, line1: value(c, "line1") || undefined }));
    try {
      const r = await confirmSetupCustomers(items);
      const name = Object.fromEntries(shown.map((i) => [i.customer_id, i.name]));
      setResults(r.items.map((x) => ({ ...x, name: name[x.customer_id] }))); setRows({}); onDone();
    } catch (e) { setError(describeError(e, "The addresses could not be saved.")); }
    finally { setBusy(false); }
  };
  const inName = config?.in_name || `the ${config?.name || country}`;
  const takeOld = async () => {
    setBusy(true); setError(null);
    try {
      const r = await applyOldCountry(old.map((c) => c.customer_id));
      const name = Object.fromEntries(shown.map((i) => [i.customer_id, i.name]));
      setResults(r.items.map((x) => ({ ...x, name: name[x.customer_id] }))); setAsking(false); setRows({}); onDone();
    } catch (e) { setError(describeError(e, "The countries could not be saved.")); }
    finally { setBusy(false); }
  };
  const list = (rows_, held) => (
    <ul className="space-y-3">
      {rows_.map((c) => <CustomerRow key={c.customer_id} id={id} c={c} value={value} set={set} row={rows[c.customer_id]} editable={editable} towns={towns} held={held} />)}
    </ul>
  );
  return (
    <Step n={6} id={id} title="Customers" done={step.done}
      summary={here.total === 0 ? `No customer in ${inName} yet` : `Customers in ${inName}: ${here.missing} need a tax address`}>
      {config?.customers_note && <p role="note" data-testid="customers-note" className="text-sm text-amber-900">{config.customers_note}</p>}
      <p className={MUTED}>{here.total === 0 ? `You have no customer in ${inName} yet. Add one, then confirm its address here.` :
        here.missing === 0 ? `Every customer in ${inName} has a confirmed tax address (${here.total}).` :
        `Customers in ${inName}: ${here.missing} of ${here.total} need a tax address. Check each one and confirm it. Until then, their invoices are held.`}</p>
      {here.items.length > 0 && list(here.items)}
      {editable && old.length > 0 && (asking ? (
        <div role="group" aria-label="Use the country from the old address" className="space-y-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-blue-950" data-testid="old-country">
          <p className="font-semibold">Use these countries for tax? The town, state and postcode can be added later.</p>
          <ul className="list-disc pl-5">{old.slice(0, 200).map((c) => <li key={c.customer_id}>{c.name}: {countryName(c.suggested.country_code)}</li>)}</ul>
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" loading={busy} onClick={takeOld}>Yes, use {old.length === 1 ? "this country" : `these ${old.length} countries`}</Button>
            <Button onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        </div>
      ) : (
        <button type="button" onClick={() => setAsking(true)} className="block min-h-9 text-left text-sm font-semibold text-blue-800 underline underline-offset-2">
          Use the country from the old address ({old.length})
        </button>
      ))}
      {outside.total > 0 && (
        <section aria-labelledby={`${id}-outside`} data-testid="outside-customers" className="space-y-2">
          <h4 id={`${id}-outside`} className={`text-sm font-semibold ${STRONG}`}>Billed by this company, outside {inName} ({outside.total})</h4>
          <p className={MUTED}>You can confirm their addresses here too. {config?.tax_label || "Tax"} can&apos;t be worked out for them, so their invoices are held.</p>
          {outside.items.length > 0 && list(outside.items, `outside ${inName}`)}
          {outside.confirmed?.length > 0 && (
            <ul className="space-y-1">
              {outside.confirmed.map((c) => (
                <li key={c.customer_id} className="flex flex-wrap items-center gap-2 text-slate-900">
                  <Link to={`/billing/customers/${c.customer_id}`} className="font-medium underline">{c.name}</Link> {countryName(c.country_code)}: address confirmed
                  <span className="inline-flex rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-950">Will be held: outside {inName}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
      {incomplete.total > 0 && (
        <section aria-labelledby={`${id}-incomplete`} data-testid="incomplete-customers" className="space-y-2">
          <h4 id={`${id}-incomplete`} className={`text-sm font-semibold ${STRONG}`}>Only the country is known ({incomplete.total})</h4>
          <p className={MUTED}>Add the town, state and postcode, and confirm.</p>
          {list(incomplete.items)}
        </section>
      )}
      {all && elsewhere.items.length > 0 && list(elsewhere.items)}
      <div className="flex flex-wrap items-center gap-2">
        {editable && ready.length > 0 && <Button variant="primary" loading={busy} onClick={() => send(ready)}>Confirm all {ready.length}</Button>}
        {editable && shown.length > 0 && (
          <ReasonButton onClick={() => send(ticked)} loading={busy} reason={ticked.length ? null : "Tick Confirm on at least one customer first."}>Save confirmed addresses ({ticked.length})</ReasonButton>
        )}
        {editable && (
          <Link to={`/billing/customers?${new URLSearchParams({ new: "1", country, currency: config?.currency || "", company: entityId || "" })}`}
            className="inline-flex min-h-11 items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-900 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 sm:min-h-9">
            <Plus size={14} aria-hidden="true" /> Add a customer in {inName}
          </Link>
        )}
      </div>
      {elsewhere.missing > 0 && (
        <button type="button" onClick={() => setAll((v) => !v)} aria-expanded={all} data-testid="other-customers"
          className="block text-left text-sm font-semibold text-blue-800 underline underline-offset-2">
          {all ? "Hide the other customers" : `Other customers (${elsewhere.missing}): not needed here`}
        </button>
      )}
      <InlineError message={error} />
      <Result items={results} label="Customer" />
    </Step>
  );
}

function ReviewStep({ id, data, user, editable, onDone }) {
  const review = data.steps.review;
  const company = data.company;
  const entity = useMemo(() => company && { id: company.id, tax_regime: company.tax_regime }, [company]);
  return (
    <Step n={7} id={id} title="Review and send" done={review.done} waiting={!review.done && !!review.migration && ["REQUESTED", "APPROVED", "CONFIRMED"].includes(review.migration.status)}
      summary={review.governed ? `Automatic ${data.config.tax_label} is on` : review.migration ? "Switch-on request sent" : "Check everything and ask to switch on"}>
      {review.governed ? (
        <p className="text-emerald-900">This company uses governed tax. Invoices get their {data.config.tax_label} worked out automatically when they are saved.</p>
      ) : !review.migration_enabled ? (
        <OpenRequest review={review} config={data.config} company={company} editable={editable} onDone={onDone} />
      ) : entity ? (
        <>
          <p className={MUTED}>Check that everything is ready, then ask to switch on. Your Finance Approver approves, then Zoiko confirms. Until then, invoices keep the tax you type.</p>
          {review.migration?.status === "REJECTED" && review.migration.decision_reason && (
            <p role="status" className="text-red-800">Last request rejected: {review.migration.decision_reason}</p>
          )}
          {review.vat_number_missing && (
            <p role="alert" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950" data-testid="vat-number-missing">
              Your {data.config.number_label} is recorded but is not on the company record, and invoices print it from there.
              Enter the same number again in step 3 before asking to switch.
            </p>
          )}
          <Numbering numbering={review.numbering} entityId={company?.id} editable={editable} onDone={onDone} />
          {!review.numbering?.message && !review.vat_number_missing && <MigrationPanel entity={entity} user={user} onChanged={onDone} />}
        </>
      ) : <p className={MUTED}>Choose a company first.</p>}
    </Step>
  );
}

/** Item 225: ask Zoiko to open automatic tax for this organization. A platform administrator opens it and a second one
 * confirms; this only sends the request, ready filled. */
function OpenRequest({ review, config, company, editable, onDone }) {
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const rid = useId();
  const state = review.opening?.state;
  const box = "space-y-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950";
  if (state === "asked" || state === "confirming") {
    return (
      <div role="status" className={box} data-testid="open-request">
        <p className="font-semibold">Requested · waiting for {state === "asked" ? "a platform admin" : "a second platform admin to confirm"}</p>
        <p>Zoiko opens automatic {config.tax_label} for your organization. You get this step back here as soon as it is open.</p>
      </div>
    );
  }
  const start = () => { setReason(""); setAsking(true); };
  const send = async () => {
    setBusy(true); setError(null);
    try { await askToOpenSetup(reason.trim()); setAsking(false); onDone(); }
    catch (e) { setError(describeError(e, "The request could not be sent.")); }
    finally { setBusy(false); }
  };
  return (
    <div className={box} data-testid="open-request">
      <p role="status">Automatic {config.tax_label} is not open for your organization yet. Zoiko opens it once you ask.</p>
      {state === "declined" && <p className="text-red-800">Zoiko declined the last request: {review.opening.reason}</p>}
      {!editable ? <p>An organization admin can ask.</p> : asking ? (
        <form className="space-y-2" aria-label="Ask Zoiko to open it" onSubmit={(e) => { e.preventDefault(); send(); }}>
          <Field label="Why" htmlFor={rid}>
            <textarea id={rid} rows={2} className={FORM_CONTROL_CLASS} value={reason} onChange={(e) => setReason(e.target.value)} />
            <SmartReason ask={{ action: "request", type: "open_setup", ids: [company?.id] }} value={reason} onPick={setReason} />
          </Field>
          <div className="flex flex-wrap gap-2">
            <ReasonButton type="submit" variant="primary" loading={busy} reason={!reasonReady(reason) ? "Type a reason of at least 10 characters." : null}>Send the request</ReasonButton>
            <Button disabled={busy} onClick={() => setAsking(false)}>Cancel</Button>
          </div>
        </form>
      ) : <Button variant="primary" onClick={start}>Ask Zoiko to open it</Button>}
      <InlineError message={error} />
    </div>
  );
}

// D-UKD-11: two governed companies must not share a series, or every new invoice of the second one is refused.
function Numbering({ numbering, entityId, editable, onDone }) {
  const [series, setSeries] = useState("");
  const [credit, setCredit] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fid = useId();
  if (!numbering) return null;
  // India: a number has at most 16 characters, which leaves 2 for the series, so credit notes need a series of their own.
  const short = numbering.max_length !== undefined && numbering.max_length < 3;
  const clean = (v) => v.toUpperCase().replace(/[^A-Z0-9]/g, "");
  const why = !series.trim() ? "Type a series first." : short && !credit.trim() ? "Type a credit note series too."
    : short && credit === series ? "Use a different series for credit notes." : null;
  const save = async () => {
    setBusy(true); setError("");
    try {
      await setEntityNumbering(entityId, { invoice_series_code: series.trim(), credit_note_series_code: short ? credit.trim() : `${series.trim()}C`.slice(0, 8) });
      setSeries(""); setCredit("");
      onDone?.();
    } catch (e) { setError(describeError(e)); } finally { setBusy(false); }
  };
  const shortForm = (
    <div className="mt-2 space-y-2">
      <div className="flex flex-wrap items-end gap-2">
        {[["Invoice series", series, setSeries], ["Credit note series", credit, setCredit]].map(([label, v, put]) => (
          <Field key={label} label={`${label} (1 or 2 letters or digits)`} htmlFor={`${fid}-${label}`}>
            <input id={`${fid}-${label}`} className={FORM_CONTROL_CLASS} value={v} maxLength={2} autoComplete="off" onChange={(e) => put(clean(e.target.value))} />
          </Field>
        ))}
        <ReasonButton onClick={save} loading={busy} reason={why}>Save series</ReasonButton>
      </div>
      {numbering.suggested && !series && !credit && (
        <Suggest action={`Use ${numbering.suggested.invoice} and ${numbering.suggested.credit_note}`}
          onClick={() => { setSeries(numbering.suggested.invoice); setCredit(numbering.suggested.credit_note); }}>No other company of yours uses these.</Suggest>
      )}
    </div>
  );
  return (
    <div className="space-y-2" data-testid="setup-numbering">
      <p className={MUTED}>Invoice numbers will look like <span className={STRONG}>{numbering.example}</span>.</p>
      {numbering.applies === false && (
        <p className={MUTED}>This series is used once automatic GST/VAT is on. Until then, invoices use the organization&apos;s series.</p>
      )}
      {short && !numbering.message && editable && numbering.can_change && (
        <details className="rounded-lg border border-slate-200 p-3">
          <summary className="cursor-pointer font-semibold text-blue-800">Change this company&apos;s number series</summary>
          <p className={`mt-2 ${MUTED}`}>Each company in India needs its own. It can&apos;t change after the first invoice or credit note.</p>
          {shortForm}
        </details>
      )}
      {numbering.message && short && (
        <div role="alert" className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950">
          <p>{numbering.message}</p>
          {editable && numbering.can_change && shortForm}
        </div>
      )}
      {numbering.message && !short && (
        <div role="alert" className="space-y-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950">
          <p>{numbering.message}</p>
          {editable && numbering.can_change && (
            <div className="flex flex-wrap items-end gap-2">
              <Field label="New invoice series (1 to 8 letters or digits)" htmlFor={`${fid}-series`}>
                <input id={`${fid}-series`} className={FORM_CONTROL_CLASS} value={series} maxLength={8}
                  onChange={(e) => setSeries(e.target.value.toUpperCase().replace(/[^A-Z0-9]/g, ""))} />
              </Field>
              <ReasonButton onClick={save} loading={busy} reason={series.trim() ? null : "Type a series first."}>Save series</ReasonButton>
            </div>
          )}
        </div>
      )}
      <InlineError message={error} />
    </div>
  );
}

// D-UKD-12: an existing company with missing details is completed here, on the same page (only the missing fields).
const MISSING_FIELD = { "legal name": ["legal_name", "Legal name"], address: ["address_line1", "Address"],
  "town or city": ["city", "Town or city"], postcode: ["postal_code", "Postcode"], State: ["subdivision_code", "State or Union territory"] };

function CompleteCompany({ id, company, editable, onDone }) {
  const wanted = company.missing_fields.map((m) => MISSING_FIELD[m]).filter(Boolean);
  const [form, setForm] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const save = async () => {
    setBusy(true); setError(null);
    try { await updateLegalEntity(company.id, form); setForm({}); onDone(); }
    catch (e) { setError(describeError(e, "The company details could not be saved.")); }
    finally { setBusy(false); }
  };
  return (
    <div role="status" className="space-y-3 rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950" data-testid="complete-company">
      <p>This company is missing: {company.missing_fields.join(", ")}. They are printed on every invoice.</p>
      {editable && wanted.length > 0 && (
        <form className="grid gap-3 sm:grid-cols-2" aria-label="Complete the company" onSubmit={(e) => { e.preventDefault(); save(); }}>
          {wanted.map(([k, label]) => (
            <Field key={k} label={label} htmlFor={`${id}-fix-${k}`} required>
              {k === "subdivision_code" ? (
                <Select id={`${id}-fix-${k}`} placeholder="Choose a State or Union territory" options={companyStatesFor(company.country_code)}
                  value={form[k] || ""} onChange={(v) => setForm((f) => ({ ...f, [k]: v }))} />
              ) : (
                <input autoComplete="off" id={`${id}-fix-${k}`} className={FORM_CONTROL_CLASS} required
                  {...postcodeField(form[k] || "", k === "postal_code" ? company.country_code : "", (v) => setForm((f) => ({ ...f, [k]: v })))} />
              )}
              {k === "postal_code" && postcodeWarning(form[k], company.country_code) ? <Suggest warn>{postcodeWarning(form[k], company.country_code)}</Suggest> : null}
            </Field>
          ))}
          <div className="sm:col-span-2"><Button type="submit" variant="primary" loading={busy}>Save company details</Button></div>
        </form>
      )}
      <InlineError message={error} />
    </div>
  );
}

export default CountrySetupScreen;
