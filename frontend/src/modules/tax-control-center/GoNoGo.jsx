import { useEffect, useId, useState } from "react";
import { Link } from "react-router-dom";
import { Download } from "lucide-react";

import { Button, FORM_CONTROL_CLASS, FormModal, Select, Skeleton } from "../../components/billing-ui";
import { exportGoNoGo, getGoNoGo, signGate } from "./launchService";
import { InlineError, MUTED, PANEL, STRONG, errorNode, formatShortDateTime, saveFile, useStepUp } from "./shared";
import SmartReason from "../../components/SmartReason";

/* Items 243 and 244: the go/no-go record. The decision line is worked out by the server from the gates and the named sign-offs;
 * nobody types it, and a gate can't be signed by somebody who made its evidence. */

const TONE = { "NO-GO": "border-red-300 bg-red-50 text-red-950", "CONDITIONAL GO": "border-amber-300 bg-amber-50 text-amber-950", GO: "border-emerald-300 bg-emerald-50 text-emerald-950" };
const STATE = { go: ["GO", "bg-emerald-100 text-emerald-900"], no_go: ["NO-GO", "bg-red-100 text-red-900"], open: ["Open", "bg-slate-200 text-slate-800"],
  unsigned: ["Not signed", "bg-amber-100 text-amber-900"] };

