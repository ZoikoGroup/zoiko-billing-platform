import { useId, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, CheckCircle2, Clock, Plus } from "lucide-react";

import CountryFlag from "../../components/CountryFlag";
import { Modal } from "../../components/billing-ui";
import { flagBand, flagVars } from "../../utils/countryTheme";
import { shortDate } from "../../utils/dateText";
import { productApi } from "../../service/billingService";
import PriceIncludesTaxDialog from "../billing/products/price-includes-tax-dialog";
import { EvidenceUpload } from "./common";
import { CheckForm } from "./NumberCheck";

/* Item 329: the page of a country that runs on automatic tax: its facts, what to do next, and which country may come next. The
 * server works everything out (country_summary.py); nothing here approves or changes a rule. */

const CARD = "rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900";
const TITLE = "text-sm font-semibold text-slate-900 dark:text-slate-100";
const SOFT = "text-slate-600 dark:text-slate-300";
const ACTION = "inline-flex min-h-11 w-full shrink-0 items-center justify-center gap-1.5 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 focus-visible:ring-offset-2 sm:w-auto sm:min-h-9";

/** An instant of the server on this person's clock: "30 Dec 2026" and, for a wait, "30 Dec 2026 09:30". A bare day stays that day. */
const day = (iso) => (iso.length > 10 ? shortDate(new Date(iso).toLocaleDateString("en-CA")) : shortDate(iso));
const moment = (iso) => (iso.length > 10 ? `${day(iso)} ${new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}` : day(iso));
export const waitingText = (t) => `Waiting for ${t.waits_for}${t.since ? ` · since ${moment(t.since)}` : ""}`;
export const doneText = (t) => ["Done", t.by, t.at ? day(t.at) : null].filter(Boolean).join(" · ");

function checkText({ state, place, on, result }) {
  if (state === "waiting") return "check waiting for approval";
  if (state !== "checked") return "not checked";
  const when = `checked at ${place}${on ? ` ${shortDate(on)}` : ""}`;
  return result === "not_valid" ? `${when}: not valid` : result === "review" ? `${when}: unclear` : when;
}

function Tile({ label, value }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-slate-700 dark:bg-slate-800">
      <dt className={`text-xs ${SOFT}`}>{label}</dt>
      <dd className="mt-1 text-xl font-semibold tabular-nums text-slate-900 dark:text-slate-50">{value}</dd>
    </div>
  );
}

/** What each "Do next" item opens. A link, or a dialog on this page. */
function DoNext({ items, data, canEdit, isAdmin, onGo, onDone }) {
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const { registration, company } = data.summary;
  const entity = data.company.id;
  const close = () => { setOpen(null); setError(null); };
  const finish = () => { close(); onDone(); };
  const links = {
    first_customer: `/billing/customers?${new URLSearchParams({ new: "1", country: data.country, currency: data.config.currency || "", company: entity })}`,
    registration_date: "/billing/tax/governance/registrations",
    logo: "/billing/invoices/settings",
    first_invoice: `/billing/invoices/create?company=${entity}`,
  };
  const needsAdmin = new Set(["number_check", "certificate", "registration_date"]);
  const fix = async (value) => {
    setBusy(true); setError(null);
    try { await productApi.bulkTaxInclusive(open.product_ids, value); finish(); }
    catch (e) { setError(e?.message || "The products could not be changed."); }
    finally { setBusy(false); }
  };
  const button = (x) => {
    if (x.waits_for || !(needsAdmin.has(x.key) ? isAdmin : canEdit)) return null;
    if (links[x.key]) return <Link to={links[x.key]} className={ACTION}>{x.button} <ArrowRight size={14} aria-hidden="true" /></Link>;
    return <button type="button" className={ACTION} onClick={() => (x.step ? onGo(x.step) : setOpen(x))}>{x.button}</button>;
  };
  return (
    <section aria-labelledby="do-next" data-testid="do-next">
      <h4 id="do-next" className={TITLE}>Do next</h4>
      {items.length === 0 ? <p className={`mt-1 flex items-center gap-2 text-sm ${SOFT}`}><CheckCircle2 size={16} aria-hidden="true" className="text-emerald-700 dark:text-emerald-400" /> Nothing to do. {company.code || "This company"} is up and running.</p> : (
        <ul className="mt-1 divide-y divide-slate-100 dark:divide-slate-700">
          {items.map((x) => (
            <li key={x.key} data-testid={`next-${x.key}`} className="flex flex-col gap-2 py-2.5 text-sm sm:flex-row sm:items-center sm:justify-between">
              <span className="min-w-0 break-words text-slate-900 dark:text-slate-100">{x.label}
                {x.waits_for ? <span className="block text-xs font-medium text-amber-900 dark:text-amber-200">Waiting for {x.waits_for}</span> : null}</span>
              {button(x)}
            </li>
          ))}
        </ul>
      )}
      {open?.key === "inclusive" && <PriceIncludesTaxDialog count={open.product_ids.length} initial busy={busy} error={error} onApply={fix} onClose={close} />}
      {open?.key === "number_check" && <CheckForm registration={{ id: registration.id, registration_number: registration.number, country_code: registration.country_code, valid_from: registration.valid_from }} onClose={close} onDone={finish} />}
      {open?.key === "certificate" && (
        <Modal open onClose={close} size="sm" title={open.button}>
          <EvidenceUpload kind="registrations" id={registration.id} label="Registration certificate" later="You can replace it later, with a reason." onDone={finish} />
        </Modal>
      )}
    </section>
  );
}

