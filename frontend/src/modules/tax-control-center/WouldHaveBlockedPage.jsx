import FullLabelSelect from "../../components/FullLabelSelect";
import DateInput from "../../components/DateInput";
import { useEffect, useState } from "react";
import { Navigate } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { PageHeader } from "../../components/billing-ui";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { CERTIFICATION_READERS, canReadCertification } from "./access";
import { getWouldHaveBlocked } from "./wouldHaveBlockedService";
import { InlineError, MUTED, PANEL, STRONG } from "./shared";

import { platformRolesOf } from "../../config/roles";
/* Would-have-blocked report (Task 3). Read-only. Shows, per flag per day, how many requests an enforce mode
 * would have refused, grouped by reason, with tenant names and counts only. It changes nothing and cannot move a
 * flag; changing a mode stays a platform administrator action on the Certification screen. */

const FLAGS = ["", "PAYMENTS", "TAX_NATIVE", "TAX_PROVIDER", "TENANT_MANAGED", "E_INVOICE", "REPORTING"];
const iso = (d) => d.toISOString().slice(0, 10);

export default function WouldHaveBlockedPage() {
  const user = getStoredUser();
  const today = new Date();
  const [from, setFrom] = useState(iso(new Date(today.getTime() - 6 * 86400000)));
  const [to, setTo] = useState(iso(today));
  const [flag, setFlag] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const allowed = canReadCertification(platformRolesOf(user));
  useEffect(() => {
    if (!allowed) return undefined;
    let alive = true;
    setError(null);
    getWouldHaveBlocked(from, to, flag).then((d) => alive && setData(d)).catch((e) => alive && setError(e?.message || "Couldn't load the report."));
    return () => { alive = false; };
  }, [allowed, from, to, flag]);
  if (!user) return <Navigate to="/login" replace />;
  if (!allowed) {
    return <RoleAccessNotice title="Would have blocked" roles={CERTIFICATION_READERS} />;
  }
  const items = data?.items || [];
  return (
    <div className="space-y-5">
      <PageHeader title="Would have blocked" subtitle="Requests an enforce mode would have refused, taken from audit mode. Read-only: counts and tenant names only." />
      <InlineError message={error} />
      <div className="flex flex-wrap items-end gap-4">
        <label className={`text-sm ${STRONG}`}><span className="block">From</span>
          <DateInput compact className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={from} onChange={(e) => setFrom(e.target.value)} /></label>
        <label className={`text-sm ${STRONG}`}><span className="block">To</span>
          <DateInput compact className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <label className={`text-sm ${STRONG}`}><span className="block">Flag</span>
          <FullLabelSelect className="rounded-md border border-slate-300 px-2 py-1 text-sm" value={flag} onChange={(e) => setFlag(e.target.value)}>
            {FLAGS.map((f) => <option key={f} value={f}>{f || "All flags"}</option>)}
          </FullLabelSelect></label>
        {data && <span className={`text-xs ${MUTED}`}>{data.total} in range{data.truncated ? " (list truncated)" : ""}</span>}
      </div>
      <div className={`${PANEL} overflow-x-auto`}>
        <table className="w-full text-left text-sm">
          <caption className="sr-only">Would-have-blocked counts per flag per day</caption>
          <thead><tr>
            <th scope="col" className={`py-1 pr-3 ${STRONG}`}>Flag</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>Day</th>
            <th scope="col" className={`px-2 py-1 ${STRONG}`}>Count</th><th scope="col" className={`px-2 py-1 ${STRONG}`}>By reason</th>
            <th scope="col" className={`px-2 py-1 ${STRONG}`}>Tenants</th></tr></thead>
          <tbody>
            {items.map((i) => (
              <tr key={`${i.flag}-${i.day}`} className="border-t border-slate-200 dark:border-slate-700">
                <th scope="row" className={`py-1 pr-3 font-semibold ${STRONG}`}>{i.flag}</th>
                <td className="px-2 py-1">{i.day}</td>
                <td className="px-2 py-1">{i.would_have_blocked}</td>
                <td className="px-2 py-1">{i.by_reason.map((r) => `${r.reason_code} (${r.count})`).join(", ")}</td>
                <td className="px-2 py-1">{i.tenants.map((t) => `${t.tenant} (${t.count})`).join(", ")}</td>
              </tr>
            ))}
            {data && items.length === 0 && <tr><td colSpan={5} className={`py-3 ${MUTED}`}>Nothing would have been blocked in this range.</td></tr>}
          </tbody>
        </table>
      </div>
    </div>
  );
}
