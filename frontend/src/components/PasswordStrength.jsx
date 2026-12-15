import { Check, X } from "lucide-react";
import { PASSWORD_RULES, passwordStrength } from "../utils/credential-rules";

const BAR = ["", "bg-red-500", "bg-amber-500", "bg-blue-500", "bg-emerald-500"];
const TEXT = ["", "text-red-600", "text-amber-700", "text-blue-700", "text-emerald-700"];

/** Strength meter plus the rules checklist for a new password. */
export default function PasswordStrength({ id, password }) {
  const { score, label } = passwordStrength(password);
  return (
    <div id={id} className="mt-2">
      {password && (
        <div className="mb-2 flex items-center gap-2">
          <div className="grid flex-1 grid-cols-4 gap-1" aria-hidden="true">
            {[1, 2, 3, 4].map((n) => (
              <span key={n} className={`h-1.5 rounded-full ${n <= score ? BAR[score] : "bg-slate-200"}`} />
            ))}
          </div>
          <span role="status" className={`text-xs font-semibold ${TEXT[score]}`}>
            <span className="sr-only">Password strength: </span>{label}
          </span>
        </div>
      )}
      <ul className="grid grid-cols-1 gap-x-3 gap-y-0.5 text-[11px] sm:grid-cols-2">
        {PASSWORD_RULES.map((r) => {
          const pass = Boolean(password) && r.test(password);
          const Icon = pass || !password ? Check : X;
          return (
            <li key={r.label} className={`flex items-center gap-1 ${pass ? "text-emerald-700" : "text-slate-500"}`}>
              <Icon size={11} aria-hidden="true" className={pass ? "" : "text-slate-400"} />
              {r.label}
              {password && <span className="sr-only">{pass ? " (met)" : " (not met)"}</span>}
            </li>
          );
        })}
      </ul>
    </div>
  );
}
