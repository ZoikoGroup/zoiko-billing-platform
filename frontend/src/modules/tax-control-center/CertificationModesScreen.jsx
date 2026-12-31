import { reasonReady } from "../../utils/reasonRules";
import FullLabelSelect from "../../components/FullLabelSelect";
import { useCallback, useEffect, useId, useState } from "react";
import { Navigate } from "react-router-dom";

import { getStoredUser } from "../../api/client";
import { Field, FORM_CONTROL_CLASS, PageHeader } from "../../components/billing-ui";
import { InlineError, MUTED, PANEL, STRONG, humanize, useStepUp } from "./shared";
import RoleAccessNotice from "../../components/RoleAccessNotice";
import { CERTIFICATION_MODE_CHANGERS, canChangeCertificationModes } from "./access";
import { UnmatchedScopesPanel } from "./UnmatchedScopesPanel";
import { getEnforcementModes, setEnforcementMode } from "./taxComplianceService";

import { platformRolesOf } from "../../config/roles";
import SmartReason from "../../components/SmartReason";
/* Certification modes (R2-14, D-R2-c): the platform administrator's panel for the six capability flags. Each flag is off,
 * audit (records what would have been blocked, never blocks) or enforce (blocks). A change needs a reason and an MFA code
 * and is audited. Moving to enforce is refused (409 CERT_SCOPES_UNMATCHED) while any certification scope has no seller
 * legal entity; the message is shown as the backend words it. Modes and one platform count only: no tenant data. */

const MODE_LABEL = { off: "Off", audit: "Audit only (logs, never blocks)", enforce: "Enforced (blocks)" };

function FlagRow({ item, modes, onChanged }) {
  const id = useId();
  const [mode, setMode] = useState(item.mode);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const stepUp = useStepUp();

  useEffect(() => { setMode(item.mode); }, [item.mode]);

  const submit = async (event) => {
    event.preventDefault();
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      const result = await stepUp.run((body) => setEnforcementMode(item.flag, { mode, reason: reason.trim(), ...body }));
      if (result) {
        setNotice(`${humanize(item.flag)} is now ${MODE_LABEL[result.mode] || result.mode}.`);
        setReason("");
        onChanged();
      }
    } catch (err) {
      setError(err?.message || "The mode could not be changed.");
    } finally {
      setBusy(false);
    }
  };

  const unchanged = mode === item.mode;
  return (
    <li className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
      <form onSubmit={submit} aria-labelledby={`${id}-name`}>
        <p id={`${id}-name`} className={`text-sm font-semibold ${STRONG}`}>
          {humanize(item.flag)}: {MODE_LABEL[item.mode] || item.mode}
          {item.source === "env" && <span className="ml-2 text-amber-700 dark:text-amber-300">(emergency override in the environment)</span>}
        </p>
        <InlineError message={error} />
        {notice && <p role="status" className="mb-2 text-sm font-medium text-emerald-800 dark:text-emerald-200">{notice}</p>}
        <div className="grid gap-3 sm:grid-cols-[12rem_1fr_auto] sm:items-end">
          <Field label="New mode" htmlFor={`${id}-mode`}>
            <FullLabelSelect id={`${id}-mode`} className={FORM_CONTROL_CLASS} value={mode} onChange={(e) => setMode(e.target.value)}>
              {modes.map((m) => <option key={m} value={m}>{MODE_LABEL[m] || m}</option>)}
            </FullLabelSelect>
          </Field>
          <Field label="Reason (recorded in the audit log)" htmlFor={`${id}-reason`}>
            <input autoComplete="off" id={`${id}-reason`} className={FORM_CONTROL_CLASS} value={reason} maxLength={2000}
                   onChange={(e) => setReason(e.target.value)} />
            <SmartReason ask={unchanged ? null : { staff: true, action: "request", type: "certification_mode", flag: item.flag, mode }} value={reason} onPick={setReason} />
          </Field>
          <button type="submit" disabled={busy || unchanged || !reasonReady(reason)}
                  className="rounded-lg bg-slate-900 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50 dark:bg-slate-100 dark:text-slate-900">
            Change mode
          </button>
        </div>
      </form>
      {stepUp.modal}
    </li>
  );
}

export function CertificationModesScreen() {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setData(await getEnforcementModes());
      setError(null);
    } catch (err) {
      setError(err?.message || "Could not load the modes.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);

  const modes = data?.modes || ["off", "audit", "enforce"];
  return (
    <section className={PANEL} aria-labelledby="cert-modes-screen-title">
      <h2 id="cert-modes-screen-title" className={`text-lg font-bold ${STRONG}`}>Certification modes</h2>
      <p className={`mb-4 text-sm ${MUTED}`}>
        How strictly each capability flag is checked against the certification register. Audit only records what would have been
        blocked. Changing a mode needs a reason and an MFA code and is written to the audit log.
      </p>
      {data && data.scopes_without_seller > 0 && (
        <p className="mb-3 rounded-lg border border-amber-300 p-2 text-sm text-amber-800 dark:border-amber-700 dark:text-amber-200" role="note">
          {data.scopes_without_seller} certification scope(s) have no seller legal entity set. A flag cannot move to enforce until you set
          them in the panel below.
        </p>
      )}
      <InlineError message={error} />
      <ul className="space-y-3">
        {(data?.items || []).map((item) => <FlagRow key={item.flag} item={item} modes={modes} onChanged={load} />)}
      </ul>
    </section>
  );
}

export function CertificationModesPage() {
  const user = getStoredUser();
  if (!user) return <Navigate to="/login" replace />;
  if (!canChangeCertificationModes(platformRolesOf(user))) {
    return <RoleAccessNotice title="Certification modes" roles={CERTIFICATION_MODE_CHANGERS} />;
  }
  return (
    <div className="space-y-5">
      <PageHeader title="Certification modes" description="Set each capability flag to off, audit or enforce."
                  crumbs={[{ label: "Super Admin", href: "/super-admin/dashboard" }, { label: "Platform" }, { label: "Certification modes" }]} />
      <CertificationModesScreen />
      <UnmatchedScopesPanel />
    </div>
  );
}

export default CertificationModesPage;
