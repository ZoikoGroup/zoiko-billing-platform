import { useEffect, useState } from "react";

import SmartReason from "../../components/SmartReason";
import { Field, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { getFirstPlatformInvoice } from "../../service/commercialService";
import { formatCurrency } from "../../utils/currency";

export const REASON_MIN = 10;

/** Item 378: what the first platform invoice would be, asked from the server before anybody raises it. Nothing is saved. */
export function useFirstInvoice({ organizationId, planId, subscriptionId }) {
  const [said, setSaid] = useState({ loading: false });
  useEffect(() => {
    let gone = false;
    if (!organizationId || !planId) { setSaid({ loading: false }); return undefined; }
    setSaid({ loading: true });
    getFirstPlatformInvoice({ organizationId, planId, subscriptionId })
      .then((data) => { if (!gone) setSaid({ loading: false, data }); })
      .catch((e) => { if (!gone) setSaid({ loading: false, error: e?.message || "The amount could not be loaded." }); });
    return () => { gone = true; };
  }, [organizationId, planId, subscriptionId]);
  return said;
}

const EVERY = { monthly: "a month", annual: "a year" };
const amountOf = (d) => `${formatCurrency(d.amount, d.currency)}${EVERY[d.interval] ? ` (${formatCurrency(d.amount, d.currency)} ${EVERY[d.interval]})` : ""}`;

/** The question before a first platform invoice, with its amount. `confirm` is the page's confirmation dialog. */
export const confirmFirstInvoice = (confirm, d, organization) => confirm({
  title: d.amount == null ? `Start billing ${organization}?` : `Invoice ${organization} ${formatCurrency(d.amount, d.currency)}?`,
  message: d.amount == null
    ? "This plan has no price, so the billing period starts and no platform invoice is raised."
    : `The first platform invoice of ${amountOf(d)} is raised now for ${organization}, and the billing period starts today.`,
  confirmLabel: d.amount == null ? "Start billing" : "Raise the invoice",
});

/** Raise an invoice, or complimentary with a reason. Nothing is chosen beforehand (item 378); `value` is { billing, reason }. */
export default function FirstBilling({ name, value, onChange, first, organizationId, planId }) {
  const { data, loading, error } = first;
  const held = data && !data.allowed;
  const set = (patch) => onChange({ ...value, ...patch });
  return (
    <fieldset className="space-y-2 rounded-xl border border-slate-200 px-4 py-3">
      <legend className="px-1 text-xs font-semibold text-slate-700">Billing (choose one)</legend>
      <label className={`flex items-start gap-2 text-sm ${held ? "text-slate-500" : "text-slate-700"}`}>
        <input type="radio" name={name} checked={value.billing === "invoice"} disabled={!data || held} onChange={() => set({ billing: "invoice" })}
          aria-describedby={`${name}-first`} className="mt-1" />
        <span>Set the billing period and raise the first platform invoice</span>
      </label>
      <p id={`${name}-first`} role="status" className={`pl-6 text-xs ${held || error ? "font-medium text-amber-800" : "text-slate-600"}`}>
        {loading ? "Working out the amount…" : error || (held ? data.message
          : data ? (data.amount == null ? "This plan has no price, so no invoice would be raised." : `First invoice: ${amountOf(data)}.`) : "Choose the organization and the plan to see the amount.")}
      </p>
      <label className="flex items-start gap-2 text-sm text-slate-700">
        <input type="radio" name={name} checked={value.billing === "complimentary"} onChange={() => set({ billing: "complimentary" })} className="mt-1" />
        <span>Complimentary / manual: no platform invoice (a reason is recorded)</span>
      </label>
      {value.billing === "complimentary" && (
        <Field label="Reason" htmlFor={`${name}-reason`} required hint="Saved to the audit trail.">
          <textarea id={`${name}-reason`} rows={2} maxLength={1000} value={value.reason} onChange={(e) => set({ reason: e.target.value })}
            placeholder="Why is this organization not being invoiced?" className={FORM_CONTROL_CLASS} />
          <SmartReason ask={organizationId && planId ? { staff: true, action: "request", type: "complimentary", ids: [organizationId, planId] } : null}
            value={value.reason} onPick={(reason) => set({ reason })} />
        </Field>
      )}
    </fieldset>
  );
}

/** What is still missing before this can be sent, or null. */
export function billingProblem(value, first) {
  if (value.billing === "complimentary") return value.reason.trim().length < REASON_MIN ? `Give a reason for the complimentary subscription (at least ${REASON_MIN} characters).` : null;
  if (value.billing !== "invoice") return "Choose how it is billed: raise the first invoice, or complimentary / manual.";
  if (!first.data) return first.error || "Wait until the amount is shown.";
  return first.data.allowed ? null : first.data.message;
}
