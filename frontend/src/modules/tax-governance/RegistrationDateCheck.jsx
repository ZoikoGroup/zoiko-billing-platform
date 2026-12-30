import { useState } from "react";
import { Check } from "lucide-react";

import { Button } from "../../components/billing-ui";
import { shortDate } from "../../utils/dateText";
import { CHECK_DAY_WARNING, looksLikeCheckDay } from "./registrationDate";
import { confirmRegistrationDate } from "./smartHelpService";

/** Item 340: a person compares the start date with the certificate on file and says it is the same. It stops counting when the date or
 *  the certificate changes. Nothing on the registration changes. */
export default function RegistrationDateCheck({ registration: r, canConfirm, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  if (!r.evidence_attached) return null;
  if (r.date_confirmed_at) return <p className="mt-2 flex items-center gap-1 text-xs text-slate-700 dark:text-slate-200"><Check size={13} aria-hidden="true" /> The start date was compared with the certificate.</p>;
  if (!canConfirm) return null;
  const confirm = async () => {
    setBusy(true); setError(null);
    try { await confirmRegistrationDate(r.id); onDone(); } catch (e) { setError(e?.message || "It could not be saved. Try again."); } finally { setBusy(false); }
  };
  // `now` is left out on purpose: only the day of a recorded check is a warning here, not simply today.
  const suspicious = looksLikeCheckDay(r.valid_from, [r], "");
  return (
    <div data-testid={`date-check-${r.id}`} className="mt-2 flex flex-wrap items-center gap-2 text-xs text-slate-800 dark:text-slate-100">
      <span className="min-w-0">Does the certificate say {shortDate(r.valid_from)}?{suspicious ? <span className="font-medium text-amber-900 dark:text-amber-200"> {CHECK_DAY_WARNING}.</span> : null}</span>
      <Button size="sm" loading={busy} onClick={confirm}>Yes, the date is the same</Button>
      {error ? <span role="alert" className="text-red-800 dark:text-red-300">{error}</span> : null}
    </div>
  );
}
