import DateInput from "../../components/DateInput";
import FullLabelSelect from "../../components/FullLabelSelect";
import { createContext, useCallback, useContext, useEffect, useId, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Check, ChevronDown, Clock, Lock } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, ReasonButton, Select } from "../../components/billing-ui";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { InlineError, MUTED, STRONG } from "../tax-control-center/shared";
import { canPropose, describeError, isOrgAdmin, SectionTitle } from "./common";
import {
  confirmSetupCustomers, createLegalEntity, getCountrySetup, listSetupCountries, listSetupTaxCodes, proposeSetupProducts,
  recordSetupRegistration, requestSetupSaleTypes, setEntityNumbering, updateLegalEntity,
} from "./governanceService";
import MigrationPanel from "./MigrationPanel";

/* UK Part D, D3 and D4: "Set up a country". One page: choose the country, the company, its VAT number, what it sells,
 * product tax codes, customer tax addresses, then the request to switch governed tax on. Every step calls the existing
 * services, so each request still waits for the people who must approve it. Nothing here approves or switches on. */

const STATUS = {
  ready: { word: "Ready", tone: "bg-emerald-100 text-emerald-900" },
  preparing: { word: "Preparing", tone: "bg-amber-100 text-amber-900" },
  not_available: { word: "Not available yet", tone: "bg-slate-100 text-slate-800" },
};
const SALE_STATE = {
  not_requested: "Not requested", waiting: "Waiting for approval", approved: "Approved", rejected: "Rejected",
  withdrawn: "Withdrawn", replaced: "Replaced",
};
const UK_REGIONS = [
  { value: "", label: "Not known yet" }, { value: "ENG", label: "England" }, { value: "SCT", label: "Scotland" },
  { value: "WLS", label: "Wales" }, { value: "NIR", label: "Northern Ireland" },
];
const AU_STATES = [
  { value: "", label: "Not known yet" }, { value: "ACT", label: "Australian Capital Territory" }, { value: "NSW", label: "New South Wales" },
  { value: "NT", label: "Northern Territory" }, { value: "QLD", label: "Queensland" }, { value: "SA", label: "South Australia" },
  { value: "TAS", label: "Tasmania" }, { value: "VIC", label: "Victoria" }, { value: "WA", label: "Western Australia" },
];
// The region list shown next to a customer's country.
const REGIONS = { GB: ["UK region", UK_REGIONS], AU: ["State or territory", AU_STATES] };
const today = () => new Date().toISOString().slice(0, 10);

