import { shortDate } from "../../utils/dateText";
import { useEffect, useId, useState } from "react";
import { AlertTriangle, Building2, Clock, Plus } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";

import { Button, EmptyState, Field, Skeleton, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import {
  DefinitionList, InlineError, LoadMore, MUTED, PANEL, STRONG, TaxStatusBadge, formatDateTime, useCursorList,
} from "../tax-control-center/shared";
import CompanyDetails, { OwnDetails } from "../../components/CompanyDetails";
import CheckedAddress from "./CheckedAddress";
import { ReadyPanel, useReadyToInvoice } from "./ReadyToInvoice";
import AddressAssist, { Suggest } from "./AddressAssist";
import { countryName, suggestedTimezone } from "../../utils/geo";
import { emailProblem, nextShortCode, placeName, possibleDuplicate, postcodeField, stateName, suggestedLegalName, withCallingCode } from "../../utils/addressHelp";
import { phoneProblem } from "../../utils/phone-rules";
import { numberCheck, typeIsChecked } from "../../utils/companyNumbers";
import TestNumberNote from "../../components/TestNumberNote";
import useCapabilities from "../../hooks/useCapabilities";
import { LocationFields } from "./GeoFields";
import India2027Notice from "./IndiaNotice";
import MigrationPanel from "./MigrationPanel";
import { regimeIs } from "./regime";
import { AttentionColumn, CompanyCard, KpiStrip } from "./OverviewParts";
import { useCompaniesSetup, useOpenChanges } from "./setupProgress";
import { invoiceName } from "../../utils/companyLabel";
import { locationProblems, plainFieldErrors } from "../../utils/geo";
import {
  DecisionBar, SectionTitle, TenantEvidenceExport, isOrgAdmin, useLegalEntities, useTenantNames,
} from "./common";
import {
  createLegalEntity, getRegimeEligibility, listRegimeChanges, proposeRegimeChange,
  setDefaultLegalEntity, updateLegalEntity, applyCheckedName, withdrawRegimeChange,
} from "./governanceService";
import { getIssuingCompany, getKnownTowns } from "./smartHelpService";
import SmartReason from "../../components/SmartReason";

/* T1 Overview, T2 Legal entities and T5 Regime (ZB-TAX-ARCH-001 Phase 5b). */

export function LegacyNotice() {
  return (
    <p className="rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200">
      <strong>Legacy manual tax:</strong> invoices keep using your Tax Rates settings exactly as today. Nothing on these
      screens changes an invoice until a switch to Governed is proposed and approved by Zoiko's tax approver.
    </p>
  );
}

function useEligibility(entities) {
  const [byId, setById] = useState({});
  useEffect(() => {
    let cancelled = false;
    Promise.all(entities.map((e) => getRegimeEligibility(e.id).then((r) => [e.id, r]).catch(() => [e.id, null])))
      .then((pairs) => { if (!cancelled) setById(Object.fromEntries(pairs)); });
    return () => { cancelled = true; };
  }, [entities]);
  return byId;
}

// ── T1 Overview ─────────────────────────────────────────────────────────

// A seller entity is complete when it has a real legal name and a country. "NA", "Test" or an empty value are placeholders
// typed to get past the form; the Overview then says "Complete this entity" instead of showing them as the name.
export function entityIncomplete(e) {
  return !invoiceName(e?.legal_name) || !String(e?.country_code ?? "").trim() || String(e.country_code).trim().toLowerCase() === "na";
}
export function entityTitle(e) {
  const country = String(e?.country_code ?? "").trim();
  const name = String(e?.legal_name ?? "").trim();
  return `${name}${country ? ` (${country.toUpperCase()})` : ""}`;
}

/** The plain name for a card: the legal name once (no country, no "(default)"), or "Primary entity" / the entity code while incomplete. */
export function entityDisplayName(e) {
  const name = String(e?.legal_name ?? "").trim();
  if (!entityIncomplete(e)) return name;
  return invoiceName(name) || (e.is_default ? "Primary entity" : (e.entity_code || "Seller entity"));
}

/** "<legal name or 'Primary entity'> (default)". An incomplete entity never shows its placeholder ("NA") as a name. */
export function entityHeading(e) {
  if (!entityIncomplete(e)) return `${entityTitle(e)}${e.is_default ? " (default)" : ""}`;
  return `${invoiceName(e?.legal_name) || (e.is_default ? "Primary entity" : (e.entity_code || "Seller entity"))}${e.is_default ? " (default)" : ""}`;
}

export function OverviewScreen({ user, onHowItWorks }) {
  const { entities, error, loading } = useLegalEntities();
  const eligibility = useEligibility(entities);
  const setup = useCompaniesSetup();
  const open = useOpenChanges(entities);
  const missingCount = entities.filter(entityIncomplete).length;
  return (
    <div className="space-y-6" aria-labelledby="t1-title" role="region">
      <h2 id="t1-title" className="sr-only">Overview</h2>
      <KpiStrip entities={entities} entitiesLoading={loading} user={user} />
      <India2027Notice show={entities.some((e) => e.country_code === "IN")} />
      <InlineError message={error} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <section aria-labelledby="companies-title" className="min-w-0 space-y-4">
          <div>
            <h3 id="companies-title" className="text-[17px] font-semibold text-slate-900 dark:text-slate-50">Your companies</h3>
            <p className="text-[13px] text-slate-600 dark:text-slate-300">Each company's tax regime and the steps left to turn governed tax on.</p>
          </div>
          {loading && entities.length === 0 ? (
            <div role="status" aria-label="Loading companies" className="space-y-3"><Skeleton className="h-44 w-full rounded-2xl" /><Skeleton className="h-44 w-full rounded-2xl" /></div>
          ) : entities.length === 0 && !error ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white dark:border-slate-600 dark:bg-slate-900">
              <EmptyState icon={Building2} title="No companies yet"
                action={<Link to="/billing/tax/governance/entities" className="mt-3 inline-flex min-h-11 items-center rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800">Add a company</Link>}>
                Add the company that issues your invoices to start setting up tax.
              </EmptyState>
            </div>
          ) : (
            <>
              {setup.error ? (
                <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-900">
                  The setup steps could not be loaded. <button type="button" onClick={setup.reload} className="min-h-9 font-semibold underline">Retry</button>
                </p>
              ) : null}
              <ul className="space-y-4">
                {entities.map((e) => (
                  <CompanyCard key={e.id} entity={e} name={entityDisplayName(e)} incomplete={entityIncomplete(e)} setup={setup.byId?.[e.id]} open={open[e.id]} eligibility={eligibility[e.id]} />
                ))}
              </ul>
            </>
          )}
        </section>
        <aside aria-label="Tax overview side panel"><AttentionColumn missingCount={missingCount} user={user} onHowItWorks={onHowItWorks} /></aside>
      </div>
    </div>
  );
}

