import { CheckCircle, RefreshCw, Clock, Ban, AlertCircle, Lock } from "lucide-react";

// Governed tax (ZB-TAX-ARCH-001 §11.1): quote freshness is always shown as an
// icon AND a text label, never by colour alone (WCAG 2.2 AA, 1.4.1).
export const TAX_STATUS = {
  FRESH: { label: "Tax quote current", Icon: CheckCircle, tone: "bg-emerald-50 text-emerald-800 border-emerald-200" },
  STALE: { label: "Tax quote out of date", Icon: RefreshCw, tone: "bg-amber-50 text-amber-900 border-amber-200" },
  EXPIRED: { label: "Tax quote expired", Icon: Clock, tone: "bg-amber-50 text-amber-900 border-amber-200" },
  REFUSED: { label: "Tax not determined", Icon: Ban, tone: "bg-red-50 text-red-800 border-red-200" },
  NONE: { label: "No tax quote", Icon: AlertCircle, tone: "bg-slate-50 text-slate-800 border-slate-300" },
  COMMITTED: { label: "Tax locked at issue", Icon: Lock, tone: "bg-slate-50 text-slate-800 border-slate-300" },
};

export const OWNER_LABELS = {
  billing_admin: "Billing admin",
  org_admin: "Organization admin",
  // The tenant Finance Approver still decides product classifications; tax
  // activations, regime changes and legal bases are decided by Zoiko's tax approver.
  finance_approver: "Finance approver",
  tenant_tax_approver: "Zoiko tax approver",
  zoiko_tax_approver: "Zoiko tax approver",
  zoiko_tax_team: "Zoiko tax team",
};

export function TaxStatusBadge({ status }) {
  const meta = TAX_STATUS[status] || TAX_STATUS.NONE;
  const { Icon } = meta;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-semibold ${meta.tone}`}
      data-tax-status={status}
    >
      <Icon size={14} aria-hidden="true" />
      <span>{meta.label}</span>
    </span>
  );
}

// True when the server has not determined tax for a governed document (no quote, or the quote is stale,
// expired or refused). The stored tax amount is then not a tax result, so screens show "Not determined"
// instead of a misleading 0.00. Display only.
export const taxIsUndetermined = (summary) =>
  Boolean(summary?.governed) && ["NONE", "STALE", "EXPIRED", "REFUSED"].includes(summary?.freshness?.status || "NONE");

const plainWords = (value) => {
  const s = String(value || "").replace(/_/g, " ").trim().toLowerCase();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
};
/** Who resolves it, in words; an owner or reason code the screen does not know is never shown raw. */
export const ownerLabel = (owner) => OWNER_LABELS[owner] || plainWords(owner) || "Your administrator";
/** A reason code as a sentence start, used only when the server sent no message for it. */
export const reasonLabel = (code) => plainWords(code) || "Tax cannot be determined yet";