function Chip({ status }) {
  const s = STATUS[status] || STATUS.not_available;
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${s.tone}`}>{s.word}</span>;
}

// Which step is open. The step to work on next opens by itself; any step can be opened or closed by its header.
const StepsContext = createContext({ active: 1, isOpen: () => true, toggle: () => {} });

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
  const { active, isOpen, toggle } = useContext(StepsContext);
  const state = done ? "done" : waiting ? "waiting" : locked ? "locked" : n === active ? "active" : "todo";
  const open = isOpen(n);
  const bodyId = `${id}-s${n}-body`;
  const [word, badge] = BADGE[state];
  return (
    <section aria-labelledby={`${id}-s${n}`} data-testid={`setup-step-${n}`}
      className={`rounded-xl border bg-white shadow-sm transition-shadow ${state === "active" ? "border-blue-300 shadow-md" : "border-slate-200"}`}>
      <h3 id={`${id}-s${n}`} className="m-0">
        <button type="button" aria-expanded={open} aria-controls={bodyId} onClick={() => toggle(n)}
          className="flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-300">
          <span aria-hidden="true" className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold ${MARKER[state]}`}>
            {state === "done" ? <Check size={16} /> : state === "waiting" ? <Clock size={16} /> : state === "locked" ? <Lock size={14} /> : n}
          </span>
          <span className="min-w-0 flex-1">
            <span className={`block text-sm font-semibold ${STRONG}`}><span className="sr-only">Step {n}: </span>{title}</span>
            {summary && <span className="block truncate text-xs font-normal text-slate-500">{summary}</span>}
          </span>
          <span className={`hidden shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset sm:inline-flex ${badge}`}>{word}</span>
          <ChevronDown size={18} aria-hidden="true" className={`shrink-0 text-slate-400 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>
      </h3>
      <div id={bodyId} className={open ? "space-y-3 border-t border-slate-100 px-4 pb-4 pt-3 text-sm sm:pl-[3.75rem]" : "hidden"}>
        {children}
      </div>
    </section>
  );
}

function Progress({ done, total }) {
  const pct = Math.round((done / total) * 100);
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm" data-testid="setup-progress">
      <div className="flex items-center justify-between text-sm">
        <span className={`font-medium ${STRONG}`}>{done === total ? "Setup complete" : `${done} of ${total} steps complete`}</span>
        <span className="text-slate-500">{pct}%</span>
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

const progressText = (p) => (p.finished ? "Set up" : `In progress: ${p.done} of ${p.total} steps`);

export function CountrySetupScreen({ user }) {
  const id = useId();
  const editable = canPropose(user?.role);
  const admin = isOrgAdmin(user?.role);
  const [params] = useSearchParams();
  const [countries, setCountries] = useState(null);
  const [country, setCountry] = useState("");
  const [entityId, setEntityId] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    listSetupCountries().then((r) => {
      setCountries(r.items || []);
      // Item 73: open where the person left off: the company in the link, or else the one last worked on.
      const at = startAt(r, params);
      if (at) { setCountry(at.country); setEntityId(String(at.seller_entity_id || "")); }
    }).catch((e) => setError(describeError(e, "Countries could not be loaded.")));
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps
  const load = useCallback(() => {
    if (!country) { setData(null); return; }
    getCountrySetup(country, entityId || undefined).then(setData).catch((e) => setError(describeError(e, "The setup could not be loaded.")));
  }, [country, entityId]);
  useEffect(() => { load(); }, [load, reload]);
  const refresh = () => setReload((n) => n + 1);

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
  const isOpen = (n) => opened[n] ?? n === active;
  const toggle = (n) => setOpened((o) => ({ ...o, [n]: !(o[n] ?? n === active) }));

  return (
    <StepsContext.Provider value={{ active, isOpen, toggle }}>
    <div className="mx-auto max-w-4xl space-y-4" data-testid="country-setup">
      <SectionTitle id={`${id}-title`} title="Set up a country">
        Set up a company once, and every invoice gets the right tax automatically. Nothing changes for your invoices until
        the final step is approved.
      </SectionTitle>
      {country && <Progress done={doneCount} total={7} />}
      {!editable && (
        <p role="note" className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
          You can see this setup. Only an organization admin or a billing admin can change it.
        </p>
      )}
      <InlineError message={error} />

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
                    <label className={`flex min-h-12 cursor-pointer items-center justify-between gap-2 rounded-lg border p-3 transition-colors ${
                      country === c.country ? "border-blue-600 bg-blue-50/60 ring-2 ring-blue-200" : "border-slate-200 hover:border-slate-300 hover:bg-slate-50"} ${off ? "cursor-not-allowed opacity-60 hover:bg-transparent" : ""}`}>
                      <span className="flex items-center gap-2">
                        <input type="radio" name={`${id}-country`} value={c.country} checked={country === c.country} disabled={off}
                          onChange={() => { setCountry(c.country); setEntityId(String(c.progress?.seller_entity_id || "")); setOpened({}); setError(null); }} />
                        <span className={`font-medium ${STRONG}`}>{c.name}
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
              <ProductsStep key={`p-${entityId}`} id={id} step={steps.products} tax={`${data.config.name === "United Kingdom" ? "UK" : data.config.name} ${data.config.tax_label || "tax"}`} editable={editable} onDone={refresh} />
              <CustomersStep key={`c-${entityId}`} id={id} step={steps.customers} tax={`${data.config.name === "United Kingdom" ? "UK" : data.config.name} ${data.config.tax_label || "tax"}`} country={country} editable={editable} onDone={refresh} />
              <ReviewStep id={id} data={data} user={user} editable={admin} onDone={refresh} />
            </>
          )}
        </>
      )}
    </div>
    </StepsContext.Provider>
  );
}

function CompanyStep({ id, data, companies, entityId, setEntityId, editable, country, onDone }) {
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({ legal_name: "", entity_code: "", address_line1: "", city: "", postal_code: "", contact_email: "", contact_phone: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const company = data.company;
  const name = data.config.name;
  const inName = data.config.in_name || `the ${name}`;
  const australia = country === "AU";
  const save = async () => {
    setBusy(true); setError(null);
    try {
      const row = await createLegalEntity({ ...Object.fromEntries(Object.entries(form).filter(([, v]) => v !== "")), country_code: country });
      setAdding(false); onDone(row.id);
    } catch (e) { setError(describeError(e, "The company could not be added.")); }
    finally { setBusy(false); }
  };
  const fields = [["legal_name", "Legal name"], ["entity_code", `Short code (for example ${australia ? "AU1" : "UK1"})`], ["address_line1", "Address"],
    ["city", "Town or city"], ["postal_code", "Postcode"]];
  return (
    <Step n={2} id={id} title="Company" done={!!data.steps?.company?.done}
      summary={company?.name || company?.legal_name || "The company that issues the invoices"}>
      <p className={MUTED}>The company that issues your invoices in {inName}.</p>
      {companies.length > 0 ? (
        <Field label="Company" htmlFor={`${id}-entity`}>
          <Select id={`${id}-entity`} value={entityId} onChange={setEntityId} placeholder="Choose a company"
            options={companies.map((c) => ({ value: c.id, label: `${c.name} · ${name}` }))} />
        </Field>
      ) : <p>You have no company in {inName} yet.</p>}
      {company?.missing_fields?.length > 0 && (
        <CompleteCompany id={id} company={company} editable={editable} onDone={() => onDone(company.id)} />
      )}
      {editable && !adding && <Button variant="secondary" onClick={() => setAdding(true)}>Add a company in {inName}</Button>}
      {adding && (
        <form className="grid gap-3 sm:grid-cols-2" onSubmit={(e) => { e.preventDefault(); save(); }} aria-label="New company">
          {fields.map(([k, label]) => (
            <Field key={k} label={label} htmlFor={`${id}-${k}`} required>
              <input id={`${id}-${k}`} className={FORM_CONTROL_CLASS} required value={form[k]}
                onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} />
            </Field>
          ))}
          {australia && (
            <Field label="State or territory" htmlFor={`${id}-subdivision`} required>
              <FullLabelSelect id={`${id}-subdivision`} className={FORM_CONTROL_CLASS} required value={form.subdivision_code || ""}
                onChange={(e) => setForm((f) => ({ ...f, subdivision_code: e.target.value }))}>
                {AU_STATES.map((r) => <option key={r.value} value={r.value}>{r.value ? r.label : "Choose a state or territory"}</option>)}
              </FullLabelSelect>
            </Field>
          )}
          {[["contact_email", "Contact email (optional)"], ["contact_phone", "Contact phone (optional)"]].map(([k, label]) => (
            <Field key={k} label={label} htmlFor={`${id}-${k}`}>
              <input id={`${id}-${k}`} className={FORM_CONTROL_CLASS} type={k === "contact_email" ? "email" : "tel"} value={form[k]}
                onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} />
            </Field>
          ))}
          <div className="flex items-end gap-2 sm:col-span-2">
            <Button type="submit" variant="primary" loading={busy}>Add company</Button>
            <Button onClick={() => setAdding(false)}>Cancel</Button>
          </div>
          <div className="sm:col-span-2"><InlineError message={error} /></div>
        </form>
      )}
    </Step>
  );
}

function RegistrationStep({ id, data, country, entityId, editable, onDone }) {
  const [number, setNumber] = useState("");
  const [from, setFrom] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const step = data.steps.registration;
  const rec = step.record;
  const cfg = data.config;
  const blocked = !data.steps.company.done;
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
      <Field label={cfg.number_label} htmlFor={`${id}-vrn`} required hint={cfg.number_hint}>
        <input id={`${id}-vrn`} className={FORM_CONTROL_CLASS} required value={number} autoComplete="off"
          onChange={(e) => setNumber(e.target.value)} />
      </Field>
      {!rec && (
        <Field label="Registered from" htmlFor={`${id}-vfrom`} required hint="The date on your registration certificate.">
          <DateInput id={`${id}-vfrom`} className={FORM_CONTROL_CLASS} required value={from} max={today()} onChange={(e) => setFrom(e.target.value)} />
        </Field>
      )}
      <div className="sm:col-span-2"><Button type="submit" variant="primary" loading={busy}>{rec ? "Confirm number" : "Save number"}</Button></div>
      <div className="sm:col-span-2"><InlineError message={error} /></div>
    </form>
  );
  return (
    <Step n={3} id={id} title={cfg.number_label} done={step.done} waiting={rec?.state === "waiting"} locked={blocked}
      summary={rec ? `${rec.number}${rec.waiting_for ? " · waiting for approval" : ""}` : blocked ? "Complete step 2 first" : "Add your registration number"}>
      {blocked ? <p className={MUTED}>Complete step 2 first.</p> : rec ? (
        <div className="space-y-2">
          <p>Recorded: <span className="font-mono">{rec.number}</span>, from {formatDisplayDate(rec.valid_from, country)}.</p>
          {rec.waiting_for && <p className="text-amber-900">Waiting for {rec.waiting_for} to approve it.</p>}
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
      ) : editable ? form : <p className={MUTED}>No number recorded yet. An organization admin adds it.</p>}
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
          <p className={MUTED}>Tick what you sell and send it for approval. Your Finance Approver approves each one, then Zoiko. Goods are not covered yet.</p>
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
                    {s.waiting_for ? `Waiting for ${s.waiting_for}` : SALE_STATE[s.state] || s.state}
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

function ProductsStep({ id, step, tax, editable, onDone }) {
  const [all, setAll] = useState(false);
  const rows = rowsOf(step, all);
  const [codes, setCodes] = useState([]);
  const [choice, setChoice] = useState({});
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { listSetupTaxCodes().then((r) => setCodes(r.items || [])).catch(() => setCodes([])); }, []);
  const missing = rows.filter((i) => i.state === "missing");
  const send = async () => {
    setBusy(true); setError(null);
    const items = missing.filter((i) => choice[i.product_id]).map((i) => ({ product_id: i.product_id, tax_code_id: Number(choice[i.product_id]) }));
    try {
      const r = await proposeSetupProducts(items);
      const name = Object.fromEntries(rows.map((i) => [i.product_id, i.name]));
      setResults(r.items.map((x) => ({ ...x, name: name[x.product_id] }))); setChoice({}); onDone();
    } catch (e) { setError(describeError(e, "The tax codes could not be sent.")); }
    finally { setBusy(false); }
  };
  return (
    <Step n={5} id={id} title="Products" done={step.done} waiting={!step.done && step.missing > 0 && !step.items.some((i) => i.state === "missing")}
      summary={step.total === 0 ? "This company has not billed a product yet" : `Products this company sells: ${step.missing} need a tax code`}>
      <p className={MUTED}>{step.total === 0 ? "This company has not billed a product yet. Open all products to give the ones it will sell a tax code." :
        step.missing === 0 ? `Every product this company sells has an approved tax code (${step.total}).` :
        `Products this company sells: ${step.missing} of ${step.total} need a tax code. Choose one for each, and your Finance Approver approves it. Until then, invoices for these products are held.`}</p>
      <OthersToggle noun="products" step={step} open={all} onToggle={() => setAll((v) => !v)} tax={tax} />
      {rows.length > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="sr-only">Products without an approved tax code</caption>
            <thead><tr className="text-left"><th scope="col" className="py-2 pr-3">Product</th><th scope="col" className="py-2">Tax code</th></tr></thead>
            <tbody>
              {rows.map((p) => (
                <tr key={p.product_id} className="border-t border-slate-200">
                  <td className="py-2 pr-3">{p.name}{p.code ? <span className={`block text-xs ${MUTED}`}>{p.code}</span> : null}
                    {p.billed_by ? <span className="block text-xs font-medium text-slate-700">{BILLED_BY[p.billed_by]}</span> : null}</td>
                  <td className="py-2">
                    {p.state === "waiting" ? <span className="text-amber-900">Waiting for {p.waiting_for || "your Finance Approver"}</span> : (
                      <Select aria-label={`Tax code for ${p.name}`} disabled={!editable} placeholder="Choose a tax code"
                        value={choice[p.product_id] || ""} onChange={(v) => setChoice((c) => ({ ...c, [p.product_id]: v }))}
                        options={codes.map((c) => ({ value: c.tax_code_id, label: `${c.code}: ${c.name}` }))} />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editable && missing.length > 0 && (
        <ReasonButton onClick={send} loading={busy} reason={Object.values(choice).some(Boolean) ? null : "Choose a tax code for at least one product first."}>Send tax codes for approval</ReasonButton>
      )}
      <InlineError message={error} />
      <Result items={results} label="Product" />
    </Step>
  );
}

function CustomersStep({ id, step, tax, country, editable, onDone }) {
  const [all, setAll] = useState(false);
  const shown = rowsOf(step, all);
  const [rows, setRows] = useState({});
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  const value = (c, k) => rows[c.customer_id]?.[k] ?? (k === "country_code" ? (c.suggested?.country_code || "") : "");
  const set = (cid, k, v) => setRows((r) => ({ ...r, [cid]: { ...r[cid], [k]: v } }));
  const ticked = shown.filter((c) => rows[c.customer_id]?.confirm);
  const send = async () => {
    setBusy(true); setError(null);
    const items = ticked.map((c) => ({ customer_id: c.customer_id, country_code: value(c, "country_code"),
      subdivision_code: value(c, "subdivision_code") || undefined, postal_code: value(c, "postal_code") || undefined,
      city: value(c, "city") || undefined, line1: value(c, "line1") || undefined }));
    try {
      const r = await confirmSetupCustomers(items);
      const name = Object.fromEntries(shown.map((i) => [i.customer_id, i.name]));
      setResults(r.items.map((x) => ({ ...x, name: name[x.customer_id] }))); setRows({}); onDone();
    } catch (e) { setError(describeError(e, "The addresses could not be saved.")); }
    finally { setBusy(false); }
  };
  return (
    <Step n={6} id={id} title="Customers" done={step.done}
      summary={step.total === 0 ? "This company has not billed a customer yet" : `Customers of this company: ${step.missing} need a tax address`}>
      <p className={MUTED}>{step.total === 0 ? "This company has not billed a customer yet. Open all customers to confirm the ones it will bill." :
        step.missing === 0 ? `Every customer of this company has a confirmed tax address (${step.total}).` :
        `Customers of this company: ${step.missing} of ${step.total} need a tax address. Check each one and tick Confirm. Until then, their invoices are held.`}</p>
      <OthersToggle noun="customers" step={step} open={all} onToggle={() => setAll((v) => !v)} tax={tax} />
      {shown.length > 0 && (
        <ul className="space-y-3">
          {shown.map((c) => (
            <li key={c.customer_id} className="rounded-lg border border-slate-200 p-3">
              <p className={`font-medium ${STRONG}`}>{c.name}{c.billed_by ? <span className="ml-2 text-xs font-medium text-slate-700">{BILLED_BY[c.billed_by]}</span> : null}</p>
              {c.suggested?.address_text && <p className={`text-xs ${MUTED}`}>On the customer: {c.suggested.address_text}</p>}
              <div className="mt-2 grid gap-2 sm:grid-cols-5">
                <Field label="Country code" htmlFor={`${id}-cc-${c.customer_id}`}>
                  <input id={`${id}-cc-${c.customer_id}`} className={FORM_CONTROL_CLASS} maxLength={2} disabled={!editable}
                    value={value(c, "country_code")} onChange={(e) => { set(c.customer_id, "country_code", e.target.value.toUpperCase()); set(c.customer_id, "subdivision_code", ""); }} />
                </Field>
                {REGIONS[value(c, "country_code")] && (
                  <Field label={REGIONS[value(c, "country_code")][0]} htmlFor={`${id}-rg-${c.customer_id}`}>
                    <Select id={`${id}-rg-${c.customer_id}`} disabled={!editable} placeholder={null}
                      options={REGIONS[value(c, "country_code")][1]}
                      value={value(c, "subdivision_code")} onChange={(v) => set(c.customer_id, "subdivision_code", v)} />
                  </Field>
                )}
                <Field label="Postcode" htmlFor={`${id}-pc-${c.customer_id}`}>
                  <input id={`${id}-pc-${c.customer_id}`} className={FORM_CONTROL_CLASS} disabled={!editable}
                    value={value(c, "postal_code")} onChange={(e) => set(c.customer_id, "postal_code", e.target.value)} />
                </Field>
                <Field label="Town or city" htmlFor={`${id}-ct-${c.customer_id}`}>
                  <input id={`${id}-ct-${c.customer_id}`} className={FORM_CONTROL_CLASS} disabled={!editable}
                    value={value(c, "city")} onChange={(e) => set(c.customer_id, "city", e.target.value)} />
                </Field>
                <label className="flex items-end gap-2 pb-2">
                  <input type="checkbox" disabled={!editable || !value(c, "country_code")} checked={!!rows[c.customer_id]?.confirm}
                    onChange={(e) => set(c.customer_id, "confirm", e.target.checked)} />
                  <span>Confirm</span>
                </label>
              </div>
            </li>
          ))}
        </ul>
      )}
      {editable && step.items.length > 0 && (
        <ReasonButton onClick={send} loading={busy} reason={ticked.length ? null : "Tick Confirm on at least one customer first."}>Save confirmed addresses ({ticked.length})</ReasonButton>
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
        <p role="status" className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-950">
          Switching to governed tax is not open for your organization yet. Ask Zoiko to enable this.
        </p>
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
          {!review.numbering?.message && !review.vat_number_missing && <MigrationPanel entity={entity} user={user} />}
        </>
      ) : <p className={MUTED}>Choose a company first.</p>}
    </Step>
  );
}

// D-UKD-11: two governed companies must not share a series, or every new invoice of the second one is refused.
function Numbering({ numbering, entityId, editable, onDone }) {
  const [series, setSeries] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fid = useId();
  if (!numbering) return null;
  const save = async () => {
    setBusy(true); setError("");
    try {
      await setEntityNumbering(entityId, { invoice_series_code: series.trim(), credit_note_series_code: `${series.trim()}C`.slice(0, 8) });
      setSeries("");
      onDone?.();
    } catch (e) { setError(describeError(e)); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-2" data-testid="setup-numbering">
      <p className={MUTED}>Invoice numbers will look like <span className={STRONG}>{numbering.example}</span>.</p>
      {numbering.message && (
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
  "town or city": ["city", "Town or city"], postcode: ["postal_code", "Postcode"] };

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
              <input id={`${id}-fix-${k}`} className={FORM_CONTROL_CLASS} required value={form[k] || ""}
                onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} />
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