// ── T2 Legal entities ───────────────────────────────────────────────────

const ENTITY_FIELDS = ["entity_code", "legal_name", "country_code", "subdivision_code", "timezone",
                       "address_line1", "city", "postal_code", "primary_tax_id", "contact_email", "contact_phone"];
const CONTACT_FIELDS = ["contact_email", "contact_phone"];      // optional; can be emptied again
export const LEGAL_FORM_OPTIONS = [{ value: "", label: "Not set" }, { value: "company", label: "Limited company" }, { value: "llp", label: "LLP" },
                                   { value: "partnership", label: "Partnership" }, { value: "sole_trader", label: "Sole trader" }, { value: "other", label: "Other" }];
/** These trade under a plain name, so a registered ending such as "Ltd" is not suggested. */
export const plainNameForm = (form) => ["sole_trader", "partnership", "other"].includes(form);

/** Item 319: typed once, in the registration. */
export const FromRegistration = () => <span className="ml-1 inline-flex rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700">From registration</span>;

function EntityFormModal({ open, existing, entities = [], onClose, onDone }) {
  const base = useId();
  const [form, setForm] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [towns, setTowns] = useState([]);
  useEffect(() => { if (open) getKnownTowns().then(setTowns); }, [open]);
  const [checking, setChecking] = useState(false);              // item 211: a new company is read once more before it is added
  useEffect(() => {
    if (open) {
      setError(null); setFieldErrors({}); setChecking(false);
      setForm({ ...Object.fromEntries(ENTITY_FIELDS.map((f) => [f, f === "primary_tax_id" ? "" : (existing?.[f] ?? "")])), aggregate_turnover_band: existing?.aggregate_turnover_band || "unknown",
                legal_form: existing?.legal_form || "" });
    }
  }, [open, existing]);
  const submit = async () => {
    setError(null);
    // A value already saved on this entity is not re-checked; only a changed one has to be on the list.
    const problems = Object.fromEntries(Object.entries(locationProblems(form)).filter(([k]) => !existing || form[k] !== existing[k]));
    setFieldErrors(problems);
    if (Object.keys(problems).length) { setError("Check the highlighted fields."); return; }
    if (!existing && !checking) { setChecking(true); return; }
    setBusy(true);
    const body = Object.fromEntries(Object.entries(form).filter(([, v]) => v !== ""));
    CONTACT_FIELDS.forEach((f) => { if (existing?.[f] && !String(form[f] ?? "").trim()) body[f] = null; });
    if (form.country_code !== "IN" || form.aggregate_turnover_band === (existing?.aggregate_turnover_band || "unknown")) delete body.aggregate_turnover_band;   // sent only when India and changed
    if (existing?.legal_form && !form.legal_form) body.legal_form = null;     // the legal form can be emptied again
    try {
      onDone(existing ? await updateLegalEntity(existing.id, { ...body, expected_version: existing.version })
        : await createLegalEntity(body));
    } catch (err) {
      const { _form, ...perField } = plainFieldErrors(err);
      setChecking(false);                                       // back to the fields: the message names what to change
      setFieldErrors(perField);
      setError(_form || (Object.keys(perField).length ? "Check the highlighted fields." : "Couldn't save the entity."));
    } finally {
      setBusy(false);
    }
  };
  const set = (patch) => setForm((v) => ({ ...v, ...patch }));
  const labels = { entity_code: "Entity code", legal_name: "Legal name", country_code: "Country",
                   subdivision_code: "State / province", timezone: "Timezone", address_line1: "Street address",
                   city: "Town or city", postal_code: "Postcode", primary_tax_id: "Primary tax ID",
                   contact_email: "Contact email (optional)", contact_phone: "Contact phone (optional)" };
  // Items 208 to 211: suggestions beside the field; nothing changes until the button is pressed and nothing stops the save.
  const others = entities.filter((e) => e.id !== existing?.id);
  const codes = others.map((e) => e.entity_code).filter(Boolean);
  const country = form.country_code;
  const codeTaken = codes.some((c) => c.toUpperCase() === String(form.entity_code || "").trim().toUpperCase());
  const nextCode = country && !existing ? nextShortCode(country, codes) : null;
  const twin = !existing && possibleDuplicate(form.legal_name || "", others);
  const fullName = !existing && country && !plainNameForm(form.legal_form) ? suggestedLegalName(form.legal_name || "", country) : null;
  const phoneBad = form.contact_phone && form.contact_phone !== existing?.contact_phone ? phoneProblem(form.contact_phone, { country: countryName(country) }) : null;
  const prefixed = country ? withCallingCode(form.contact_phone || "", country) : null;
  const emailBad = emailProblem(form.contact_email);
  const { testOrganization } = useCapabilities();
  const taxId = numberCheck({ value: form.primary_tax_id, testOrganization, state: form.subdivision_code,
                              country: typeIsChecked(existing?.primary_tax_id_type, country) ? country : "" });        // item 381
  const notes = {
    primary_tax_id: <TestNumberNote check={taxId} />,
    legal_name: <>
      {twin ? <Suggest warn>You already have {twin.legal_name}. Add a second one only if it is another company.</Suggest> : null}
      {fullName ? <Suggest action={`Use "${fullName}"`} onClick={() => set({ legal_name: fullName })}>Type the name as registered.</Suggest> : null}
    </>,
    entity_code: codeTaken ? <Suggest warn action={nextCode ? `Use ${nextCode}` : undefined} onClick={() => set({ entity_code: nextCode })}>This code is already used.</Suggest>
      : nextCode && !form.entity_code ? <Suggest action={`Use ${nextCode}`} onClick={() => set({ entity_code: nextCode })}>It is part of your invoice numbers.</Suggest> : null,
    contact_email: emailBad ? <Suggest warn>{emailBad}</Suggest> : null,
    contact_phone: phoneBad ? <Suggest warn>{phoneBad}</Suggest>
      : prefixed ? <Suggest action={`Use ${prefixed}`} onClick={() => set({ contact_phone: prefixed })}>Add the country code.</Suggest> : null,
  };
  const textField = (f) => (
    <Field key={f} label={labels[f]} htmlFor={`${base}-${f}`} required={!existing && (f === "entity_code" || f === "legal_name")} error={(f === "primary_tax_id" && taxId.problem) || fieldErrors[f]}>
      <input id={`${base}-${f}`} autoComplete="off" aria-invalid={f === "primary_tax_id" && taxId.problem ? true : undefined} className={FORM_CONTROL_CLASS}
             placeholder={f === "primary_tax_id" && existing?.primary_tax_id ? `${existing.primary_tax_id} (leave blank to keep)` : undefined}
             required={!existing && (f === "entity_code" || f === "legal_name")}
             {...(f === "postal_code" ? postcodeField(form[f] ?? "", country, (v) => set({ [f]: v })) : { value: form[f] ?? "", onChange: (e) => set({ [f]: e.target.value }) })} />
      {notes[f]}
    </Field>
  );
  if (open && checking) {
    const rows = [["Legal name", form.legal_name], ["Legal form", form.legal_form ? LEGAL_FORM_OPTIONS.find((o) => o.value === form.legal_form)?.label : ""], ["Entity code", form.entity_code], ["Street address", form.address_line1], ["Town or city", form.city],
      ["State / province", stateName(country, form.subdivision_code)], ["Postcode", form.postal_code],
      ["Country", countryName(country)], ["Timezone", form.timezone], ["Primary tax ID", form.primary_tax_id], ["Contact email", form.contact_email],
      ["Contact phone", form.contact_phone]].filter(([, v]) => String(v || "").trim());
    return (
      <FormModal key="check" open onClose={onClose} onSubmit={submit} busy={busy} error={error} size="lg" icon={Plus} title="Check the new company" submitLabel="Add entity"
                 description="The name, address and contact details are printed on every invoice of this company.">
        <dl data-testid="entity-summary" className="grid gap-x-4 gap-y-1 text-sm sm:grid-cols-[10rem_1fr]">
          {rows.map(([k, v]) => (
            <div key={k} className="contents"><dt className="text-slate-600 dark:text-slate-300">{k}</dt>
              <dd className="mb-1 break-words font-medium text-slate-900 dark:text-slate-50 sm:mb-0">{v}</dd></div>
          ))}
        </dl>
        {twin ? <p className="mt-3 text-sm font-medium text-amber-900 dark:text-amber-200">You already have {twin.legal_name}. Add a second one only if it is another company.</p> : null}
        <Button className="mt-4" disabled={busy} onClick={() => { setError(null); setChecking(false); }}>Change something</Button>
      </FormModal>
    );
  }
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={error} size="lg" icon={Plus}
               title={existing ? `Edit ${existing.entity_code}` : "Add a seller entity"}
               submitLabel={existing ? "Save changes" : "Check and add"} submitDisabled={Boolean(taxId.problem)}
               description="The tax regime is changed on the Regime screen, never here.">
      <FormGrid>
        {["entity_code", "legal_name"].map((f) => textField(f))}
        <Field label="Legal form" htmlFor={`${base}-legal_form`}
               hint="A sole trader or partnership may trade under a plain name. A limited company or LLP needs its registered name, for example with Ltd or LLP.">
          <Select id={`${base}-legal_form`} value={form.legal_form || ""} onChange={(val) => set({ legal_form: val })} placeholder=""
                  options={LEGAL_FORM_OPTIONS} />
        </Field>
        <LocationFields base={base} form={form} set={set} errors={fieldErrors} countryLabel="Country" />
        {["address_line1", "city", "postal_code"].map((f) => textField(f))}
        <AddressAssist company className="sm:col-span-2" towns={towns} address={{ line1: form.address_line1, city: form.city, subdivision_code: form.subdivision_code, postal_code: form.postal_code, country_code: country }}
          onApply={({ line1, country_code: _cc, ...patch }) => set(line1 === undefined ? patch : { address_line1: line1, ...patch })} />
        {existing?.tax_id_from_registration ? (
          <Field label={labels.primary_tax_id} htmlFor={`${base}-primary_tax_id`}>
            <input id={`${base}-primary_tax_id`} readOnly className={`${FORM_CONTROL_CLASS} bg-slate-50`} value={existing.primary_tax_id || ""} aria-describedby={`${base}-from-reg`} />
            <span id={`${base}-from-reg`} className="mt-1 block text-xs text-slate-600 dark:text-slate-300"><FromRegistration /> To change it, record a new registration in Tax governance.</span>
          </Field>
        ) : textField("primary_tax_id")}
        {CONTACT_FIELDS.map((f) => textField(f))}
        <p className="text-xs text-slate-600 dark:text-slate-300 sm:col-span-2">
          The contact email and phone are printed on this company's invoices, quotations and emails. If they are empty, none are
          printed for a further company. The default company on manual tax prints the contact details from Billing settings.
        </p>
        {form.country_code === "IN" && (
          <>
            <Field label="Aggregate turnover, previous financial year" htmlFor={`${base}-band`}
                   hint="Used to decide how many digits your service SAC needs. 6 digits always work. 4 digits are accepted only for a company up to Rs 5 crore (Notification 78/2020-CT), and only when Zoiko has turned this on for your organization. Zoiko sends 6-digit SAC codes on e-invoices.">
              <Select id={`${base}-band`} value={form.aggregate_turnover_band || "unknown"}
                      onChange={(val) => setForm((v) => ({ ...v, aggregate_turnover_band: val }))} placeholder=""
                      options={[{ value: "unknown", label: "Not set (6-digit SAC)" }, { value: "upto_5cr", label: "Up to Rs 5 crore" },
                                { value: "above_5cr", label: "More than Rs 5 crore" }]} />
            </Field>
            <div className="sm:col-span-2"><India2027Notice /></div>
          </>
        )}
      </FormGrid>
    </FormModal>
  );
}

