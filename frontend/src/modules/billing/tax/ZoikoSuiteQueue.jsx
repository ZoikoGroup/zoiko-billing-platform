import { reasonReady } from "../../../utils/reasonRules";
import { useCallback, useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { Button } from "../../../components/billing-ui";
import { getZoikoSuiteQueue, redriveZoikoSuiteException } from "../../../service/accountingExportService";
import { useStepUp } from "../../tax-control-center/shared";
import SmartReason from "../../../components/SmartReason";

// Exceptions -> ZoikoSuite (ZS-INT-06). Read only: what is stuck on the way to ZoikoSuite, how serious, who owns it, why,
// and a link to the document. Only a blocked or rejected item can be redriven, after a fresh MFA check; a conflict never.
// Hidden when there is nothing to show, so a tenant that does not use ZoikoSuite sees no change.
const SEVERITY = { high: "bg-red-100 text-red-900", medium: "bg-amber-100 text-amber-900", low: "bg-slate-100 text-slate-800" };

function Row({ item, onDone, setNotice, setError }) {
  const stepUp = useStepUp();
  const noteId = useId();
  const [note, setNote] = useState("");
  const [open, setOpen] = useState(false);
  const go = async () => {
    setError(null);
    try {
      const r = await stepUp.run((body) => redriveZoikoSuiteException(item.id, { note: note.trim(), ...body }));
      if (r) {
        setNotice(r.state === "requeued" ? "Put back in the queue." : "Sent to your Finance Approver. It is re-queued when they approve it.");
        setOpen(false); onDone();
      }
    } catch (err) { setError(err?.message || "It could not be redriven."); }
  };
  return (
    <tr className="border-t border-slate-100 align-top" data-testid={`zs-${item.source}-${item.id}`}>
      <td className="px-4 py-3"><span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${SEVERITY[item.severity] || SEVERITY.low}`}>{item.severity}</span>
        <span className="block text-xs text-slate-600">{item.state}</span></td>
      <td className="px-4 py-3">
        <span>{item.reason}</span>
        {item.reason_code && <span className="block text-xs text-slate-600">Code: {item.reason_code}</span>}
        <span className="block text-xs text-slate-700">{item.what_to_do}</span>
      </td>
      <td className="px-4 py-3">{item.owner}</td>
      <td className="px-4 py-3">{item.link ? <Link to={item.link} className="font-medium text-brand underline-offset-2 hover:underline">Open the document</Link> : "—"}</td>
      <td className="px-4 py-3 text-right">
        {item.redrivable && !open && <Button variant="secondary" size="sm" onClick={() => setOpen(true)} aria-label={`Redrive item ${item.id}`}>Redrive</Button>}
        {item.redrivable && open && (
          <div className="flex flex-wrap items-center justify-end gap-2">
            <label htmlFor={noteId} className="sr-only">Why you are redriving item {item.id}</label>
            <input id={noteId} value={note} onChange={(e) => setNote(e.target.value)} placeholder="What was fixed" className="rounded-lg border border-slate-300 px-2 py-1 text-sm" />
            <SmartReason ask={{ action: "request", type: "suite_redrive", ids: [item.id] }} value={note} onPick={setNote} />
            <Button size="sm" disabled={!reasonReady(note)} onClick={go}>Confirm with MFA</Button>
          </div>
        )}
        {stepUp.modal}
      </td>
    </tr>
  );
}

export default function ZoikoSuiteQueue() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const load = useCallback(async () => {
    try { setData(await getZoikoSuiteQueue()); } catch { setData(null); }   // an unavailable queue never breaks the tax page
  }, []);
  useEffect(() => { load(); }, [load]);
  if (!data || !data.items?.length) return null;
  return (
    <section aria-label="ZoikoSuite quarantine" className="space-y-3">
      <h2 className="text-base font-bold text-slate-900">ZoikoSuite: items that need a person</h2>
      <p className="text-sm text-slate-700">{data.note}</p>
      {notice && <p role="status" className="text-sm font-medium text-emerald-900">{notice}</p>}
      {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
      <div className="overflow-x-auto rounded-3xl border border-slate-200 bg-white">
        <table className="min-w-full text-sm">
          <caption className="sr-only">ZoikoSuite items that need a person</caption>
          <thead><tr className="text-left text-xs text-slate-500">
            <th scope="col" className="px-4 py-2 font-medium">Severity</th><th scope="col" className="px-4 py-2 font-medium">What happened</th>
            <th scope="col" className="px-4 py-2 font-medium">Owner</th><th scope="col" className="px-4 py-2 font-medium">Document</th>
            <th scope="col" className="px-4 py-2 font-medium"><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>{data.items.map((i) => <Row key={`${i.source}-${i.id}`} item={i} onDone={load} setNotice={setNotice} setError={setError} />)}</tbody>
        </table>
      </div>
    </section>
  );
}
