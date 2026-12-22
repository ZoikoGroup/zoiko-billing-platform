import React, { useState } from "react";
import { Navigate, useNavigate } from "react-router-dom";

import { getStoredUser, setStoredUser, clearSession } from "../api/client";
import { Button } from "../components/billing-ui";
import { ROLE_DEFAULT_REDIRECT } from "../config/roles";
import { startMfa, verifyMfa } from "../modules/tax-governance/governanceService";

/* First sign-in of invited Zoiko staff (22 Dec 2026): set up an authenticator before any Super Admin page works.
 * Finishing this is what verifies the account on the server. */
export default function MfaRequiredPage() {
  const navigate = useNavigate();
  const user = getStoredUser();
  const [setup, setSetup] = useState(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  if (!user) return <Navigate to="/login" replace />;
  if (user.is_verified !== false && !codes) return <Navigate to={ROLE_DEFAULT_REDIRECT[user.role] || "/login"} replace />;

  const run = async (fn) => {
    setBusy(true); setError(null);
    try { await fn(); } catch (err) { setError(err?.detail || err?.message || "That did not work."); } finally { setBusy(false); }
  };
  const finish = () => { setStoredUser({ ...user, is_verified: true, mfa_enrolment_required: false }); navigate(ROLE_DEFAULT_REDIRECT[user.role] || "/dashboard", { replace: true }); };

  return (
    <main className="mx-auto mt-16 max-w-lg space-y-4 rounded-xl border border-slate-200 bg-white p-6">
      <h1 className="text-lg font-bold text-slate-900">Set up your authenticator</h1>
      <p className="text-sm text-slate-600">Zoiko staff must set up multi-factor authentication before using any page. This takes a minute.</p>
      {error ? <p role="alert" className="text-sm text-red-700">{String(error)}</p> : null}
      {codes ? (
        <div role="status" className="space-y-2">
          <p className="text-sm font-semibold">MFA is on. Save these recovery codes now; they are shown only once.</p>
          <ul aria-label="Recovery codes" className="grid grid-cols-2 gap-1 font-mono text-sm">{codes.map((c) => <li key={c}>{c}</li>)}</ul>
          <Button onClick={finish}>I've saved them, continue</Button>
        </div>
      ) : !setup ? (
        <Button disabled={busy} onClick={() => run(async () => setSetup(await startMfa()))}>Start setup</Button>
      ) : (
        <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); run(async () => setCodes((await verifyMfa(code.trim())).recovery_codes || [])); }}>
          <p className="text-sm">Add an account in your authenticator app with this key: <code className="break-all font-mono">{setup.secret}</code></p>
          <label className="block text-xs text-slate-700">Code from the app
            <input aria-label="Code from the app" inputMode="numeric" autoComplete="one-time-code" className="mt-1 w-40 rounded border border-slate-300 px-2 py-1 text-sm" value={code} onChange={(e) => setCode(e.target.value)} />
          </label>
          <Button type="submit" disabled={busy || code.trim().length < 6}>Confirm</Button>
        </form>
      )}
      <button type="button" className="text-xs text-slate-500 underline" onClick={() => { clearSession(); navigate("/login", { replace: true }); }}>Sign out</button>
    </main>
  );
}
