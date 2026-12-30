import { useState } from "react";
import { Button, Modal } from "../../../components/billing-ui";

/** Item 321: "Set price includes tax" for the products selected on the Product List. */
export default function PriceIncludesTaxDialog({ count, busy, error = null, initial = null, onApply, onClose }) {
  const [value, setValue] = useState(initial);
  const option = (v, label, help) => (
    <label className="flex cursor-pointer items-start gap-3 rounded-xl border border-slate-200 p-3 text-sm">
      <input type="radio" name="price-includes-tax" checked={value === v} onChange={() => setValue(v)} className="mt-0.5" />
      <span><span className="font-medium text-slate-900">{label}</span><span className="block text-xs text-slate-600">{help}</span></span>
    </label>
  );
  return (
    <Modal open onClose={onClose} size="sm" title="Set price includes tax"
      footer={<><Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={value === null || busy} onClick={() => onApply(value)}>{busy ? "Saving…" : `Set for ${count} product${count === 1 ? "" : "s"}`}</Button></>}>
      <p className="mb-3 text-sm text-slate-700">The prices themselves don't change. New invoices read them this way; invoices that exist stay as they are.</p>
      <div role="radiogroup" aria-label="Price includes tax" className="space-y-2">
        {option(true, "Yes", "Tax is already inside the price.")}
        {option(false, "No", "Tax is added on top of the price.")}
      </div>
      {error ? <p role="alert" className="mt-3 text-sm text-red-800">{error}</p> : null}
    </Modal>
  );
}
