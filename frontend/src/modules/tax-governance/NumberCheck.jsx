import { useId, useState } from "react";

import DateInput from "../../components/DateInput";
import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal, Select } from "../../components/billing-ui";
import { shortDate } from "../../utils/dateText";
import { MUTED, STRONG } from "../tax-control-center/shared";
import { recordNumberCheck } from "./smartHelpService";
import { CHECK_DAY_WARNING } from "./registrationDate";

/* Item 245: a person looked the number up at HMRC or ABN Lookup and records what the page showed, with a screenshot or PDF.
 * The app calls nobody. Where the organization has a Finance Approver, the record waits for them. */

const PLACE = { GB: "HMRC's VAT number checker", AU: "ABN Lookup" };
const RESULTS = [{ value: "valid", label: "The number is valid" }, { value: "not_valid", label: "The number is not valid" }, { value: "review", label: "Unclear: needs another look" }];
export const placeOf = (r) => PLACE[String(r.country_code || r.jurisdiction_code || "").split("-")[0]] || null;

export function CheckForm({ registration, onClose, onDone }) {
  const id = useId();
  const today = new Date().toISOString().slice(0, 10);
  const [form, setForm] = useState({ checked_on: today, result: "", name: "", address: "", file: null });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (patch) => setForm((f) => ({ ...f, ...patch }));
  const submit = async () => {
    if (!form.result) { setError("Choose what the page showed."); return; }
    if (!form.file) { setError("Add a screenshot or a PDF of the page."); return; }
    setBusy(true); setError(null);
    try { await recordNumberCheck(registration.id, form); onDone(); } catch (e) { setError(e?.message || "The check could not be saved."); } finally { setBusy(false); }
  };
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={error} title={`Record a check of ${registration.registration_number}`} submitLabel="Save the check"
      description={`Look the number up on ${placeOf(registration)} yourself, then write down what the page showed. The app does not look it up for you.`}>
      <FormGrid>
        <Field label="Day of the check" htmlFor={`${id}-d`} required><DateInput id={`${id}-d`} className={FORM_CONTROL_CLASS} value={form.checked_on} max={today} required onChange={(e) => set({ checked_on: e.target.value })} />
          {form.checked_on && form.checked_on === registration.valid_from ? <p role="status" className="mt-1 text-xs font-medium text-amber-900">The registration is recorded as starting on this same day. {CHECK_DAY_WARNING}. Look at the certificate.</p> : null}</Field>
        <Field label="What the page showed" htmlFor={`${id}-r`} required><Select id={`${id}-r`} value={form.result} placeholder="Choose…" options={RESULTS} onChange={(result) => set({ result })} /></Field>
        <Field label="Name shown" htmlFor={`${id}-n`} required={form.result === "valid"}><input id={`${id}-n`} autoComplete="off" className={FORM_CONTROL_CLASS} maxLength={255} value={form.name} onChange={(e) => set({ name: e.target.value })} /></Field>
        <Field label="Address shown (optional)" htmlFor={`${id}-a`}><input id={`${id}-a`} autoComplete="off" className={FORM_CONTROL_CLASS} maxLength={500} value={form.address} onChange={(e) => set({ address: e.target.value })} /></Field>
        <div className="sm:col-span-2"><Field label="Screenshot or PDF" htmlFor={`${id}-f`} required><input id={`${id}-f`} type="file" accept="application/pdf,image/png,image/jpeg" className={FORM_CONTROL_CLASS} onChange={(e) => set({ file: e.target.files?.[0] || null })} /></Field></div>
      </FormGrid>
    </FormModal>
  );
}

const words = (c, place) => `${c.place || place} on ${shortDate(c.checked_on)}: ${RESULTS.find((x) => x.value === c.result)?.label.toLowerCase()}${c.name ? `, ${c.name}` : ""}${c.address ? `, ${c.address}` : ""}. File: ${c.filename}`;
// Item 326: a check recorded while the new registration waited has its own decision, and stays as history when nothing came of it.
const BESIDE = { waiting: "This check waits for your Finance Approver, separately from the registration.", rejected: "Your Finance Approver rejected this check. It is kept as history.",
  registration_rejected: "The registration was rejected. This check is kept as history." };

export default function NumberCheck({ registration: r, canRecord, onDone }) {
  const [open, setOpen] = useState(false);
  const place = placeOf(r);
  if (!place) return null;
  const c = r.number_check;
  const beside = r.number_check_beside;
  // A new registration that waits can be checked meanwhile; a waiting change, a waiting check or a rejected registration can't.
  const isNew = r.status === "PENDING";
  const mayRecord = beside?.state !== "waiting" && (isNew ? r.check_state !== "rejected" : r.check_state !== "pending");
  return (
    <div className="mt-2 flex flex-wrap items-center gap-2 text-xs" data-testid={`number-check-${r.id}`}>
      {c ? <p className={STRONG}>Checked at {words(c, place)}</p>
        : beside ? null : <p className={MUTED}>No check at {place} is recorded.</p>}
      {beside && <p className={STRONG}>Looked up at {words(beside, place)} <span className="font-medium text-amber-900 dark:text-amber-200">{BESIDE[beside.state]}</span></p>}
      {canRecord && mayRecord && <Button size="sm" onClick={() => setOpen(true)}>{c ? "Record a new check" : "Record a check"}</Button>}
      {open && <CheckForm registration={r} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onDone(); }} />}
    </div>
  );
}
