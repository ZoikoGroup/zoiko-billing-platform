import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CopyPlus, FileInput } from "lucide-react";

import { Button, FormModal, Skeleton } from "../../components/billing-ui";
import { draftAll, getDraftAll, getGateFill } from "./launchService";
import { GATES } from "./gates";
import { MUTED, apiEnum, STRONG, TaxStatusBadge, errorNode } from "./shared";
import { plainError } from "./guide";

const LINK = "font-semibold text-brand-700 underline underline-offset-2 dark:text-brand-300";

/** Item 237: asks the server what the app's own records say for each gate. `market` = {jurisdiction_id, tax_type_id, ...}. */
export function useGateFill(market) {
  const [filled, setFilled] = useState({});                  // gate key -> what the records gave
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const ready = Boolean(market.jurisdiction_id && market.tax_type_id && market.transaction_class && market.mode);
  const key = `${market.jurisdiction_id}|${market.tax_type_id}|${market.transaction_class}|${market.mode}`;
  useEffect(() => { setFilled({}); setError(null); }, [key]);      // another market: what was filled for the old one says nothing
  const fill = async (gates, wanted) => {
    setBusy(true); setError(null);
    try {
      const { gates: found } = await getGateFill({ jurisdiction_id: Number(market.jurisdiction_id), tax_type_id: Number(market.tax_type_id),
        transaction_class: apiEnum(market.transaction_class), mode: apiEnum(market.mode), ...(market.version_id ? { version_id: market.version_id } : {}) });
      const next = { ...gates }, said = {};
      for (const g of wanted) {
        const f = found[g];
        if (!f) continue;
        said[g] = f;
        if (f.evidence_ref || f.status === "NOT_APPLICABLE") next[g] = { status: f.status, evidence_ref: f.evidence_ref || "", notes: f.notes || "" };
      }
      setFilled((x) => ({ ...x, ...said }));
      return next;
    } catch (e) { setError(plainError(e, "The records could not be read. Fill the gate yourself.")); return null; }
    finally { setBusy(false); }
  };
  return { filled, busy, error, ready, fill };
}

export function FillButton({ fill, gates, wanted, onChange, children, label }) {
  return (
    <Button type="button" size="sm" icon={FileInput} loading={fill.busy} disabled={!fill.ready} aria-label={label} title={fill.ready ? undefined : "Choose the jurisdiction and tax type first."}
      onClick={async () => { const next = await fill.fill(gates, wanted); if (next) onChange(next); }}>{children}</Button>
  );
}

/** Where a gate's text came from, or what is missing. It goes away once the person changed the text. */
export function FilledFrom({ said, entry }) {
  if (!said) return null;
  const kept = said.evidence_ref ? entry?.evidence_ref === said.evidence_ref : said.status === "NOT_APPLICABLE" && entry?.status === "NOT_APPLICABLE";
  if (!kept && !said.missing) return null;
  return (
    <div className="mt-1 space-y-0.5 text-xs" data-testid="filled-from" role="status">
      {kept && said.from?.length > 0 && <p className={MUTED}>From the records: {said.from.map((f, i) => <span key={`${f.link}-${i}`}>{i ? ", " : ""}<Link to={f.link} target="_blank" className={LINK}>{f.label}</Link></span>)}. You can change it.</p>}
      {said.missing && <p className="font-medium text-amber-900 dark:text-amber-200">{said.missing}{!kept && said.from?.[0] ? <> <Link to={said.from[0].link} target="_blank" className={LINK}>{said.from[0].label}</Link></> : null}</p>}
    </div>
  );
}

/** Item 240: one draft per sale type the country's rule pack covers. The drafts are looked at first and none is submitted. */
export function DraftAllModal({ country, name, onClose, onDone }) {
  const [plan, setPlan] = useState(null);
  const [chosen, setChosen] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  useEffect(() => {
    let on = true;
    getDraftAll(country).then((d) => { if (on) { setPlan(d); setChosen(d.items.filter((i) => !i.existing).map((i) => i.transaction_class)); } })
      .catch((e) => on && setError(plainError(e, "The drafts could not be prepared.")));
    return () => { on = false; };
  }, [country]);
  const submit = async () => {
    if (!chosen.length) { setError("Choose at least one sale type."); return; }
    setBusy(true); setError(null);
    try { onDone((await draftAll(country, chosen.map(apiEnum))).items); } catch (e) { setError(plainError(e, "The drafts could not be saved.")); } finally { setBusy(false); }
  };
  const toggle = (k) => setChosen((c) => (c.includes(k) ? c.filter((x) => x !== k) : [...c, k]));
  return (
    <FormModal open onClose={onClose} onSubmit={submit} busy={busy} error={errorNode(error)} size="lg" icon={CopyPlus} title={`Draft all sale types for ${name}`}
      submitLabel={`Create ${chosen.length} draft${chosen.length === 1 ? "" : "s"}`} submitDisabled={!chosen.length}
      description="One draft per sale type, with the gates filled in from the records. Each one is still validated, submitted, approved and published.">
      {!plan ? (error ? null : <Skeleton className="h-40 w-full" />) : (
        <>
          <p className={`text-sm ${STRONG}`}>Rule pack: {plan.rule_pack.code} v{plan.rule_pack.version}</p>
          <ul className="space-y-2" data-testid="draft-all">
            {plan.items.map((i) => {
              const empty = GATES.filter((g) => i.gates?.[g.key]?.missing);
              return (
                <li key={i.transaction_class} className="rounded-xl border border-slate-200 p-3 text-sm dark:border-slate-700">
                  <label className={`flex min-h-6 items-start gap-2 font-semibold ${STRONG}`}>
                    <input type="checkbox" className="mt-1" disabled={Boolean(i.existing)} checked={chosen.includes(i.transaction_class)} onChange={() => toggle(i.transaction_class)} />
                    <span>{i.label}</span>
                  </label>
                  {i.existing ? <p className={`ml-6 flex flex-wrap items-center gap-2 text-xs ${MUTED}`}>Already there: #{i.existing.id} <TaxStatusBadge status={i.existing.status} /></p>
                    : (
                      <div className="ml-6 text-xs">
                        <p className={MUTED}>Filled in: gates {GATES.filter((g) => i.gates[g.key] && (i.gates[g.key].evidence_ref || i.gates[g.key].status === "NOT_APPLICABLE")).map((g) => g.no).join(", ") || "none"}. Gate 07 gets the draft's own number.</p>
                        {empty.length > 0 && <ul className="mt-1 list-disc pl-4 text-amber-900 dark:text-amber-200">{empty.map((g) => <li key={g.key}>Gate {g.no}: {i.gates[g.key].missing}</li>)}</ul>}
                      </div>
                    )}
                </li>
              );
            })}
          </ul>
        </>
      )}
    </FormModal>
  );
}
