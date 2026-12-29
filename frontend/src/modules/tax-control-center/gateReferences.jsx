import { useCallback, useEffect, useId, useState } from "react";

import { Button, FORM_CONTROL_CLASS } from "../../components/billing-ui";
import { shortClassLabel } from "./gates";
import { getEvidenceBundle, getGateReferences } from "./taxRegistryService";
import { MUTED, STRONG, formatShortDate, saveFile } from "./shared";
import { plainError } from "./guide";

/* "Insert reference" of a launch gate (29 Dec 2026, items 167, 170 to 172): what the registry holds for the market's
 * country, in groups, with what this gate is about first. Several can be chosen at once. */

/** The groups each gate is about, best first; the rest follow under "Other records". */
export const FITS = { "01": ["primary_sources"], "02": ["primary_sources", "sources"], "03": ["regression", "golden_reports"], "04": ["fixtures", "golden_reports"],
                      "06": ["exports"], "07": ["own"] };
export const REFERENCE_MAX = 1000;             // the backend's own limit
const SEPARATOR = "; ";

export const ownReference = (v) => `Market availability #${v.id}, ${v.jurisdiction_code} ${v.tax_type}, ${shortClassLabel(v.transaction_class).toLowerCase()}`;

/** The groups for a gate, those that fit first. */
export function groupsFor(no, groups, existing) {
  const all = [...(existing && no === "07" ? [{ key: "own", label: "This draft", items: [ownReference(existing)] }] : []), ...(groups || [])].filter((g) => g.items.length);
  const fits = (FITS[no] || []).map((key) => all.find((g) => g.key === key)).filter(Boolean);
  return { fits, others: all.filter((g) => !fits.includes(g)) };
}

/** The evidence text with exactly these references chosen; what a person typed themselves stays in front. */
export function joinReferences(text, known, chosen) {
  let own = String(text || "");
  // Longest first: one reference can be the beginning of another.
  for (const ref of [...known].sort((a, b) => b.length - a.length)) own = own.split(ref).join("");
  const typed = own.split(";").map((part) => part.trim()).filter(Boolean);
  return [...typed, ...chosen].join(SEPARATOR);
}

export function useGateReferences(country) {
  const [state, setState] = useState({ groups: null, error: null });
  const load = useCallback(() => (country ? Promise.resolve(getGateReferences(country))
    .then((d) => setState({ groups: d?.groups || [], error: null }))
    .catch((err) => setState({ groups: null, error: plainError(err, "Couldn't load the references.") })) : Promise.resolve()), [country]);
  useEffect(() => { setState({ groups: null, error: null }); load(); }, [load]);
  return { ...state, load, country };
}

const LINK_BUTTON = "min-h-6 text-xs font-semibold text-brand-700 underline underline-offset-2 max-sm:min-h-11 dark:text-brand-300";

