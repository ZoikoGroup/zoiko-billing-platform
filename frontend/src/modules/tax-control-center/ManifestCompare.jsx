import { useCallback, useEffect, useId, useState } from "react";
import { FileCheck2 } from "lucide-react";

import { Button, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { decideManifest, getManifest, listManifests, uploadManifest } from "./launchService";
import { DetailModal, InlineError, MUTED, ReasonModal, STRONG, formatShortDateTime } from "./shared";
import { plainError } from "./guide";

/* Item 238: compare a manifest CSV (reference, file name, SHA-256) with the captured evidence. The upload captures and changes
 * nothing; a second person confirms what was found, and gate 02 can then say who compared the hashes. */

const RESULT = { match: ["Match", "bg-emerald-100 text-emerald-900"], mismatch: ["Different", "bg-red-100 text-red-900"],
  missing: ["Not captured", "bg-amber-100 text-amber-900"], invalid: ["Not readable", "bg-slate-200 text-slate-800"] };
const STATE = { waiting: "Waiting for a second person", confirmed: "Confirmed", set_aside: "Set aside" };
const counts = (c) => Object.entries(RESULT).filter(([k]) => c?.[k]).map(([k, [w]]) => `${c[k]} ${w.toLowerCase()}`).join(", ") || "no rows";

export default function ManifestCompare({ onClose }) {
  const id = useId();
  const [items, setItems] = useState([]);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [aside, setAside] = useState(false);
  const load = useCallback(() => listManifests().then((r) => setItems(r.items || [])).catch((e) => setError(plainError(e, "The comparisons could not be loaded."))), []);
  useEffect(() => { load(); }, [load]);
  const run = async (fn, words) => {
    setBusy(true); setError(null);
    try { setOpen(await fn()); setAside(false); load(); } catch (e) { setError(plainError(e, words)); } finally { setBusy(false); }
  };
  return (
    <DetailModal open onClose={onClose} size="drawer" title="Compare with manifest">
      <div className="space-y-4 text-sm">
        <p className={MUTED}>Upload the manifest CSV with the columns reference, file name and SHA-256. Each row is compared with the evidence already captured. Nothing is captured or changed.</p>
        <div>
          <label htmlFor={id} className={`mb-1 block font-semibold ${STRONG}`}>Manifest CSV</label>
          <input id={id} type="file" accept=".csv,text/csv" disabled={busy} className={FORM_CONTROL_CLASS}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) run(() => uploadManifest(f), "The manifest could not be read."); }} />
        </div>
        <InlineError message={error} />
        {open && (
          <section aria-label="Comparison" data-testid="manifest-result" className="space-y-3 rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <p className={`font-semibold ${STRONG}`}><FileCheck2 size={15} className="mr-1 inline" aria-hidden="true" />{open.filename}: {counts(open.counts)}</p>
            <p className={`text-xs ${MUTED}`}>Uploaded by {open.uploaded_by}, {formatShortDateTime(open.uploaded_at)}. {STATE[open.state]}{open.decided_by ? ` by ${open.decided_by}, ${formatShortDateTime(open.decided_at)}` : ""}{open.reason ? `: ${open.reason}` : ""}</p>
            <ul className="divide-y divide-slate-200 dark:divide-slate-700">
              {(open.rows || []).map((r, i) => {
                const [word, tone] = RESULT[r.result] || RESULT.invalid;
                return (
                  <li key={`${r.reference}-${i}`} className="py-2">
                    <span className={`font-semibold ${STRONG}`}>{r.reference || "No reference"}</span> <span className={`ml-1 rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}>{word}</span>
                    <span className={`block break-words text-xs ${MUTED}`}>{[r.file, r.note].filter(Boolean).join(" · ")}</span>
                  </li>
                );
              })}
            </ul>
            {open.can_decide ? (
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="primary" loading={busy} disabled={!open.counts.match} title={open.counts.match ? undefined : "Nothing matches, so there is nothing to confirm."} onClick={() => run(() => decideManifest(open.id, true), "The comparison could not be confirmed.")}>Confirm the comparison</Button>
                <Button size="sm" disabled={busy} onClick={() => setAside(true)}>Set it aside</Button>
              </div>
            ) : open.reason_if_not ? <p className="font-medium text-amber-900 dark:text-amber-200">{open.reason_if_not}</p> : null}
          </section>
        )}
        <section aria-label="Earlier comparisons">
          <h3 className={`font-semibold ${STRONG}`}>Comparisons</h3>
          {!items.length ? <p className={MUTED}>None yet.</p> : (
            <ul className="mt-1 space-y-1">
              {items.map((m) => (
                <li key={m.id}><button type="button" className="min-h-9 text-left font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300" onClick={() => run(() => getManifest(m.id), "The comparison could not be opened.")}>{m.filename}</button>
                  <span className={`text-xs ${MUTED}`}> · {counts(m.counts)} · {STATE[m.state]} · {m.uploaded_by}, {formatShortDateTime(m.uploaded_at)}</span></li>
              ))}
            </ul>
          )}
        </section>
      </div>
      <ReasonModal open={aside} help={open ? { staff: true, action: "request", type: "manifest_aside", ids: [open.id] } : null} title="Set this comparison aside" description="It then counts for nothing. The record stays." submitLabel="Set aside" busy={busy} error={error} minLength={5}
        onCancel={() => setAside(false)} onSubmit={(reason) => run(() => decideManifest(open.id, false, reason), "The comparison could not be set aside.")} />
    </DetailModal>
  );
}