export default function CountrySummary({ data, canEdit, isAdmin, onGo, onDone }) {
  const id = useId();
  const { summary: s, config, country } = data;
  const { tiles, registration: reg } = s;
  return (
    <section aria-labelledby={id} data-testid="country-summary" className={`overflow-hidden ${CARD}`}>
      <div aria-hidden="true" data-testid="flag-band" className="h-1.5" style={{ background: flagBand(country) }} />
      <div className="space-y-4 p-4 sm:p-5">
        <header className="space-y-1">
          <h3 id={id} className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-lg font-semibold text-slate-900 dark:text-slate-50">
            <CountryFlag code={country} name={config.name} width={32} />
            <span>{config.name} · Automatic {config.tax_label} {s.automatic ? `on${s.since ? ` since ${shortDate(s.since)}` : ""}` : "ready"}</span>
          </h3>
          <p className="break-words text-sm text-slate-800 dark:text-slate-200">{[s.company.code, s.company.legal_name].filter(Boolean).join(" · ")}</p>
          {reg && <p className={`break-words text-sm ${SOFT}`}>{config.number_label} <span className="whitespace-nowrap font-medium tabular-nums">{reg.number}</span> · {checkText(reg.check)}</p>}
        </header>
        <dl className="grid grid-cols-2 gap-2 lg:grid-cols-4" aria-label={`${config.name} in numbers`}>
          <Tile label="Sale types approved" value={tiles.sale_types} />
          <Tile label="Products with approved codes" value={`${tiles.products.approved} of ${tiles.products.total}`} />
          <Tile label="Customers with confirmed address" value={tiles.customers} />
          <Tile label="Invoices issued under automatic tax" value={tiles.invoices} />
        </dl>
        <DoNext items={s.do_next} data={data} canEdit={canEdit} isAdmin={isAdmin} onGo={onGo} onDone={onDone} />
      </div>
    </section>
  );
}

/** "Set up another country": only the ones that can be set up, the ones with customers first, each with why. */
export function OtherCountries({ items, onChoose }) {
  return (
    <section aria-labelledby="other-countries" data-testid="other-countries" tabIndex={-1} className={`p-4 focus:outline-none ${CARD}`}>
      <h3 id="other-countries" className={TITLE}>Set up another country</h3>
      {items.length === 0 ? <p className={`mt-1 text-sm ${SOFT}`}>There is no other country to set up yet. Zoiko adds them one by one.</p> : (
        <ul className="mt-3 grid gap-2 sm:grid-cols-2">
          {items.map((c) => (
            <li key={c.country}>
              <button type="button" onClick={() => onChoose(c)} style={flagVars(c.country)} data-testid={`other-${c.country}`}
                className="flag-accent flex min-h-14 w-full items-start gap-3 rounded-lg border border-slate-200 bg-white p-3 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600 dark:border-slate-600 dark:bg-slate-800 dark:focus-visible:ring-blue-300">
                <CountryFlag code={c.country} name={c.name} className="mt-1" />
                <span className="min-w-0">
                  <span className="flex flex-wrap items-center gap-x-2 text-sm font-semibold text-slate-900 dark:text-slate-100">{c.name}
                    <span className={`inline-flex items-center gap-1 text-xs font-medium ${SOFT}`}>{c.status === "ready" ? <Plus size={12} aria-hidden="true" /> : <Clock size={12} aria-hidden="true" />}{c.status === "ready" ? "Ready to set up" : "Preparing"}</span></span>
                  <span className={`block text-xs ${SOFT}`}>{c.reason}</span>
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

