import { useEffect, useState } from "react";
import { Info } from "lucide-react";

import { getIndiaNotices } from "./governanceService";

/* Dated, read-only India notice (23 Dec 2026). Behind the tenant flag india_2027_einvoice_notice (default OFF): the server decides,
 * this only shows what it returns. Source: Notification 04/2026-Central Tax p.1 (IN-05c). It changes no calculation or document. */
export default function India2027Notice({ show = true }) {
  const [notice, setNotice] = useState(null);
  useEffect(() => {
    if (!show) return undefined;
    let live = true;
    (async () => {
      try { const r = await getIndiaNotices(); if (live) setNotice(r?.einvoice_2027 || null); } catch { /* a notice is optional: nothing to show */ }
    })();
    return () => { live = false; };
  }, [show]);
  if (!show || !notice) return null;
  return (
    <aside role="note" data-testid="india-2027-notice" aria-label="India e-invoicing from 1 January 2027"
           className="flex gap-3 rounded-xl border border-sky-200 bg-sky-50 p-3 text-[13px] text-sky-950 dark:border-sky-800 dark:bg-sky-950/40 dark:text-sky-100">
      <Info className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <p>{notice.text} <span className="text-xs opacity-80">(Notification {notice.source})</span></p>
    </aside>
  );
}
