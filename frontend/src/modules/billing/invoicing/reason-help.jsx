import { TriangleAlert } from "lucide-react";

/* Items 250 and 259: short reasons a person starts from and edits, and a gentle warning when the words and the amount don't
 * match. Nothing here refuses anything: the minimum length and the one-word refusal stay where they were. */

const CREDIT = {
  AU: ["Part of the service on {no} was not supplied: ", "The price on {no} was higher than agreed: ", "The order on {no} was cancelled: "],
  GB: ["Goods or services on {no} were returned or not supplied: ", "The price on {no} was charged in error: ", "A discount was agreed after {no}: "],
  other: ["The service on {no} was not supplied: ", "The price on {no} was charged in error: ", "A discount was agreed after {no}: "],
};
const DEBIT = {
  AU: ["Extra work agreed after {no}: ", "The price on {no} was lower than agreed: "],
  other: ["Extra work agreed after {no}: ", "The price on {no} was lower than agreed: "],
};

/** The templates for the company's country; `number` is the invoice they talk about. */
export function reasonTemplates(country, number, debit = false) {
  const all = debit ? DEBIT : CREDIT;
  return (all[country] || all.other).map((t) => t.replace("{no}", number || "the invoice"));
}

export function ReasonTemplates({ country, number, debit, value, onPick }) {
  const templates = reasonTemplates(country, number, debit);
  return (
    <div className="mt-1.5" data-testid="reason-templates">
      <p className="text-xs text-slate-600">{country === "AU" ? "Start from one, then add what happened. It is a brief explanation for the adjustment note." : "Start from one, then add what happened."}</p>
      <div className="mt-1 flex flex-wrap gap-1.5">
        {templates.map((t) => (
          <button key={t} type="button" onClick={() => onPick(t)} aria-pressed={String(value || "").startsWith(t)}
            className="min-h-11 rounded-full border border-slate-300 bg-white px-3 text-left text-xs font-medium text-slate-800 hover:bg-slate-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/40 aria-pressed:border-brand-600 aria-pressed:bg-brand-50 sm:min-h-8">
            {t.replace(/: $/, "")}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Item 259: the sentence to show, or null. `full` = a full credit is chosen. */
export function reasonAmountMismatch(reason, full) {
  const part = /\b(part|parts|partial|partially|partly)\b/i.test(reason || "");
  const whole = /\b(full|fully|whole|entire|entirely)\b/i.test(reason || "");
  if (part === whole) return null;
  if (full && part) return "Your reason says it is for a part, but a full credit is chosen. Check that this is what you want.";
  if (!full && whole) return "Your reason says it is for the whole invoice, but a partial credit is chosen. Check that this is what you want.";
  return null;
}

export function ReasonMismatch({ reason, full }) {
  const text = reasonAmountMismatch(reason, full);
  return text ? (
    <p role="status" data-testid="reason-mismatch" className="mt-2 flex items-start gap-2 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-950">
      <TriangleAlert size={15} aria-hidden="true" className="mt-0.5 shrink-0" />{text}
    </p>
  ) : null;
}