function Picker({ gate, refs, existing, value, onDone, onCancel }) {
  const id = useId();
  const { fits, others } = groupsFor(gate.no, refs.groups, existing);
  const known = [...fits, ...others].flatMap((g) => g.items);
  const [chosen, setChosen] = useState(() => known.filter((item) => String(value || "").includes(item)));
  const [find, setFind] = useState("");
  const wanted = find.trim().toLowerCase();
  const result = joinReferences(value, known, known.filter((k) => chosen.includes(k)));
  const long = result.length > REFERENCE_MAX;
  const toggle = (item) => setChosen((c) => (c.includes(item) ? c.filter((x) => x !== item) : [...c, item]));
  const group = (g) => {
    const items = g.items.filter((item) => !wanted || item.toLowerCase().includes(wanted) || chosen.includes(item));
    return items.length > 0 && (
      <fieldset key={g.key} className="min-w-0">
        <legend className={`text-xs font-bold ${STRONG}`}>{g.label}</legend>
        {items.map((item) => (
          <label key={item} className={`flex cursor-pointer items-start gap-2 py-1 text-xs max-sm:py-2.5 ${STRONG}`}>
            <input type="checkbox" className="mt-0.5 shrink-0" checked={chosen.includes(item)} onChange={() => toggle(item)} />
            <span className="min-w-0 break-words">{item}</span>
          </label>
        ))}
      </fieldset>
    );
  };
  if (!known.length) return <p className={`text-xs ${MUTED}`}>Nothing is recorded for this country yet: no captured source, rate, rule pack, regression run or export.</p>;
  return (
    <div role="group" aria-label={`References for gate ${gate.no}`} className="space-y-2 rounded-lg border border-slate-300 p-3 dark:border-slate-600">
      {known.length > 8 && (
        <input id={id} type="search" autoComplete="off" aria-label={`Find a reference for gate ${gate.no}`} placeholder="Find a source, pack or run" className={FORM_CONTROL_CLASS} value={find} onChange={(e) => setFind(e.target.value)}
               onKeyDown={(e) => { if (e.key === "Enter") e.preventDefault(); }} />
      )}
      <div className="max-h-64 space-y-2 overflow-y-auto pr-1">
        {fits.length > 0 && <p className={`text-xs font-semibold ${MUTED}`}>For this gate</p>}
        {fits.map(group)}
        {fits.length > 0 && others.length > 0 && <p className={`border-t border-slate-200 pt-2 text-xs font-semibold dark:border-slate-700 ${MUTED}`}>Other records of this country</p>}
        {others.map(group)}
      </div>
      {long && <p role="alert" className="text-xs text-red-700 dark:text-red-300">Together these are {result.length} characters; the field holds {REFERENCE_MAX}. Choose fewer.</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Button type="button" size="sm" variant="primary" disabled={long} onClick={() => onDone(result)}>{chosen.length > 1 ? `Insert ${chosen.length} references` : "Insert"}</Button>
        <Button type="button" size="sm" onClick={onCancel}>Cancel</Button>
      </div>
    </div>
  );
}

export function InsertReference({ gate, refs, existing, value, onPick }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="mt-1.5 space-y-1">
      {!open ? (
        <button type="button" className={LINK_BUTTON} onClick={() => { setOpen(true); if (refs.error) refs.load(); }}>
          Insert reference<span className="sr-only"> for gate {gate.no}</span>
        </button>
      ) : !refs.country ? <p role="status" className={`text-xs ${MUTED}`}>Choose the jurisdiction first: only its own records are offered.</p>
        : refs.error ? <p role="alert" className="text-xs text-red-700 dark:text-red-300">{refs.error}</p>
          : !refs.groups ? <p className={`text-xs ${MUTED}`}>Loading the references…</p>
            : <Picker gate={gate} refs={refs} existing={existing} value={value} onDone={(text) => { onPick(text); setOpen(false); }} onCancel={() => setOpen(false)} />}
      {gate.no === "06" && refs.groups && !refs.groups.find((g) => g.key === "exports")?.items.length && <ExportNow existing={existing} refs={refs} onPick={onPick} />}
      {gate.no === "07" && !existing && <p className={`text-xs ${MUTED}`}>Save the draft first to get its number. It is then offered here with one click.</p>}
    </div>
  );
}

/** Gate 06 wants proof that evidence can be exported: do it from here, and refer to that export. */
function ExportNow({ existing, refs, onPick }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  if (!existing) return <p className={`text-xs ${MUTED}`}>There is no evidence export yet. Save the draft first, then export its evidence here with Amend.</p>;
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const bundle = await getEvidenceBundle("market_availability", existing.id, "json");
      saveFile(`tax-evidence-market_availability-${existing.id}.json`, JSON.stringify(bundle, null, 2), "application/json");
      onPick(`Evidence export of market availability ${existing.id}, ${formatShortDate(bundle?.generated_at || new Date().toISOString())}, SHA-256 ${String(bundle?.bundle_sha256 || "").slice(0, 12)}`);
      refs.load();
    } catch (err) { setError(plainError(err, "The export failed.")); } finally { setBusy(false); }
  };
  return (
    <div className="text-xs">
      <span className={MUTED}>There is no evidence export yet. </span>
      <button type="button" className={LINK_BUTTON} disabled={busy} title="Downloads this draft's evidence, records the export and fills in the reference." onClick={run}>{busy ? "Exporting…" : "Export evidence now"}</button>
      {error && <p role="alert" className="text-red-700 dark:text-red-300">{error}</p>}
    </div>
  );
}