function SignModal({ gate, onClose, onSigned, country }) {
  const id = useId();
  const [form, setForm] = useState({ decision: gate.done ? "" : "NO-GO", reason: "", evidence_link: gate.link || "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const stepUp = useStepUp("Signing a go/no-go gate needs a fresh code.");
  const submit = async () => {
    if (form.reason.trim().length < 10) { setError("Give a reason of at least 10 characters."); return; }
    setBusy(true); setError(null);
    try {
      const r = await stepUp.run((factor) => signGate(country, gate.key, { decision: form.decision, reason: form.reason.trim(), evidence_link: form.evidence_link.trim() || undefined, fingerprint: gate.fingerprint, ...factor }));
      if (r) onSigned(r);
    } catch (e) { setError(e?.message || "The sign-off could not be saved."); } finally { setBusy(false); }
  };
  return (
    <>
      <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} title={`Sign off: ${gate.label}`} submitLabel="Sign" submitDisabled={!form.decision}
        description={gate.detail || "Look at the evidence before you sign. Your name and the time are recorded."}>
        <div>
          <label htmlFor={`${id}-d`} className={`mb-1 block text-sm font-semibold ${STRONG}`}>Decision</label>
          <Select id={`${id}-d`} value={form.decision} placeholder="Choose…" onChange={(decision) => setForm((f) => ({ ...f, decision }))}
            options={[...(gate.done ? [{ value: "GO", label: "GO" }] : []), { value: "NO-GO", label: "NO-GO" }]} />
          {!gate.done && <p className={`mt-1 text-xs ${MUTED}`}>This gate is still open, so it can only be signed NO-GO.</p>}
        </div>
        <div>
          <label htmlFor={`${id}-r`} className={`mb-1 block text-sm font-semibold ${STRONG}`}>Reason</label>
          <textarea id={`${id}-r`} autoComplete="off" rows={3} maxLength={2000} className={FORM_CONTROL_CLASS} value={form.reason} onChange={(e) => setForm((f) => ({ ...f, reason: e.target.value }))} />
          <SmartReason ask={form.decision === "GO" ? { staff: true, action: "request", type: "gate_go", flag: gate.key, mode: country } : null} value={form.reason} onPick={(reason) => setForm((f) => ({ ...f, reason }))} />
        </div>
        <div>
          <label htmlFor={`${id}-l`} className={`mb-1 block text-sm font-semibold ${STRONG}`}>Evidence link</label>
          <input id={`${id}-l`} autoComplete="off" className={FORM_CONTROL_CLASS} value={form.evidence_link} onChange={(e) => setForm((f) => ({ ...f, evidence_link: e.target.value }))} />
          <p className={`mt-1 text-xs ${MUTED}`}>A page of this app, or an address that starts with https://.</p>
        </div>
      </FormModal>
      {stepUp.modal}
    </>
  );
}

export default function GoNoGo({ country, reloadKey }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [signing, setSigning] = useState(null);
  const [busy, setBusy] = useState(null);
  useEffect(() => {
    let on = true;
    setData(null); setError(null);
    getGoNoGo(country).then((d) => on && setData(d)).catch((e) => on && setError(e?.message || "The go/no-go record could not be loaded."));
    return () => { on = false; };
  }, [country, reloadKey]);
  const download = async (format) => {
    setBusy(format); setError(null);
    try { saveFile(`go-no-go-${country.toLowerCase()}-${new Date().toISOString().slice(0, 10)}.${format}`, await exportGoNoGo(country, format)); }
    catch (e) { setError(e?.message || "The record could not be exported."); } finally { setBusy(null); }
  };
  return (
    <section className={PANEL} aria-label="Go/no-go record" data-testid="go-no-go">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h2 className={`text-base font-semibold ${STRONG}`}>Go/no-go record</h2><p className={`text-xs ${MUTED}`}>Built only from recorded facts. The decision is worked out, never typed.</p></div>
        <div className="flex flex-wrap items-center gap-2"><span className={`text-xs ${MUTED}`}>Export go/no-go record:</span>
          {[["pdf", "PDF"], ["docx", "Word"]].map(([f, w]) => <Button key={f} size="sm" icon={Download} loading={busy === f} disabled={!data} onClick={() => download(f)}>{w}</Button>)}
        </div>
      </div>
      <InlineError message={error} />
      {!data && !error && <Skeleton className="mt-3 h-40 w-full" />}
      {data && (
        <>
          <div role="status" data-testid="decision" className={`mt-3 rounded-xl border p-4 ${TONE[data.decision] || TONE["NO-GO"]}`}>
            <p className="text-xl font-bold">{data.decision}</p><p className="text-sm">{data.why}</p>
          </div>
          <ul className="mt-4 space-y-2">
            {data.gates.map((g) => {
              const [word, tone] = STATE[g.state] || STATE.open;
              const s = g.sign_off;
              return (
                <li key={g.key} data-testid={`go-${g.key}`} className="rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-700">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0 flex-1 basis-64">
                      <p className={`flex flex-wrap items-center gap-2 font-semibold ${STRONG}`}>{g.label}<span className={`rounded-full px-2 py-0.5 text-xs font-semibold ${tone}`}>{word}</span>{g.internal && <span className={`text-xs font-normal ${MUTED}`}>internal test</span>}</p>
                      <p className={`text-xs ${MUTED}`}>Owner: {g.owner_role}</p>
                      {g.detail && <p className="mt-1 break-words">{g.detail}</p>}
                      {s && <p className={`mt-1 break-words text-xs ${s.current ? STRONG : "text-amber-900 dark:text-amber-200"}`}>{s.decision} by {s.by}, {formatShortDateTime(s.at)}: {s.reason}{s.current ? "" : " The evidence changed since then, so it must be signed again."}</p>}
                      {!g.can_sign && g.reason_if_not && <p className={`mt-1 text-xs ${MUTED}`}>{g.reason_if_not}{g.who_can_sign?.length ? ` It can be signed by ${g.who_can_sign.join(", ")}.` : ""}</p>}
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {g.link && <Link to={g.link} className="inline-flex min-h-9 items-center text-sm font-semibold text-brand-700 underline dark:text-brand-300">Open<span className="sr-only"> {g.label}</span></Link>}
                      {g.can_sign && <Button size="sm" onClick={() => setSigning(g)}>Sign off<span className="sr-only"> {g.label}</span></Button>}
                    </div>
                  </div>
                </li>
              );
            })}
          </ul>
        </>
      )}
      {signing && <SignModal gate={signing} country={country} onClose={() => setSigning(null)} onSigned={(r) => { setData(r); setSigning(null); }} />}
    </section>
  );
}
