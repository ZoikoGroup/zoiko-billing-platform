import { useId, useState } from "react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "../../components/billing-ui";
import { splitAddress } from "../../utils/addressHelp";
import { shortDate } from "../../utils/dateText";
import { applyCheckedAddress } from "./governanceService";

/* Item 342: the approved HMRC check shows another address than the company's. The button only opens the address, already split into its
 * fields, with a suggested reason. A person looks at it and saves; the server makes sure it still is the address HMRC shows. */

const REASON_MIN = 10;

function UseAddress({ entity, offer, onClose, onDone }) {
  const id = useId();
  const parts = splitAddress(offer.address, "GB");
  const [form, setForm] = useState({ address_line1: parts?.line1 || "", address_line2: "", city: parts?.city || "", postal_code: parts?.postal_code || "", reason: offer.reason });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const submit = async () => {
    if (form.reason.trim().length < REASON_MIN) { setError(`Type a reason of at least ${REASON_MIN} characters.`); return; }
    setBusy(true); setError(null);
    try { await applyCheckedAddress(entity.id, { ...form, address_line2: form.address_line2.trim() || null, reason: form.reason.trim(), shown: offer.address, expected_version: entity.version }); onDone(); }
    catch (e) { setError(e?.message || "The address could not be saved."); } finally { setBusy(false); }
  };
  const field = (key, label, required) => (
    <Field label={label} htmlFor={`${id}-${key}`} required={required}>
      <input id={`${id}-${key}`} autoComplete="off" className={FORM_CONTROL_CLASS} value={form[key]} required={required} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
    </Field>
  );
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={error} title={`Address of ${entity.legal_name}`} submitLabel="Update the company address"
      description="Check the fields, then save. Invoices print this address. An issued invoice keeps its amounts and tax, but its PDF shows the new address when it is opened again.">
      <dl className="mb-4 space-y-2 text-sm text-slate-800">
        <div><dt className="font-semibold">{offer.place} shows</dt><dd className="break-words">{offer.address}</dd></div>
        <div><dt className="font-semibold">The company has now</dt><dd className="break-words">{offer.ours || "No address"}</dd></div>
      </dl>
      {parts ? null : <p role="note" className="mb-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-950">The address could not be split by itself. Type it into the fields as {offer.place} shows it.</p>}
      <FormGrid>
        {field("address_line1", "Street address", true)}
        {field("address_line2", "Second line (optional)", false)}
        {field("city", "Town or city", true)}
        {field("postal_code", "Postcode", true)}
        <div className="sm:col-span-2">{field("reason", "Reason (kept in the audit log)", true)}</div>
      </FormGrid>
    </FormModal>
  );
}

export default function CheckedAddress({ entity, admin, onDone }) {
  const [open, setOpen] = useState(false);
  const offer = entity.address_as_checked;
  if (!offer) return null;
  return (
    <div data-testid={`checked-address-${entity.id}`} className="mt-2 flex flex-wrap items-center gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950">
      <span className="min-w-0 break-words">{offer.place} shows another address for this company: “{offer.address}” (checked on {shortDate(offer.checked_on)}).
        {admin ? " If the company moved, update it here. If not, correct it at HMRC." : " An Org Admin can update it."}</span>
      {admin && <Button size="sm" onClick={() => setOpen(true)}>Use this address</Button>}
      {open && <UseAddress entity={entity} offer={offer} onClose={() => setOpen(false)} onDone={() => { setOpen(false); onDone(); }} />}
    </div>
  );
}
