import { useState } from "react";
import { useLocation } from "react-router-dom";
import { ShieldAlert, X } from "lucide-react";

// Shown on the page a user lands on after being sent away from one their role cannot open
// (ProtectedRoute and the tax governance section guard pass `state.noAccess` = the page they asked for).
// Message only: the redirect and the permissions are unchanged.
export function pageNameFromPath(path) {
  const last = String(path || "").split("?")[0].split("/").filter(Boolean).pop() || "that page";
  const words = last.replace(/[-_]+/g, " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export default function NoAccessNotice() {
  const location = useLocation();
  const asked = location.state?.noAccess;
  const [dismissedFor, setDismissedFor] = useState(null);
  if (!asked || dismissedFor === asked) return null;
  return (
    <div role="status" className="mb-4 flex items-start gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
      <ShieldAlert size={18} className="mt-0.5 shrink-0" aria-hidden="true" />
      <p className="min-w-0 flex-1">
        <span className="font-semibold">You don't have access to "{pageNameFromPath(asked)}".</span>{" "}
        Your role can't open it, so you were brought here instead. If you need it, ask an organization admin to change your role.
      </p>
      <button type="button" onClick={() => setDismissedFor(asked)} aria-label="Dismiss this message" className="shrink-0 rounded p-1 hover:bg-amber-100">
        <X size={16} aria-hidden="true" />
      </button>
    </div>
  );
}
