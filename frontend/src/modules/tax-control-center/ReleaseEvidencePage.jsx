import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { PageHeader } from "../../components/billing-ui";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { getGateEvidence, getReleaseEvidence } from "./releaseEvidenceService";
import { InlineError, MUTED, PANEL, STRONG } from "./shared";

import { platformRolesOf, hasAnyPlatformRole } from "../../config/roles";
/* Release evidence (spec 04 §9.2). Read-only. Per scope: which of G1-G8 have evidence attached, who owns the
 * missing ones, and a download of the sealed evidence bundle. People-only fields (tester, independent reviewer,
 * signatures) are never filled by the system; they show as REQUIRED. Every download is audited. */

const ROLES = ["release_signatory", "auditor"];

function download(name, body) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(body, null, 2)], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  URL.revokeObjectURL(url);
}

export default function ReleaseEvidencePage() {
  const user = getStoredUser();
  const allowed = hasAnyPlatformRole(platformRolesOf(user), ROLES);
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(null);
  useEffect(() => {
    if (!allowed) return undefined;
    let alive = true;
    getGateEvidence().then((d) => alive && setItems(d.items)).catch((e) => alive && setError(e?.message || "Couldn't load gate evidence."));
    return () => { alive = false; };
  }, [allowed]);
  if (!user) return <Navigate to="/login" replace />;
  if (!allowed) {
    return <RoleAccessNotice title="Release evidence" roles={ROLES} />;
  }
  const bundle = async (s) => {
    setBusy(s.scope_id); setError(null);
    try { download(`release-evidence-scope-${s.scope_id}.json`, await getReleaseEvidence(s.scope_id)); }
    catch (e) { setError(e?.message || "Couldn't build the bundle."); }
    finally { setBusy(null); }
  };
  return (
    <div className="space-y-5">
      <PageHeader title="Release evidence" subtitle="Per scope: which gates have evidence attached and which are missing. Read-only. Nothing here approves or signs anything." />
      <InlineError message={error} />
      {items && items.length === 0 && <p className={MUTED}>No scopes are registered yet.</p>}
      {(items || []).map((s) => (
        <section key={s.scope_id} className={PANEL} aria-label={`Scope ${s.title}`}>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className={`text-base font-semibold ${STRONG}`}>{s.title} <span className={`text-xs ${MUTED}`}>({s.jurisdiction_code}, {s.state})</span></h2>
            <button type="button" disabled={busy === s.scope_id} onClick={() => bundle(s)}
              className="rounded-md border border-slate-300 px-3 py-1 text-sm font-medium">
              {busy === s.scope_id ? "Building…" : "Download evidence bundle"}
            </button>
          </div>
          <table className="mt-3 w-full text-left text-sm">
            <caption className="sr-only">Gate evidence for {s.title}</caption>
            <thead><tr>
              <th scope="col" className={`py-1 pr-3 ${STRONG}`}>Gate</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>Owner role</th>
              <th scope="col" className={`px-2 py-1 ${STRONG}`}>Evidence</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>Result</th></tr></thead>
            <tbody>
              {s.gates.map((g) => (
                <tr key={g.gate} className="border-t border-slate-200 dark:border-slate-700">
                  <th scope="row" className={`py-1 pr-3 font-semibold ${STRONG}`}>{g.gate} {g.name}</th>
                  <td className="px-2 py-1">{g.owner_role}</td>
                  <td className="px-2 py-1">{g.evidence_status}</td>
                  <td className="px-2 py-1">{g.result}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
    </div>
  );
}
