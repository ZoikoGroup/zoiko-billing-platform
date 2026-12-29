import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { AlertTriangle, ShieldCheck } from "lucide-react";

import { canWriteTaxRegistry } from "./access";
import { getRulePackCatalogue, listRulePacks, registerRulePack } from "./taxRegistryService";
import {
  CountryCell, DetailModal, InlineError, LoadMore, MUTED, PANEL, STRONG, ShowWithdrawn, TaxTable, countryName, humanize, statusText, useCursorList, useSuccessToast,
} from "./shared";
import { LAST_CHANGE, needsMyAction, plainError, useCountryChoice, useListTools, useOpenFromLink, BY } from "./guide";
import { CodeHash, PackDetail, PackStatus, PackTitle, RunsCode, packLabel } from "./RulePackDetail";
import { RulePackCatalogue } from "./RulePackCatalogue";
import { countriesOf, inForceText, marketsSummary, packCountry } from "./rulePackLabels";

import { platformRolesOf } from "../../config/roles";
/* P7 Rule packs: the native packs available in code (their declarations, live source status) and their registry versions.
 * One version's panel is in RulePackDetail.jsx, the cards of the coded packs in RulePackCatalogue.jsx. */

/* The columns need about 1050px on one line each, so the row id and the golden tests sit under the pack name, and the
 * markets under the country (item 41). Below 1024px each row is a card. */
const COLUMNS = [
  { key: "pack", label: "Pack", nowrap: true, heading: true, sort: "text", sortValue: (r) => `${r.code} v${r.version}`, render: (r) => (
    <>
      <span className="font-semibold">{r.code} v{r.version}</span>
      <span className={`block text-xs ${MUTED}`}>#{r.id} · {r.golden_test_report
        ? `Golden tests: ${r.golden_test_report.passed} passed, ${r.golden_test_report.failed} failed` : "Golden tests: not attached"}</span>
    </>
  ) },
  { key: "country", label: "Country", sort: "text", sortValue: (r) => countryName(packCountry(r.markets)) || marketsSummary(r.markets), render: (r) => {
    const country = packCountry(r.markets);
    return country ? <span className="[&>span]:py-0 [&>span]:text-[13px]"><CountryCell code={country} sub={marketsSummary(r.markets)} /></span> : marketsSummary(r.markets) || "—";
  } },
  { key: "status", label: "Status", nowrap: true, sort: "status", render: (r) => <PackStatus pack={r} /> },
  { key: "in_force", label: "In force", nowrap: true, sort: "date", sortValue: (r) => r.valid_from, render: inForceText },
  { key: "integrity", label: "Code hash", nowrap: true, render: (r) => (
    <>
      <CodeHash hash={r.code_hash} label={`code hash of ${r.code} v${r.version}`} />
      {r.integrity === "MATCH" && (
        <span className="flex items-center gap-1 text-xs text-emerald-800 dark:text-emerald-300" title="The running code matches the approved hash">
          <ShieldCheck size={13} aria-hidden="true" />Code matches
        </span>
      )}
      {r.integrity && r.integrity !== "MATCH" && (
        <span className="flex max-w-[8.5rem] items-start gap-1 whitespace-normal text-xs font-semibold text-red-700 dark:text-red-300">
          <AlertTriangle size={13} className="mt-px shrink-0" aria-hidden="true" />{statusText(`INTEGRITY_${r.integrity}`)}
        </span>
      )}
    </>
  ) },
  { key: "runs", label: "Runs code", low: true, sort: "text", sortValue: (r) => r.runs?.class_name, render: (r) => (r.runs
    ? <><span className="block max-w-[8.5rem] [overflow-wrap:anywhere]"><RunsCode pack={r} compact /></span>{r.newer_code_versions?.length
        ? <span className="block text-xs font-semibold text-amber-800 dark:text-amber-200">Newer code: v{r.newer_code_versions[r.newer_code_versions.length - 1]}</span> : null}</>
    : "—") },
  { ...LAST_CHANGE, nowrap: false, low: true },
];

export default function RulePacksScreen({ user }) {
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const [showWithdrawn, setShowWithdrawn] = useState(false);
  const list = useCursorList(({ cursor }) => listRulePacks({ includeWithdrawn: showWithdrawn, cursor }), [showWithdrawn], { all: true });
  const toast = useSuccessToast("registered-toast");
  const [catalogue, setCatalogue] = useState([]);
  const [catalogueError, setCatalogueError] = useState(null);
  const [open, setOpen] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    getRulePackCatalogue().then((d) => setCatalogue(d?.items || [])).catch((err) => setCatalogueError(plainError(err, "Couldn't load the packs in code.")));
  }, [list.items.length]);

  const register = async (code, version) => {
    setBusy(version ? `${code}@${version}` : code);
    setError(null);
    try {
      setOpen(await registerRulePack(version ? { code, version } : { code }));
      list.reload();
      toast.show(`Registered as a draft. Next: Attach the golden-test report. ${BY.maker}`);
    } catch (err) {
      setError(plainError(err, "Couldn't register the pack."));
    } finally {
      setBusy(null);
    }
  };

  const [country, setCountry] = useCountryChoice();
  const codes = useMemo(() => [...list.items, ...catalogue].flatMap((p) => countriesOf(p.markets)), [list.items, catalogue]);
  useOpenFromLink(list.items, setOpen);
  const [params] = useSearchParams();
  const [link] = useState(() => ({ id: params.get("open"), section: params.get("section") }));        // the section is for the linked pack only
  const tools = useListTools({
    items: list.items, noun: "registry versions", country, setCountry, countryCodes: codes, countryOf: (r) => countriesOf(r.markets), needsMe: needsMyAction(user),
    searchText: (r) => `#${r.id} ${r.code} v${r.version} ${countryName(packCountry(r.markets)) || ""} ${marketsSummary(r.markets)} ${r.runs?.class_name || ""} ${humanize(r.status)}`,
    more: <ShowWithdrawn checked={showWithdrawn} onChange={setShowWithdrawn} />,
  });

  return (
    <section className={PANEL} aria-labelledby="packs-title">
      <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="packs-title" className={`text-lg font-bold ${STRONG}`}>Rule packs</h2>
          <p className={`text-sm ${MUTED}`}>A coded pack stays a draft, ignored by the engine, until a second person approves and publishes it.</p>
        </div>
      </div>
      <InlineError message={error || catalogueError || list.error} />
      <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>Registry versions</h3>
      {tools.toolbar}
      <TaxTable caption="Rule-pack registry versions" sortName="rule-packs" columns={COLUMNS} rows={tools.rows} onOpen={setOpen} cards
                empty={list.loading ? "Loading…" : tools.active ? "No pack matches these filters." : "No pack is registered yet."} />
      <LoadMore list={list} noun="versions" />
      <h3 className={`mb-2 mt-6 text-sm font-bold ${STRONG}`}>Available in code</h3>
      <RulePackCatalogue items={catalogue} country={country} canWrite={canWrite} busy={busy} onRegister={register} />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} size="drawer" title={open && <PackTitle pack={open} />}
                   label={open ? packLabel(open) : ""}>
        {open && <PackDetail key={open.id} pack={open} user={user} startAt={String(open.id) === link.id ? link.section : null} onChanged={(updated) => { setOpen(updated); list.reload(); }} />}
        {toast.element}
      </DetailModal>
    </section>
  );
}
