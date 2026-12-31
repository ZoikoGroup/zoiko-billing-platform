import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, X } from "lucide-react";

const TOAST_MS = 8000;
/** `show("Approved. Next: Publish.", { to, label })` (the link is optional) and the element to render. The live region is always there, so it is announced; render
 *  it inside the open dialog, because assistive technology ignores what is outside one. */
export default function useSuccessToast(testId = "success-toast") {
  const [toast, setToast] = useState(null);
  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(null), TOAST_MS);
    return () => clearTimeout(t);
  }, [toast]);
  const element = (
    <div role="status" aria-live="polite" data-testid={testId}
      className="pointer-events-none fixed inset-x-0 bottom-28 z-[120] flex justify-center px-4 lg:left-auto lg:right-0 lg:w-[1040px]">
      {toast && (
        <div className={`pointer-events-auto flex items-center gap-2 rounded-xl py-2 ${toast.link?.tone === "amber" ? "bg-amber-900" : "bg-emerald-800"} pl-4 pr-2 text-sm font-semibold text-white shadow-lg`}>
          {toast.link?.tone === "amber" ? <AlertTriangle size={18} className="shrink-0" aria-hidden="true" /> : <CheckCircle2 size={18} className="shrink-0" aria-hidden="true" />}
          <span>{toast.text}{toast.link?.to && <>{" "}<Link to={toast.link.to} className="whitespace-nowrap underline underline-offset-2">{toast.link.label}</Link></>}</span>
          <button type="button" aria-label="Dismiss message" onClick={() => setToast(null)}
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg hover:bg-white/15 focus:outline-none focus-visible:ring-2 focus-visible:ring-white">
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      )}
    </div>
  );
  return { show: useCallback((text, link) => setToast({ text, link }), []), element };
}
