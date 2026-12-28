import { useEffect, useId, useMemo, useState } from "react";
import { Plus } from "lucide-react";

import { Button } from "../../components/billing-ui";
import { canWriteTaxRegistry } from "./access";
import { getRulePackCatalogue, listRulePacks, registerRulePack } from "./taxRegistryService";
import {
  CountryCell, CountryFilter, DetailModal, InlineError, LoadMore, MUTED, PANEL, STRONG, TaxStatusBadge, TaxTable,
  countryOfJurisdiction, humanize, useCursorList,
} from "./shared";
import { PackDetail, RunsCode, SourceDependencies, shortHash } from "./RulePackDetail";
import { inForceText, marketsSummary } from "./rulePackLabels";

import { platformRolesOf } from "../../config/roles";
/* P7 Rule packs: the native packs available in code (their declarations, live source status) and their registry versions.
 * One version's panel is in RulePackDetail.jsx. */

export default function RulePacksScreen({ user }) {
  const canWrite = canWriteTaxRegistry(platformRolesOf(user));
  const list = useCursorList(({ cursor }) => listRulePacks({ cursor }), []);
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
  const countriesOf = (r) => [...new Set((r.markets || []).map((m) => countryOfJurisdiction(m.jurisdiction_code)).filter(Boolean))];
  const rows = useMemo(() => list.items.filter((r) => !country || countriesOf(r).includes(country)), [list.items, country]);

  const columns = [
    { key: "id", label: "#" },
    { key: "country", label: "Country", render: (r) => {
      const cs = countriesOf(r);
      return cs.length ? <span className="space-y-0.5">{cs.map((c) => <span key={c} className="block"><CountryCell code={c} /></span>)}</span> : "—";
    } },
    { key: "code", label: "Pack", render: (r) => `${r.code} v${r.version}` },
    { key: "markets", label: "Markets", render: (r) => marketsSummary(r.markets) },
    { key: "in_force", label: "In force", render: inForceText },
    { key: "report", label: "Golden tests", render: (r) => (r.golden_test_report ? `${r.golden_test_report.passed} passed / ${r.golden_test_report.failed} failed` : "Not attached") },
    { key: "status", label: "Status", render: (r) => <TaxStatusBadge status={r.status} /> },
    { key: "integrity", label: "Code hash", render: (r) => (r.integrity
      ? <span className="flex flex-wrap items-center gap-1"><TaxStatusBadge status={`INTEGRITY_${r.integrity}`} /><code className={`text-xs ${MUTED}`}>{shortHash(r.code_hash)}</code></span>
      : "—") },
    { key: "runs", label: "Runs code", render: (r) => (r.runs
      ? <span className="block"><RunsCode pack={r} compact />{r.newer_code_versions?.length
          ? <span className="block text-xs font-semibold text-amber-800 dark:text-amber-200">Newer code: v{r.newer_code_versions[r.newer_code_versions.length - 1]}</span> : null}</span>
      : "—") },
  ];

  return (
    <section className={PANEL} aria-labelledby="packs-title">
      <div className="mb-4">
        <h2 id="packs-title" className={`text-lg font-bold ${STRONG}`}>Rule packs</h2>
        <p className={`text-sm ${MUTED}`}>A coded pack stays a draft, ignored by the engine, until a second person approves and publishes it.</p>
      </div>
      <InlineError message={error || catalogueError || list.error} />
      <h3 className={`mb-2 text-sm font-bold ${STRONG}`}>Available in code</h3>
      <ul className="mb-5 space-y-3">
        {catalogue.map((p) => (
          <li key={p.code} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className={`font-semibold ${STRONG}`}>{p.code} v{p.version}</span>
              {canWrite && (
                <Button size="sm" icon={Plus} loading={busy === p.code} onClick={() => register(p.code)}>Register draft</Button>
              )}
            </div>
            <p className={`mt-1 text-xs ${MUTED}`}>
              {marketsSummary(p.markets)} · rounding {humanize(p.rounding_rule)} / {humanize(p.rounding_mode)}
            </p>
            {p.versions?.length > 0 && (
              <ul className="mt-2 space-y-1 text-xs" aria-label={`Coded versions of ${p.code}`}>
                {p.versions.map((v) => (
                  <li key={v.version} className="flex flex-wrap items-center gap-2">
                    <span className={`font-medium ${STRONG}`}>v{v.version}</span>
                    <span className={MUTED}>{v.class_name}</span>
                    <code className={MUTED} title={v.code_hash || ""}>{shortHash(v.code_hash)}</code>
                    {v.catalogue_default && <span className="rounded bg-slate-100 px-1.5 text-[11px] dark:bg-white/10">catalogue default</span>}
                    <span className={v.registered ? "text-green-700 dark:text-green-300" : "text-amber-800 dark:text-amber-200"}>
                      {v.registered ? "registered" : "not registered"}
                    </span>
                    {canWrite && !v.registered && !v.catalogue_default && (
                      <Button size="sm" loading={busy === `${p.code}@${v.version}`} onClick={() => register(p.code, v.version)}>
                        Register v{v.version} as a draft
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <div className="mt-2"><SourceDependencies deps={p.source_dependencies} /></div>
          </li>
        ))}
      </ul>
      <div className="mb-2 flex flex-wrap items-end justify-between gap-2">
        <h3 className={`text-sm font-bold ${STRONG}`}>Registry versions</h3>
        <CountryFilter id={countryId} value={country} onChange={setCountry} codes={list.items.flatMap(countriesOf)} />
      </div>
      <TaxTable caption="Rule-pack registry versions" columns={columns} rows={rows} onOpen={setOpen}
                empty={country ? "No pack for this country (in the rows loaded)." : "No pack is registered yet."} />
      <LoadMore list={list} noun="versions" />
      <DetailModal open={Boolean(open)} onClose={() => setOpen(null)} title={open ? `Rule pack #${open.id}` : ""}>
        {open && <PackDetail key={open.id} pack={open} user={user} onChanged={(updated) => { setOpen(updated); list.reload(); }} />}
      </DetailModal>
    </section>
  );
}