/** Item 255: which company new invoices use, in one line. */
export function defaultHelp(issuing) {
  const others = (issuing?.countries || []).map((c) => `customers in ${c.country} can use ${c.code || c.company}`);
  const tail = others.length ? `; ${others.join(", ")}` : "";
  return `Used when the customer has no "Billed by"${tail}.`;
}

/** Item 254: a company with no timezone, and the one its state or country suggests. Saved only when the admin presses it. */
function NoTimezone({ entity, admin, busy, onUse }) {
  const zone = suggestedTimezone(entity.country_code, entity.subdivision_code);
  return (
    <span className="flex flex-wrap items-center gap-2" data-testid="no-timezone">
      <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-xs font-semibold text-amber-900"><Clock size={12} aria-hidden="true" />No timezone</span>
      {admin && zone ? <Button size="sm" loading={busy} onClick={() => onUse(entity, zone)}>Use {zone}</Button>
        : <span className={`text-xs ${MUTED}`}>Choose one with Edit: it decides the date of an invoice.</span>}
    </span>
  );
}

export function EntitiesScreen({ user }) {
  const [reload, setReload] = useState(0);
  const { entities, error } = useLegalEntities(reload);
  const [form, setForm] = useState(null);
  const [busy, setBusy] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [issuing, setIssuing] = useState(null);
  const ready = useReadyToInvoice(reload);
  useEffect(() => {
    let on = true;
    getIssuingCompany().then((r) => on && setIssuing(r)).catch(() => {});       // only help: the list works without it
    return () => { on = false; };
  }, [reload]);
  const admin = isOrgAdmin(user?.role);
  const saveTimezone = async (e, timezone) => {
    setBusy(`tz-${e.id}`);
    setActionError(null);
    try { await updateLegalEntity(e.id, { timezone, expected_version: e.version }); setReload((n) => n + 1); }
    catch (err) { setActionError(err?.message || "Couldn't save the timezone."); }
    finally { setBusy(null); }
  };
  const takeCheckedName = async (e) => {                             // item 327: one click, written to the audit log
    setBusy(`name-${e.id}`);
    setActionError(null);
    try { await applyCheckedName(e.id, e.name_as_checked.name); setReload((n) => n + 1); }
    catch (err) { setActionError(err?.message || "Couldn't change the name."); }
    finally { setBusy(null); }
  };
  const makeDefault = async (e) => {
    setBusy(e.id);
    setActionError(null);
    try { await setDefaultLegalEntity(e.id); setReload((n) => n + 1); }
    catch (err) { setActionError(err?.message || "Couldn't change the default."); }
    finally { setBusy(null); }
  };
  return (
    <section className={PANEL} aria-labelledby="t2-title">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <SectionTitle id="t2-title" title="Legal entities">The legal entities that issue your invoices. On an invoice or in a form each one is called the "seller entity". Organization admins manage them.</SectionTitle>
        {admin && <Button variant="primary" size="sm" icon={Plus} onClick={() => setForm({ existing: null })}>Add entity</Button>}
      </div>
      <InlineError message={error || actionError} />
      {(issuing?.warnings || []).map((w) => (
        <p key={w} role="note" data-testid="issuing-warning" className="mb-3 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950">
          <AlertTriangle size={15} aria-hidden="true" className="mt-0.5 shrink-0" /><span>{w}</span>
        </p>
      ))}
      <ul className="space-y-3">
        {entities.map((e) => (
          <li key={e.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className={`font-semibold ${STRONG}`}>{e.entity_code} — {e.legal_name}</span>
              <TaxStatusBadge status={e.tax_regime} />
            </div>
            {e.name_as_checked && (
              <div data-testid={`checked-name-${e.id}`} className="mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950">
                <span>{e.name_as_checked.place} shows this company as “{e.name_as_checked.name}” (checked on {shortDate(e.name_as_checked.checked_on)}).</span>
                {admin && <Button size="sm" loading={busy === `name-${e.id}`} onClick={() => takeCheckedName(e)}>Use the name as {e.name_as_checked.place} shows it</Button>}
              </div>
            )}
            <CheckedAddress entity={e} admin={admin} onDone={() => setReload((n) => n + 1)} />
            {e.is_default ? <CompanyDetails entityId={e.id} admin={admin} reload={reload} onDone={() => setReload((n) => n + 1)} /> : <OwnDetails />}
            <DefinitionList rows={[
              ["Legal form", (LEGAL_FORM_OPTIONS.find((o) => o.value === (e.legal_form || "")) || LEGAL_FORM_OPTIONS[0]).label],
              ["Country", placeName(e.country_code, e.subdivision_code) || null],
              ["Timezone", e.timezone || <NoTimezone entity={e} admin={admin} busy={busy === `tz-${e.id}`} onUse={saveTimezone} />], ["Primary tax ID", e.tax_id_from_registration ? <span key="t">{e.primary_tax_id} <FromRegistration /></span> : e.primary_tax_id],
              ...(e.country_code === "IN" ? [["Aggregate turnover", { upto_5cr: "Up to Rs 5 crore", above_5cr: "More than Rs 5 crore" }[e.aggregate_turnover_band] || "Not set"]] : []),
              ["Default issuing entity", <span key="d">{e.is_default ? "Yes" : "No"}{e.is_default ? <span className={`block text-xs font-normal ${MUTED}`}>{defaultHelp(issuing)}</span> : null}</span>],
            ]} />
            {admin && (
              <div className="mt-2 flex flex-wrap gap-2">
                <Button size="sm" onClick={() => setForm({ existing: e })}>Edit</Button>
                {!e.is_default && <Button size="sm" loading={busy === e.id} onClick={() => makeDefault(e)}>Make default</Button>}
              </div>
            )}
            {(ready.items || []).filter((i) => i.entity_id === e.id).map((i) => <div key={i.entity_id} className="mt-3"><ReadyPanel item={i} folded={i.ready} /></div>)}
          </li>
        ))}
      </ul>
      <EntityFormModal open={Boolean(form)} existing={form?.existing} entities={entities} onClose={() => setForm(null)}
                       onDone={() => { setForm(null); setReload((n) => n + 1); }} />
    </section>
  );
}

// ── T5 Regime ───────────────────────────────────────────────────────────

/** Why a company can't switch yet, in one line, with the way to fix it (items 69 and 70). */
function NotQualified({ entity, eligibility, id }) {
  return (
    <p id={id} className="text-sm text-amber-900 dark:text-amber-200" data-testid="not-qualified">
      {eligibility.unmet_conditions?.[0] || "This company doesn't qualify for governed tax yet."}{" "}
      <Link to={setupLink(entity)} className="font-semibold underline">Request an activation for this company in Set up a country</Link>
    </p>
  );
}

function RegimeProposeModal({ open, entity, eligibility, onClose, onDone }) {
  const id = useId();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const target = regimeIs(entity?.tax_regime, "GOVERNED") ? "LEGACY_MANUAL" : "GOVERNED";
  const blocked = target === "GOVERNED" && eligibility && !eligibility.would_qualify;
  useEffect(() => { if (open) { setReason(""); setError(null); } }, [open]);
  const submit = async () => {
    setBusy(true);
    setError(null);
    try { onDone(await proposeRegimeChange(entity.id, { tax_regime: target, reason: reason || undefined })); }
    catch (err) { setError(err?.message || "Couldn't propose the change."); }
    finally { setBusy(false); }
  };
  return (
    <FormModal open={open} onClose={onClose} onSubmit={submit} busy={busy} error={error} icon={AlertTriangle}
               title={`Propose switching ${entity ? entityDisplayName(entity) : ""} to ${target === "GOVERNED" ? "governed" : "manual"} tax`}
               submitLabel="Propose switch" submitDisabled={Boolean(blocked)}
               description="Zoiko's tax approver must approve it; nothing changes until then.">
      <div role="note" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200">
        <p className="flex items-start gap-1.5 font-semibold"><AlertTriangle size={15} className="mt-0.5 shrink-0" aria-hidden="true" />When it is approved:</p>
        <ul className="mt-1 list-disc pl-6">
          <li>open draft invoices' tax quotes go stale and must be re-quoted before issue;</li>
          <li>invoices already issued never change.</li>
        </ul>
      </div>
      {blocked && <NotQualified entity={entity} eligibility={eligibility} />}
      <Field label="Reason" htmlFor={id} hint="Recorded with the proposal.">
        <textarea id={id} rows={2} className={FORM_CONTROL_CLASS} value={reason} onChange={(e) => setReason(e.target.value)} />
        <SmartReason ask={open && entity ? { action: "request", type: "regime_change", ids: [entity.id], mode: target } : null} value={reason} onPick={setReason} />
      </Field>
    </FormModal>
  );
}

const setupLink = (e) => `/billing/tax/governance/country-setup?country=${encodeURIComponent(e?.country_code || "")}&entity=${e?.id ?? ""}`;

export function RegimeScreen({ user }) {
  const [reload, setReload] = useState(0);
  const { entities, error } = useLegalEntities(reload);
  const eligibility = useEligibility(entities);
  // ?entity= is the company whose card was clicked on the Overview (item 68).
  const [params, setParams] = useSearchParams();
  const entityId = params.get("entity") || "";
  const setEntityId = (v) => setParams((p) => { const n = new URLSearchParams(p); n.set("entity", String(v)); return n; }, { replace: true });
  const entity = entities.find((e) => String(e.id) === entityId) || entities[0];
  const changes = useCursorList(({ cursor }) => listRegimeChanges({ seller_entity_id: entity?.id, cursor }), [entity?.id, reload]);
  const [proposing, setProposing] = useState(false);
  const nameOf = useTenantNames();
  const el = entity ? eligibility[entity.id] : null;
  const open = changes.items.some((c) => c.status === "PROPOSED");
  const governed = regimeIs(entity?.tax_regime, "GOVERNED");
  const notQualified = !governed && Boolean(el) && !el.would_qualify;
  const checking = !governed && entity != null && !(entity.id in eligibility);
  return (
    <section className={PANEL} aria-labelledby="t5-title">
      <SectionTitle id="t5-title" title="Regime">
        Switching between legacy manual and governed tax needs two people, in either direction.
      </SectionTitle>
      <InlineError message={error || changes.error} />
      <div className="mb-3 max-w-sm">
        <Field label="Company" htmlFor="t5-entity">
          <Select id="t5-entity" value={entity?.id ?? ""} onChange={setEntityId} placeholder=""
                  options={entities.map((e) => ({ value: e.id, label: `${entityDisplayName(e)} (${e.entity_code})` }))} />
        </Field>
      </div>
      {entity && (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <span className={`text-sm ${STRONG}`}>Current regime:</span><TaxStatusBadge status={entity.tax_regime} />
          </div>
          <div className="mt-3">
            <p className={`text-sm font-semibold ${STRONG}`}>Eligibility for governed tax</p>
            {el == null ? <p className={`text-sm ${MUTED}`}>Checking…</p> : el.would_qualify ? (
              <p className="text-sm text-emerald-800 dark:text-emerald-200">Qualifies: {el.backing_activations.length} activation(s) back it.</p>
            ) : isOrgAdmin(user?.role) && notQualified && el.unmet_conditions.length <= 1 ? (
              <p className={`text-sm ${MUTED}`}>Not yet.</p>
            ) : (
              <ul className="mt-1 list-disc pl-5 text-sm text-amber-900 dark:text-amber-200">
                {el.unmet_conditions.map((c) => <li key={c}>{c}</li>)}
              </ul>
            )}
          </div>
          {isOrgAdmin(user?.role) && (
            <div className="mt-3">
              <Button variant="primary" size="sm" disabled={open || notQualified || checking} onClick={() => setProposing(true)}
                      aria-describedby={open ? "t5-open" : notQualified ? "t5-why" : undefined}>
                {governed ? "Propose switch to legacy manual" : "Propose switch to governed"}
              </Button>
              {open && <p id="t5-open" className={`mt-1 text-xs ${MUTED}`}>A regime change is already awaiting a decision.</p>}
              {!open && notQualified && <div className="mt-1"><NotQualified id="t5-why" entity={entity} eligibility={el} /></div>}
            </div>
          )}
          <MigrationPanel key={entity.id} entity={entity} user={user} />
          <h3 className={`mt-5 mb-2 text-sm font-bold ${STRONG}`}>Regime changes</h3>
          <ul className="space-y-2">
            {changes.items.map((c) => (
              <li key={c.id} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className={`text-sm font-semibold ${STRONG}`}>{c.from_regime} → {c.to_regime}</span>
                  <TaxStatusBadge status={c.status} />
                </div>
                <p className={`text-xs ${MUTED}`}>
                  Proposed by {nameOf(c.proposed_by)} · {formatDateTime(c.created_at)}
                  {c.approved_by ? ` · decided by Zoiko tax approval` : ""}{c.decision_reason ? ` · decision: ${c.decision_reason}` : ""}{c.reason ? ` · ${c.reason}` : ""}
                </p>
                <DecisionBar user={user} record={c} proposerId={c.proposed_by} noun="regime change" zoikoApproval
                             withdraw={withdrawRegimeChange} withdrawRoles={["org_admin"]}
                             onDone={() => setReload((n) => n + 1)} />
                <TenantEvidenceExport user={user} kind="regime_change" id={c.id} />
              </li>
            ))}
          </ul>
          <LoadMore list={changes} noun="changes" />
        </>
      )}
      <RegimeProposeModal open={proposing} entity={entity} eligibility={el} onClose={() => setProposing(false)}
                          onDone={() => { setProposing(false); setReload((n) => n + 1); }} />
    </section>
  );
}
