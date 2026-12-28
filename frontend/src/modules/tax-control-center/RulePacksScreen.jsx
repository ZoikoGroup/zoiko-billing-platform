import { useEffect, useId, useMemo, useState } from "react";
import { ShieldCheck } from "lucide-react";

import { canWriteTaxRegistry } from "./access";
import { getRulePackCatalogue, listRulePacks, registerRulePack } from "./taxRegistryService";
import {
  CountryCell, CountryFilter, DetailModal, InlineError, LoadMore, MUTED, PANEL, STRONG, ShowWithdrawn, TaxStatusBadge, TaxTable, useCursorList,
} from "./shared";
import { CodeHash, PackDetail, PackStatus, PackTitle, RunsCode, packLabel } from "./RulePackDetail";
import { RulePackCatalogue } from "./RulePackCatalogue";
import { countriesOf, inForceText, marketsSummary, packCountry } from "./rulePackLabels";

import { platformRolesOf } from "../../config/roles";
/* P7 Rule packs: the native packs available in code (their declarations, live source status) and their registry versions.
 * One version's panel is in RulePackDetail.jsx, the cards of the coded packs in RulePackCatalogue.jsx. */

/* The columns need about 1050px on one line each, so the row id and the golden tests sit under the pack name, and the
 * markets under the country (item 41). Below 1024px each row is a card. */
const COLUMNS = [
  { key: "pack", label: "Pack", nowrap: true, heading: true, render: (r) => (
    <>
      <span className="font-semibold">{r.code} v{r.version}</span>
      <span className={`block text-xs ${MUTED}`}>#{r.id} · {r.golden_test_report
        ? `Golden tests: ${r.golden_test_report.passed} passed, ${r.golden_test_report.failed} failed` : "Golden tests: not attached"}</span>
    </>
  ) },
  { key: "country", label: "Country", render: (r) => {
    const country = packCountry(r.markets);
    return country ? <span className="[&>span]:py-0 [&>span]:text-[13px]"><CountryCell code={country} sub={marketsSummary(r.markets)} /></span> : marketsSummary(r.markets) || "—";
  } },
  { key: "status", label: "Status", nowrap: true, render: (r) => <PackStatus pack={r} /> },
  { key: "in_force", label: "In force", nowrap: true, render: inForceText },
  { key: "integrity", label: "Code hash", nowrap: true, render: (r) => (
    <>
      <CodeHash hash={r.code_hash} label={`code hash of ${r.code} v${r.version}`} />
      {r.integrity === "MATCH" && (
        <span className="flex items-center gap-1 text-xs text-emerald-800 dark:text-emerald-300" title="The running code matches the approved hash">
          <ShieldCheck size={13} aria-hidden="true" />Code matches
        </span>
      )}
      {r.integrity && r.integrity !== "MATCH" && <span className="block"><TaxStatusBadge status={`INTEGRITY_${r.integrity}`} /></span>}
    </>
  ) },
  { key: "runs", label: "Runs code", nowrap: true, render: (r) => (r.runs
    ? <><RunsCode pack={r} compact />{r.newer_code_versions?.length
        ? <span className="block text-xs font-semibold text-amber-800 dark:text-amber-200">Newer code: v{r.newer_code_versions[r.newer_code_versions.length - 1]}</span> : null}</>
    : "—") },
];

export default function RulePacksScreen({ user }) {
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const list = useCursorList(({ cursor }) => listRulePacks({ includeWithdrawn: showWithdrawn, cursor }), [showWithdrawn]);
  const [catalogue, setCatalogue] = useState([]);
  const [catalogueError, setCatalogueError] = useState(null);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    getRulePackCatalogue().then((d) => setCatalogue(d?.items || [])).catch((err) => setCatalogueError(err?.message));
  }, [list.items.length]);

  const register = async (code, version) => {
    setBusy(version ? `${code}@${version}` : code);
    setError(null);
    try {
      setOpen(await registerRulePack(version ? { code, version } : { code }));
      list.reload();
    } catch (err) {
      setError(err?.message || "Couldn't register the pack.");
    } finally {
      setBusy(null);
    }
  };

  const [country, setCountry] = useState("");
  const countryId = useId();
  const rows = useMemo(() => list.items.filter((r) => !country || countriesOf(r.markets).includes(country)), [list.items, country]);
  const codes = useMemo(() => [...list.items, ...catalogue].flatMap((p) => countriesOf(p.markets)), [list.items, catalogue]);

  return (
    <section className={PANEL} aria-labelledby="packs-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="packs-title" className={`text-lg font-bold ${STRONG}`}>Rule packs</h2>
          <p className={`text-sm ${MUTED}`}>A coded pack stays a draft, ignored by the engine, until a second person approves and publishes it.</p>
        </div>
        <CountryFilter id={countryId} value={country} onChange={setCountry} codes={codes} />
      </div>
      <InlineError message={error || catalogueError || list.error} />
      <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>Available in code</h3>
      <RulePackCatalogue items={catalogue} country={country} canWrite={canWrite} busy={busy} onRegister={register} />
      <div className="mb-2 mt-6 flex flex-wrap items-center justify-between gap-2">
        <h3 className={`text-sm font-bold ${STRONG}`}>Registry versions</h3>
        <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />
      </div>
      <TaxTable caption="Rule-pack registry versions" columns={COLUMNS} rows={rows} onOpen={setOpen} cards
                empty={country ? "No pack for this country (in the rows loaded)." : "No pack is registered yet."} />
      <LoadMore list={list} noun="versions" />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer" title={open && <PackTitle pack={open} />}
                   label={open ? packLabel(open) : ""}>
        {open && <PackDetail key={open.id} pack={open} user={user} onChanged={(updated) => { setOpen(updated); list.reload(); }} />}
      </DetailModal>
    </section>
  );
}
