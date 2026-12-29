import { useEffect, useId, useMemo, useState } from "react";
import { ChevronDown, Plus } from "lucide-react";

import { Button, FormModal } from "../../components/billing-ui";
import { CountryCell, CountryFlag, MUTED, STRONG, countryName, humanize } from "./shared";
import { SourceDependencies, shortHash } from "./RulePackDetail";
import { countriesOf, marketsSummary, packCountry } from "./rulePackLabels";

/* The packs in code, grouped by country (28 Dec 2026, item 42). Every pack is a card of its own, and everything about it,
 * its sources included, is inside that card. Groups are closed while the filter is "All countries" and open for the country
 * chosen. */

const SEVERAL = "SEVERAL";
const CHIP = {
  amber: "border-amber-200 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200",
  green: "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-200",
  slate: "border-slate-200 bg-slate-50 text-slate-700 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200",
};
const Chip = ({ tone, children }) => (
  <span className={`whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-semibold ${CHIP[tone]}`}>{children}</span>
);
const missing = (p) => (p.versions || []).filter((v) => !v.registered).length;

const REGISTER_HELP = "Adds this version to the registry as a draft. Nothing uses it until a second person approves and publishes it.";

/** The version to register: the newest one kept in retention.json, because only a kept version can be published (item 162). */
export function suggestedVersion(versions = []) {
  const kept = versions.filter((v) => v.retained);
  return kept[kept.length - 1] || null;
}
/** "Usually not needed" and the like, in words; null for the suggested one. */
function versionNote(v, versions) {
  const best = suggestedVersion(versions);
  if (!best || v === best) return null;
  return versions.indexOf(v) < versions.indexOf(best) ? "Older: usually not needed" : "Newer, but not in retention.json yet, so it can't be published";
}

function RegisterModal({ pack, busy, onClose, onRegister }) {
  const name = useId();
  const versions = useMemo(() => [...(pack?.versions || [])].reverse(), [pack]);        // newest first
  const best = suggestedVersion(pack?.versions);
  const [chosen, setChosen] = useState("");
  useEffect(() => {
    const open = versions.filter((v) => !v.registered);
    setChosen((open.find((v) => v === best) || (best ? null : open[0]))?.version || "");
  // eslint-disable-next-line react-hooks/exhaustive-deps -- only when it opens for a pack
  }, [pack]);
  return (
    <FormModal open={Boolean(pack)} onClose={onClose} busy={Boolean(busy)} title={pack ? `Register a version of ${pack.code}` : ""} submitLabel={chosen ? `Register v${chosen} as a draft` : "Register"}
               submitDisabled={!chosen} description={REGISTER_HELP} onSubmit={() => { if (chosen) { onRegister(pack.code, chosen); onClose(); } }}>
      <fieldset className="space-y-2">
        <legend className={`mb-2 text-sm font-semibold ${STRONG}`}>Which version?</legend>
        {versions.map((v) => {
          const note = versionNote(v, pack.versions);
          return (
            <label key={v.version} className={`flex items-start gap-3 rounded-xl border p-3 text-sm ${v.registered ? "opacity-70" : "cursor-pointer"} ${
              chosen === v.version ? "border-blue-700 bg-blue-50 dark:bg-blue-950" : "border-slate-200 dark:border-slate-700"}`}>
              <input type="radio" required name={name} value={v.version} checked={chosen === v.version} disabled={v.registered} onChange={() => setChosen(v.version)} className="mt-1" />
              <span className={`min-w-0 flex-1 ${STRONG}`}>
                <span className="font-semibold">v{v.version}</span>
                {v === best && <span className="ml-2"><Chip tone="green">Use this one: it is in retention.json</Chip></span>}
                {v.registered && <span className="ml-2"><Chip tone="slate">Already registered</Chip></span>}
                {note && !v.registered && <span className={`block text-xs ${MUTED}`}>{note}</span>}
                <span className={`block break-all text-xs ${MUTED}`}>{v.class_name} · code hash <code>{v.code_hash || "none"}</code></span>
              </span>
            </label>
          );
        })}
      </fieldset>
    </FormModal>
  );
}

