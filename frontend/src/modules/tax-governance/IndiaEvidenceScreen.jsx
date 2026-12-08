import { useCallback, useEffect, useState } from "react";
import { Lock } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, Select } from "../../components/billing-ui";
import { InlineError, MUTED, PANEL, STRONG, humanize } from "../tax-control-center/shared";
import { fetchAllPages } from "../tax-control-center/taxRegistryService";
import { SectionTitle } from "./common";
import { SearchPicker } from "./EvidenceScreens";
import { createIndiaEvidence, listIndiaEvidence, listLegalEntities, searchCustomers } from "./governanceService";
import { canReadTaxReports } from "./ReportsScreen";

/* India supply evidence: LUT/bond (seller), foreign-currency receipt (invoice), SEZ authorisation and OIDAR buyer
 * status (customer). RECORDING ONLY: no tax rule reads these values yet. Export, SEZ and OIDAR supplies stay held
 * (INDIA_*_RULES_NOT_APPROVED) until the Tax Lead approves the rules. Org admins and finance approvers only. */

const KINDS = {
  LUT_BOND: { label: "LUT / bond", subject: "seller", fields: ["reference", "valid_from", "valid_to"] },
  FOREIGN_CURRENCY_RECEIPT: { label: "Foreign-currency receipt", subject: "invoice", fields: ["reference", "currency", "amount"] },
  SEZ_AUTHORISATION: { label: "SEZ authorisation", subject: "customer", fields: ["reference"] },
  OIDAR_BUYER_STATUS: { label: "OIDAR buyer status", subject: "customer", fields: ["buyer_status"] },
};
const LABEL = { reference: "Reference number", valid_from: "Valid from", valid_to: "Valid to", currency: "Currency (not INR)", amount: "Amount received", buyer_status: "Buyer status" };

export function IndiaEvidenceScreen({ user }) {
  if (!canReadTaxReports(user?.role)) {
    return (
      <section className={PANEL} aria-labelledby="ie-title">
        <SectionTitle id="ie-title" title="India evidence" />
        <p className={`flex items-start gap-2 text-sm ${MUTED}`}><Lock size={15} className="mt-0.5 shrink-0" aria-hidden="true" />
          India evidence is available to organization admins and finance approvers.</p>
      </section>
    );
  }
  return <Body />;
}

function Body() {
  const [items, setItems] = useState(null);
  const [entities, setEntities] = useState([]);
  const [error, setError] = useState(null);
  const [kind, setKind] = useState("LUT_BOND");
  const [form, setForm] = useState({});
  const [subject, setSubject] = useState(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    try { setItems((await listIndiaEvidence()).items); } catch (e) { setError(e?.message || "Couldn't load the evidence."); }
  }, []);
  useEffect(() => { load(); fetchAllPages(listLegalEntities).then(setEntities).catch(() => setEntities([])); }, [load]);
  const spec = KINDS[kind];
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setError(null);
    const body = { kind, ...Object.fromEntries(Object.entries(form).filter(([, v]) => v !== "" && v != null)) };
    if (spec.subject === "seller") body.seller_entity_id = Number(subject);
    if (spec.subject === "customer") body.customer_id = subject?.id;
    if (spec.subject === "invoice") body.invoice_id = Number(subject);
    try { await createIndiaEvidence(body); setForm({}); setSubject(null); await load(); }
    catch (err) { setError(err?.message || "The record could not be saved."); } finally { setBusy(false); }
  };
  return (
    <section className={`${PANEL} space-y-4`} aria-labelledby="ie-title">
      <SectionTitle id="ie-title" title="India evidence">
        Record the evidence India export, SEZ and OIDAR supplies will need. Recording changes no tax: those invoices stay held until the Tax Lead approves the rules.
      </SectionTitle>
      <InlineError message={error} />
      <form onSubmit={submit} className="space-y-3 rounded-xl border border-slate-200 p-3 dark:border-slate-700" aria-label="Record India evidence">
        <Field label="Kind" htmlFor="ie-kind">
          <Select id="ie-kind" value={kind} onChange={(v) => { setKind(v); setForm({}); setSubject(null); }}
                  options={Object.entries(KINDS).map(([value, k]) => ({ value, label: k.label }))} />
        </Field>
        {spec.subject === "seller" && (
          <Field label="Seller entity" htmlFor="ie-seller">
            <Select id="ie-seller" value={subject || ""} onChange={setSubject} placeholder="Choose…"
                    options={entities.map((en) => ({ value: String(en.id), label: en.legal_name || en.entity_code }))} />
          </Field>
        )}
        {spec.subject === "customer" && (
          subject ? <p className={`text-sm ${STRONG}`}>Customer: {subject.display_name || subject.company_name || `#${subject.id}`}{" "}
            <Button size="sm" onClick={() => setSubject(null)}>Change</Button></p>
            : <SearchPicker label="Customer" search={searchCustomers} describe={(c) => c.display_name || c.company_name || `Customer #${c.id}`} onPick={setSubject} />
        )}
        {spec.subject === "invoice" && (
          <Field label="Invoice ID" htmlFor="ie-invoice">
            <input id="ie-invoice" className={FORM_CONTROL_CLASS} inputMode="numeric" value={subject || ""} onChange={(e) => setSubject(e.target.value)} />
          </Field>
        )}
        {spec.fields.map((f) => (
          <Field key={f} label={LABEL[f]} htmlFor={`ie-${f}`}>
            {f === "buyer_status" ? (
              <Select id={`ie-${f}`} value={form[f] || ""} onChange={(v) => setForm({ ...form, [f]: v })} placeholder="Choose…"
                      options={[{ value: "UNREGISTERED", label: "Unregistered" }, { value: "REGISTERED", label: "Registered" }]} />
            ) : (
              <input id={`ie-${f}`} className={FORM_CONTROL_CLASS} type={f.startsWith("valid") ? "date" : "text"} value={form[f] || ""}
                     onChange={(e) => setForm({ ...form, [f]: e.target.value })} />
            )}
          </Field>
        ))}
        <Button type="submit" loading={busy}>Record evidence</Button>
      </form>
      {items === null ? <p className={`text-sm ${MUTED}`}>Loading…</p> : items.length === 0
        ? <p className={`text-sm ${MUTED}`}>No India evidence recorded yet.</p> : (
          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-sm">
              <caption className="sr-only">Recorded India evidence</caption>
              <thead><tr className={`border-b border-slate-200 text-xs uppercase dark:border-slate-700 ${MUTED}`}>
                {["Kind", "Subject", "Reference / status", "Valid", "Recorded"].map((h) => <th key={h} scope="col" className="px-2 py-2 font-semibold">{h}</th>)}</tr></thead>
              <tbody>
                {items.map((r) => (
                  <tr key={r.id} className="border-b border-slate-100 dark:border-slate-800">
                    <td className={`px-2 py-2 ${STRONG}`}>{humanize(r.kind)}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{r.customer_id ? `Customer #${r.customer_id}` : r.seller_entity_id ? `Seller #${r.seller_entity_id}` : `Invoice #${r.invoice_id}`}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{r.reference || r.buyer_status || "—"}{r.amount ? ` · ${r.amount} ${r.currency}` : ""}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{r.valid_from ? `${r.valid_from} to ${r.valid_to}` : "—"}</td>
                    <td className={`px-2 py-2 ${STRONG}`}>{(r.created_at || "").slice(0, 10)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
    </section>
  );
}
