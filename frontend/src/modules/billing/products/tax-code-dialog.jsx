import { useEffect, useState } from "react";
import { Percent } from "lucide-react";

import { Button, Modal, Select, Skeleton } from "../../../components/billing-ui";
import { actionsChanged } from "../../../service/myActionsService";
import { sendTaxCodes, suggestTaxCodes } from "../../tax-governance/smartHelpService";

/* Item 247: tax codes for the selected products. The app suggests, the person checks every row, and all of them go to the
 * Finance Approver as one request. Nothing is stored before Send. */

const CHIP = {
  suggested: ["Suggested", "bg-blue-100 text-blue-900"], none: ["No suggestion", "bg-slate-100 text-slate-800"],
  own_treatment: ["Needs its own tax treatment", "bg-amber-100 text-amber-900"],
  waiting: ["Waiting for approval", "bg-amber-100 text-amber-900"], approved: ["Approved", "bg-emerald-100 text-emerald-900"],
};

export default function TaxCodeDialog({ productIds, onClose, onSent }) {
  const [data, setData] = useState(null);
  const [choice, setChoice] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [done, setDone] = useState(null);
  const key = productIds.join(",");
  useEffect(() => {
    let on = true;
    suggestTaxCodes(key.split(",").map(Number)).then((r) => {
      if (!on) return;
      setData(r);
      setChoice(Object.fromEntries(r.items.filter((i) => i.suggested_code).map((i) => [i.product_id, String(i.suggested_code.tax_code_id)])));
    }).catch((e) => on && setError(e?.message || "The suggestions could not be loaded."));
    return () => { on = false; };
  }, [key]);
  const open = (data?.items || []).filter((i) => ["suggested", "none"].includes(i.state));
  const items = open.filter((i) => choice[i.product_id]).map((i) => ({ product_id: i.product_id, tax_code_id: Number(choice[i.product_id]) }));
  const send = async () => {
    setBusy(true); setError(null);
    try {
      const r = await sendTaxCodes(items);
      const names = Object.fromEntries(data.items.map((i) => [i.product_id, i.name]));
      setDone({ sent: r.sent, problems: r.items.filter((i) => i.result !== "created").map((i) => `${names[i.product_id] || "Product"}: ${i.message || "not sent"}`) });
      actionsChanged(); onSent?.();
    } catch (e) { setError(e?.message || "The request could not be sent. Nothing was saved."); }
    finally { setBusy(false); }
  };
  return (
    <Modal open onClose={busy ? undefined : onClose} title="Suggest tax codes" icon={Percent} size="lg"
      description="Check every row. The Finance Approver gets one request and decides it once; nothing is used before that."
      footer={done ? <Button variant="primary" onClick={onClose}>Done</Button> : (
        <>
          <Button onClick={onClose} disabled={busy}>Cancel</Button>
          <Button variant="primary" loading={busy} disabled={!items.length} onClick={send}>Send {items.length} for approval</Button>
        </>
      )}>
      {error && <p role="alert" className="mb-3 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">{error}</p>}
      {done ? (
        <div role="status" className="space-y-2 text-sm">
          <p className="font-semibold text-emerald-900">{done.sent === 1 ? "1 product was" : `${done.sent} products were`} sent to the Finance Approver.</p>
          {done.problems.length > 0 && <ul className="list-disc pl-5 text-amber-950">{done.problems.map((p) => <li key={p}>{p}</li>)}</ul>}
        </div>
      ) : !data ? (error ? null : <div role="status" aria-label="Loading suggestions" className="space-y-2"><Skeleton className="h-14 w-full" /><Skeleton className="h-14 w-full" /></div>) : (
        <ul className="divide-y divide-slate-100 rounded-xl border border-slate-200" data-testid="tax-code-rows">
          {data.items.map((i) => {
            const [word, tone] = CHIP[i.state] || CHIP.none;
            const editable = ["suggested", "none"].includes(i.state);
            return (
              <li key={i.product_id} data-testid={`tax-code-${i.product_id}`} className="grid gap-2 p-3 text-sm sm:grid-cols-[minmax(0,1fr)_16rem] sm:items-center">
                <div className="min-w-0">
                  <p className="font-medium text-slate-900 wrap-anywhere">{i.name} <span className={`ml-1 inline-flex rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}>{word}</span></p>
                  <p className="text-xs text-slate-600">{[i.company && `Sold by ${i.company}`, i.note].filter(Boolean).join(" · ")}</p>
                </div>
                {editable ? (
                  <Select aria-label={`Tax code for ${i.name}`} value={choice[i.product_id] || ""} placeholder="Leave it out"
                    onChange={(v) => setChoice((c) => ({ ...c, [i.product_id]: String(v || "") }))}
                    options={data.codes.map((c) => ({ value: String(c.tax_code_id), label: [c.code, c.name || c.description].filter(Boolean).join(" · ") }))} />
                ) : <p className="text-slate-700">{i.current_code || "No code is suggested"}</p>}
              </li>
            );
          })}
        </ul>
      )}
    </Modal>
  );
}