function PackCard({ pack, canWrite, busy, onRegister, onChoose }) {
  const country = packCountry(pack.markets);
  const versions = pack.versions || [];
  const best = suggestedVersion(versions);
  // Nothing left to suggest once the kept version is registered; the others keep their own buttons below.
  const offer = best ? !best.registered : versions.some((v) => !v.registered);
  return (
    <li className="rounded-xl border border-slate-300 bg-white p-3 dark:border-slate-600 dark:bg-slate-900" aria-label={pack.code}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h5 className={`flex min-w-0 items-center gap-2 text-sm font-semibold ${STRONG}`}>
          {country && <CountryFlag code={country} />}<span className="min-w-0 break-words">{pack.code}</span>
        </h5>
        {canWrite && offer && (
          <Button size="sm" icon={Plus} loading={busy === pack.code} title="Asks which version, then adds it to the registry as a draft." onClick={() => onChoose(pack)}>Register draft</Button>
        )}
      </div>
      <p className={`mt-1 text-xs ${MUTED}`}>
        {marketsSummary(pack.markets)} · rounding {humanize(pack.rounding_rule)} / {humanize(pack.rounding_mode)}
      </p>
      {versions.length > 0 && (
        <ul className="mt-2 space-y-2 text-xs" aria-label={`Coded versions of ${pack.code}`}>
          {versions.map((v) => (
            <li key={v.version} className="flex flex-wrap items-center gap-x-2 gap-y-1">
              <span className={`font-semibold ${STRONG}`}>v{v.version}</span>
              <Chip tone={v.registered ? "green" : "amber"}>{v.registered ? "Registered" : "Not registered"}</Chip>
              {v.retained && <Chip tone="slate">In retention.json</Chip>}
              {!v.registered && versionNote(v, versions) && <span className={MUTED}>{versionNote(v, versions)}</span>}
              <span className={MUTED}>{v.class_name}</span>
              <code className={MUTED} title={v.code_hash || ""}>{shortHash(v.code_hash)}</code>
              {v.source_refs?.length > 0 && <span className={MUTED}>Sources: {v.source_refs.join(", ")}</span>}
              {canWrite && !v.registered && (
                <Button size="sm" loading={busy === `${pack.code}@${v.version}`} title={REGISTER_HELP} onClick={() => onRegister(pack.code, v.version)}>
                  Register v{v.version} as a draft
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className={`mt-2 space-y-0.5 text-xs ${MUTED}`}>
        {missing(pack) > 0 && <p>Not registered: code exists, no registry version yet.</p>}
        {best && <p>In retention.json: the code is kept, so the version can be published. &quot;Register draft&quot; suggests v{best.version}.</p>}
      </div>
      <div className="mt-3 border-t border-slate-200 pt-2 dark:border-slate-700">
        <h6 className={`mb-1 text-xs font-semibold ${MUTED}`}>Sources of {pack.code} v{pack.version}</h6>
        <SourceDependencies deps={pack.source_dependencies} />
      </div>
    </li>
  );
}

function Group({ group, open, onToggle, children }) {
  const id = useId();
  const n = group.packs.length;
  const gaps = group.packs.reduce((sum, p) => sum + missing(p), 0);
  return (
    <section className="rounded-xl border border-slate-200 bg-slate-50/60 dark:border-slate-700 dark:bg-slate-800/40">
      <h4>
        <button type="button" onClick={onToggle} aria-expanded={open} aria-controls={id}
          className="flex min-h-11 w-full items-center justify-between gap-3 rounded-xl px-3 py-1.5 text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-brand/50">
          <span className={`flex min-w-0 flex-wrap items-center gap-x-3 ${STRONG}`}>
            {group.key === SEVERAL ? <span className="font-medium">Several countries</span> : <CountryCell code={group.key} />}
            <span className={`text-xs ${MUTED}`}>{n} pack{n === 1 ? "" : "s"}{gaps ? ` · ${gaps} version${gaps === 1 ? "" : "s"} not registered` : ""}</span>
          </span>
          <ChevronDown size={16} aria-hidden="true" className={`shrink-0 text-slate-500 transition-transform ${open ? "rotate-180" : ""}`} />
        </button>
      </h4>
      <div id={id} hidden={!open} className="px-3 pb-3">{open && children}</div>
    </section>
  );
}

export function RulePackCatalogue({ items, country, canWrite, busy, onRegister }) {
  const [toggled, setToggled] = useState({});
  const [choosing, setChoosing] = useState(null);
  const groups = useMemo(() => {
    const by = {};
    items.filter((p) => !country || countriesOf(p.markets).includes(country))
      .forEach((p) => { const key = packCountry(p.markets) || SEVERAL; (by[key] = by[key] || []).push(p); });
    const name = (k) => (k === SEVERAL ? "\uffff" : String(countryName(k)));
    return Object.keys(by).sort((a, b) => name(a).localeCompare(name(b))).map((key) => ({ key, packs: by[key] }));
  }, [items, country]);
  if (!groups.length) return <p className={`text-sm ${MUTED}`}>{country ? "No pack in code for this country." : "No pack in code."}</p>;
  return (
    <div className="space-y-2">
      {groups.map((g) => {
        const k = `${country}|${g.key}`;                     // a new filter starts from its own default
        const open = toggled[k] ?? Boolean(country);
        return (
          <Group key={g.key} group={g} open={open} onToggle={() => setToggled((t) => ({ ...t, [k]: !open }))}>
            <ul className="space-y-3">
              {g.packs.map((p) => <PackCard key={p.code} pack={p} canWrite={canWrite} busy={busy} onRegister={onRegister} onChoose={setChoosing} />)}
            </ul>
          </Group>
        );
      })}
      <RegisterModal pack={choosing} busy={busy} onClose={() => setChoosing(null)} onRegister={onRegister} />
    </div>
  );
}
