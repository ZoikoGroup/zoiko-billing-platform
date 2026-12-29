import { useEffect, useMemo, useState } from "react";
import { Navigate } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { PageHeader } from "../../components/billing-ui";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { CERTIFICATION_READERS, canReadCertification } from "./access";
import { getMarketCapabilities } from "./marketCapabilitiesService";
import { InlineError, MUTED, PANEL, STRONG } from "./shared";

import { platformRolesOf } from "../../config/roles";
/* Market capability registry (spec 04 s7.1). Every country starts as "catalogued": known, nothing approved. A state
 * above that comes only from the certification register (signed gates); this screen cannot change anything. */

const LABELS = {
  signup: "Sign-up", own_fee_billing: "Zoiko own-fee billing", tenant_manual_invoicing: "Tenant manual invoicing",
  automated_tax: "Automated tax", e_invoicing: "E-invoicing", return_export: "Return / export", payments: "Payments",
};
const STATE_LABEL = {
  catalogued: "Catalogued", sandbox: "Sandbox", pilot_approved: "Pilot approved", live_approved: "Live approved",
  suspended: "Suspended",
};

export default function MarketCapabilitiesPage() {
  const user = getStoredUser();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState("");
  const [onlyAbove, setOnlyAbove] = useState(false);
  const allowed = canReadCertification(platformRolesOf(user));
  useEffect(() => {
    if (!allowed) return undefined;
    let alive = true;
    getMarketCapabilities().then((d) => alive && setData(d)).catch((e) => alive && setError(e?.message || "Couldn't load the registry."));
    return () => { alive = false; };
  }, [allowed]);
  const rows = useMemo(() => {
    const items = data?.items || [];
    return items.filter((r) => (!filter || r.country.includes(filter.trim().toUpperCase()))
      && (!onlyAbove || Object.values(r.capabilities).some((c) => c.state !== "catalogued" || c.suspended)));
  }, [data, filter, onlyAbove]);
  if (!user) return <Navigate to="/login" replace />;
  if (!allowed) {
    return <RoleAccessNotice title="Market capabilities" roles={CERTIFICATION_READERS} />;
  }
  const caps = data?.capabilities || Object.keys(LABELS);
  return (
    <div className="space-y-5">
      <PageHeader title="Market capabilities" subtitle="What the platform supports in each country, per capability. Every country is catalogued until the certification register says otherwise." />
      <InlineError message={error} />
      <div className="flex flex-wrap items-end gap-4">
        <label className={`text-sm ${STRONG}`}>
          <span className="block">Country code</span>
          <input autoComplete="off" className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={filter} maxLength={2}
                 onChange={(e) => setFilter(e.target.value)} placeholder="GB" />
        </label>
        <label className={`flex items-center gap-2 text-sm ${STRONG}`}>
          <input type="checkbox" checked={onlyAbove} onChange={(e) => setOnlyAbove(e.target.checked)} />
          Only countries with a state above catalogued
        </label>
        {data && <span className={`text-xs ${MUTED}`}>{rows.length} of {data.items.length} countries</span>}
      </div>
      <div className={`${PANEL} overflow-x-auto`}>
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Capability state per country</caption>
          <thead>
            <tr>
              <th scope="col" className={`py-1 pr-3 ${STRONG}`}>Country</th>
              {caps.map((c) => <th key={c} scope="col" className={`px-2 py-1 ${STRONG}`}>{LABELS[c] || c}</th>)}
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.country} className="border-t border-slate-200 dark:border-slate-700">
                <th scope="row" className={`py-1 pr-3 font-semibold ${STRONG}`}>{r.country}</th>
                {caps.map((c) => {
                  const v = r.capabilities[c];
                  return (
                    <td key={c} className="px-2 py-1">
                      <span className={v.state === "catalogued" ? MUTED : STRONG}>{STATE_LABEL[v.state] || v.state}</span>
                      {v.suspended && <span className="ml-1 font-semibold text-red-700 dark:text-red-300"> (suspension in force)</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {data && rows.length === 0 && <p className={`py-4 text-center text-sm ${MUTED}`}>No country matches.</p>}
      </div>
    </div>
  );
}
