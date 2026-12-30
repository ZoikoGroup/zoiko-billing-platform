import { Lightbulb, TriangleAlert } from "lucide-react";
import { addressNotes } from "../../utils/addressHelp";

/* Warnings and suggestions under an address form (items 205 to 207). Every one is a sentence and, where there is one clear
 * answer, a button. Nothing changes until the button is pressed, and nothing here stops the form from being saved. */
/** `company`: the address of one of the organization's own companies (never offered an external territory). */
export default function AddressAssist({ address, towns, onApply, disabled = false, className = "", company = false }) {
  const notes = addressNotes(address, towns, { company });
  return (
    <div aria-live="polite" className={notes.length ? `space-y-1.5 ${className}` : "sr-only"} data-testid="address-assist">
      {notes.map((n) => {
        const warn = n.kind === "warning";
        const Icon = warn ? TriangleAlert : Lightbulb;
        return (
          <p key={n.key} data-testid={`address-${n.key}`}
            className={`flex flex-wrap items-center gap-x-2 gap-y-1 rounded-lg px-3 py-2 text-sm ${warn ? "bg-amber-50 text-amber-950" : "bg-blue-50 text-blue-950"}`}>
            <Icon size={15} aria-hidden="true" className="shrink-0" />
            <span className="min-w-0">{n.message}</span>
            {n.fix && !disabled ? (
              <button type="button" onClick={() => onApply(n.fix.patch)}
                className="min-h-9 rounded font-semibold underline underline-offset-2 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-600">{n.fix.label}</button>
            ) : null}
          </p>
        );
      })}
    </div>
  );
}

/** One line of help under a field with a button that fills it in: suggested, never forced. */
export function Suggest({ children, action, onClick, warn = false }) {
  return (
    <p className={`mt-1 text-xs ${warn ? "text-amber-900" : "text-slate-600"}`}>
      {children}{" "}
      {action ? <button type="button" onClick={onClick} className="font-semibold text-blue-800 underline underline-offset-2">{action}</button> : null}
    </p>
  );
}
