import { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";
import { customerApi } from "../../../service/billingService";

/**
 * Invoice / quote forms: warns when this document would take the customer
 * over their credit limit (GET /customers/{id}/credit-check; a limit of 0 or
 * blank means no limit). The admin can still save; when Customer Settings
 * "Block invoices over credit limit" is on, it says issuing will be refused.
 */
export default function CreditLimitWarning({ customerId, amount, currency, documentLabel = "invoice", className = "" }) {
  const [check, setCheck] = useState(null);

  useEffect(() => {
    if (!customerId) { setCheck(null); return undefined; }
    let alive = true;
    const timer = setTimeout(() => {
      Promise.resolve()
        .then(() => customerApi.creditCheck(customerId, Math.max(Number(amount) || 0, 0), currency || undefined))
        .then((r) => { if (alive) setCheck(r || null); })
        .catch(() => { if (alive) setCheck(null); });
    }, 300);
    return () => { alive = false; clearTimeout(timer); };
  }, [customerId, amount, currency]);

  if (!check?.over_limit) return null;
  const blocked = check.block && documentLabel === "invoice";
  return (
    <div role="alert" className={`flex items-start gap-2 rounded-lg border p-3 text-sm ${blocked ? "border-red-200 bg-red-50 text-red-800" : "border-amber-200 bg-amber-50 text-amber-800"} ${className}`}>
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <span>
        <strong>Over credit limit.</strong> {check.message}{" "}
        {blocked
          ? "Customer Settings block issuing invoices over the limit: you can save a draft, but it cannot be issued."
          : `You can still save this ${documentLabel}.`}
      </span>
    </div>
  );
}
