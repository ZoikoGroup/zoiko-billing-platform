import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { TriangleAlert } from "lucide-react";

import { Button, Field, FORM_CONTROL_CLASS, FormGrid, FormModal } from "../../../components/billing-ui";
import { CountryPicker } from "../../../components/OptionPicker";
import { customerApi, governedTaxApi } from "../../../service/billingService";
import { customerAddress, countryCodeOf, splitAddress } from "../../../utils/addressHelp";
import { formatDisplayDateTime } from "../../../utils/billing-helpers";
import { countryName } from "../../../utils/geo";
import { confirmSetupCustomers } from "../../tax-governance/governanceService";
import { getKnownTowns } from "../../tax-governance/smartHelpService";
import BillingAddressFields from "../customers/billing-address-fields";

/* Items 270 and 273: a held draft always says why, when it was last checked and what fixes it. The reason comes from the
 * server; pressing the button only opens the fix, and a person confirms it. */

const EMPTY = { line1: "", city: "", subdivision_code: "", postal_code: "" };

export function ConfirmAddressDialog({ customerId, onClose, onSaved }) {
  const idp = useId();
  const [name, setName] = useState("");
  const [country, setCountry] = useState("");
  const [address, setAddress] = useState(null);
  const [split, setSplit] = useState("");
  const [towns, setTowns] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    let on = true;
    getKnownTowns().then((t) => on && setTowns(t));
    customerApi.get(customerId).then((c) => {
      if (!on) return;
      const cc = countryCodeOf(c.billing_country);
      const own = customerAddress(c);
      const parts = own.city || own.postal_code ? null : splitAddress(own.line1, cc);
      setName(c.display_name || c.company_name || "");
      setCountry(countryName(cc) || "");
      setAddress(parts ? { line1: parts.line1, city: parts.city, subdivision_code: parts.subdivision_code, postal_code: parts.postal_code } : own);
      setSplit(parts ? own.line1 : "");
    }).catch((e) => { if (on) { setAddress(EMPTY); setError(e?.message || "The customer could not be loaded."); } });
    return () => { on = false; };
  }, [customerId]);
  const cc = countryCodeOf(country);
  const submit = async () => {
    if (!cc) { setError("Choose the country."); return; }
    setBusy(true); setError(null);
    try {
      const sent = Object.fromEntries(Object.entries(address).map(([k, v]) => [k, String(v || "").trim() || undefined]));
      const r = await confirmSetupCustomers([{ customer_id: customerId, country_code: cc, ...sent }]);
      const row = r.items[0];
      if (row.result === "error") { setError(row.message); return; }
      await onSaved(row.warnings || []);
    } catch (e) { setError(e?.message || "The address could not be saved."); } finally { setBusy(false); }
  };
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={error} submitLabel="Confirm the address" title={`Tax address${name ? ` of ${name}` : ""}`}
      description="Check it and confirm. The tax on this invoice is then worked out again.">
      {address ? (
        <FormGrid>
          {split ? <p className="rounded-lg bg-blue-50 px-3 py-2 text-sm text-blue-950 sm:col-span-2" data-testid="address-was-split">Split from “{split}”. Check each field.</p> : null}
          <div className="sm:col-span-2">
            <Field label="Country" htmlFor={`${idp}-country`} required>
              <CountryPicker id={`${idp}-country`} value={country} className={`${FORM_CONTROL_CLASS} bg-white`}
                onChange={(next) => { setCountry(next); setAddress((a) => ({ ...a, subdivision_code: "" })); }} />
            </Field>
          </div>
          <BillingAddressFields idp={idp} cc={cc} address={address} towns={towns}
            onChange={(patch, found) => { setAddress((a) => ({ ...a, ...patch })); if (found && !cc) setCountry(countryName(found)); }} />
        </FormGrid>
      ) : <p role="status" className="text-sm text-slate-700">Loading the address…</p>}
    </FormModal>
  );
}

export default function HeldBox({ summary, invoiceId, canFix, onChanged }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const held = summary?.held;
  if (!held) return null;
  const fix = held.fix;
  const check = async () => {
    setBusy(true); setError(null);
    try { await governedTaxApi.requestQuote(invoiceId); await onChanged?.(); } catch (e) { setError(e?.message || "The tax could not be checked."); } finally { setBusy(false); }
  };
  const act = {
    address: () => setConfirming(true), recheck: check,
    tax_date: () => { const el = document.getElementById(`tax-date-${invoiceId}`); el?.scrollIntoView?.({ block: "center" }); el?.focus?.(); },
  }[fix?.kind];
  return (
    <div role="status" data-testid="held-box" className="flex flex-col gap-3 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-950 sm:flex-row sm:items-center">
      <TriangleAlert size={18} aria-hidden="true" className="hidden shrink-0 sm:block" />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{held.message}</p>
        {held.checked_at ? <p className="mt-0.5 text-xs">Last checked {formatDisplayDateTime(held.checked_at)}.</p> : null}
        {error ? <p role="alert" className="mt-1 font-medium text-red-800">{error}</p> : null}
      </div>
      {!fix ? null : !canFix ? <p className="text-xs">Your billing team can fix this.</p> : fix.link ? (
        <Link to={fix.link} className="inline-flex min-h-11 items-center justify-center rounded-lg bg-amber-900 px-4 font-semibold text-white hover:bg-amber-950 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-600 sm:min-h-9">{fix.label}</Link>
      ) : act ? <Button variant="primary" loading={busy} onClick={act}>{fix.label}</Button> : null}
      {confirming ? <ConfirmAddressDialog customerId={fix.customer_id} onClose={() => setConfirming(false)}
        onSaved={async () => { setConfirming(false); await check(); }} /> : null}
    </div>
  );
}
