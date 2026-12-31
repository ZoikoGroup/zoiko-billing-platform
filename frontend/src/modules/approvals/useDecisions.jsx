import { useState } from "react";
import { Link } from "react-router-dom";
import { approveItem, rejectItem } from "../../service/approvalsService";
import DecisionDialog, { approveBody } from "./DecisionDialog";
import ReviewDrawer from "./ReviewDrawer";

// What happens after an approval, for the message on top of the list (item 123).
const NEXT_STEP = {
  credit_note: "The billing team can now issue it to the customer.", refund: "The billing team can now process it.",
  write_off: "The billing team can now carry it out.", debit_note: "It was issued with its number and tax.",
  activation: "Zoiko decides it next.", approval_threshold: "The new limit is in use from now on.",
  provider_connection: "The company can use the provider for tax now.", provider_mode_change: "The new mode is in use from now on.",
  provider_resume: "Tax quotes go to the provider again.", shadow_run: "New invoices are compared from now on.",
  remediation_batch: "The correction was carried out.", manual_resolution: "These districts are used for this address from now on.",
};

const some = (n) => `${n} ${n === 1 ? "product" : "products"}`;
/** Only the ticked products of a tax code request (item 389), said the same way in the dialog as it is sent. */
const onlyChosen = (item, lines) => (!lines || lines.length === item.lines.length ? item : {
  ...item, chosen: lines, title: `Tax codes for ${lines.length} of ${some(item.lines.length)}`,
  consequence: `${lines.length === 1 ? "This product uses its" : "These products use their"} new tax code from now on. The other ${item.lines.length - lines.length} keep waiting. Each product is recorded.`,
});

/** What happened to each product, with the ones that failed by name. */
function LinesResult({ out, item, rejected }) {
  return (
    <>
      {out.decided} {rejected ? "rejected. The person who asked is told your reason." : "approved."}
      {out.waiting ? ` ${some(out.waiting)} still ${out.waiting === 1 ? "waits" : "wait"}.` : ""}
      {(out.failed || []).map((f) => <span key={f.line} className="block">Not {rejected ? "rejected" : "approved"}: {f.product ? `${f.product}. ` : ""}{f.message}</span>)}
      {!rejected && !out.waiting && item.next_link ? <> <Link to={item.next_link} className="font-semibold underline">Go to step 6: customer addresses</Link></> : null}
    </>
  );
}

/** The review panel and the decision dialog of Approvals and My work, in one place. `reload` reads the list again. */
export default function useDecisions({ reload, onDone }) {
  const [review, setReview] = useState(null);       // the item shown in the drawer
  const [dialog, setDialog] = useState(null);       // { item, mode }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const decide = (item, mode, lines) => { setError(null); setDialog({ item: onlyChosen(item, lines), mode }); };
  const submit = async ({ reason, override_reason, code }) => {
    const { item, mode } = dialog;
    setBusy(true);
    setError(null);
    try {
      let out;
      if (mode === "reject") out = await (item.chosen ? rejectItem(item.type, item.id, reason, item.version, item.chosen) : rejectItem(item.type, item.id, reason, item.version));
      else out = await approveItem(item.type, item.id, approveBody(item, { reason, override_reason, code }));
      setDialog(null);
      setReview(null);
      if (out?.decided != null) onDone(<LinesResult out={out} item={item} rejected={mode === "reject"} />);
      else onDone(<>{item.title} {mode === "reject" ? "rejected. The person who asked is told your reason." : `approved.${NEXT_STEP[item.type] ? ` ${NEXT_STEP[item.type]}` : ""}`}{item.link ? <> <Link to={item.link} className="font-semibold underline">Open {item.title.charAt(0).toLowerCase() + item.title.slice(1)}</Link></> : null}</>);
      await reload();
    } catch (err) {
      setError(err?.message || "The action failed.");
      if (err?.status === 409) reload();            // changed or already decided: show the current list behind the message
    } finally {
      setBusy(false);
    }
  };
  const panels = (
    <>
      {review ? <ReviewDrawer item={review} suspended={Boolean(dialog)} onClose={() => setReview(null)} onDecide={decide} /> : null}
      {dialog ? <DecisionDialog item={dialog.item} mode={dialog.mode} busy={busy} error={error} onCancel={() => { if (!busy) setDialog(null); }} onSubmit={submit} /> : null}
    </>
  );
  return { setReview, decide, panels };
}
