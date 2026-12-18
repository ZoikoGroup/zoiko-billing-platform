import { useEffect, useState } from "react";
import { CalendarClock } from "lucide-react";
import { getDateRedirect } from "../service/approvalsService";

/* Shown on an invoice, credit note or debit note whose date was moved because the month it was dated in had been closed
 * (16 Dec 2026). The document carries the date it took; this keeps the date the person asked for in view. Quiet when
 * nothing was moved or the lookup fails. */
export default function MovedDateNote({ type, id }) {
  const [info, setInfo] = useState(null);
  useEffect(() => {
    let live = true;
    if (!id) return undefined;
    Promise.resolve().then(() => getDateRedirect(type, id)).then((r) => { if (live) setInfo(r?.redirect || null); }).catch(() => {});
    return () => { live = false; };
  }, [type, id]);
  if (!info) return null;
  return (
    <div role="note" data-testid="moved-date-note" className="flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
      <CalendarClock className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
      <p>{info.message}</p>
    </div>
  );
}
