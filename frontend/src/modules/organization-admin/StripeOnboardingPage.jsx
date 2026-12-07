import React, { useCallback, useEffect, useState } from "react";
import { Link2 } from "lucide-react";
import { completeAccountLinkReturn, getOnboardingStatus, startAccountLink } from "../../service/stripeReconciliationService";
import { stripeConnectApi } from "../../service/billingService";
import { useLegalEntities } from "../tax-governance/common";
import { PageHeader, Button } from "../../components/billing-ui";
import { ErrorState, Spinner } from "../../components/billing-shared";

const STATE_TEXT = {
  NOT_CONNECTED: { title: "Not connected", tone: "text-slate-800", help: "Connect a Stripe account to collect card payments. Stripe hosts the onboarding form." },
  ONBOARDING_INCOMPLETE: { title: "Onboarding incomplete", tone: "text-amber-800", help: "Stripe still needs details from you. Continue onboarding to finish." },
  ACTION_REQUIRED: { title: "Action required", tone: "text-amber-800", help: "Stripe needs the items below before the account works fully." },
  RESTRICTED: { title: "Restricted", tone: "text-red-800", help: "Stripe has restricted this account. Resolve the items below in Stripe." },
  COMPLETE: { title: "Complete", tone: "text-emerald-800", help: "Charges and payouts are enabled." },
  DISCONNECTED: { title: "Disconnected", tone: "text-slate-800", help: "This Stripe account was disconnected. Start onboarding again to reconnect." },
};

function Items({ title, items }) {
  if (!items || items.length === 0) return null;
  return (
    <div>
      <h3 className="text-sm font-semibold">{title}</h3>
      <ul className="list-disc pl-5 text-sm">{items.map((i) => <li key={i}>{i}</li>)}</ul>
    </div>
  );
}

/**
 * The one Stripe screen (R3-7): onboarding through Account Links with the requirements status, the seller entity
 * picker, a refresh from Stripe and disconnect. The old Billing "Payments > Stripe Connect" screen redirects here.
 * The status shown is always a fresh Stripe fetch, never the return URL.
 */
export default function StripeOnboardingPage() {
  const { entities } = useLegalEntities();
  const [status, setStatus] = useState(null);
  const [seller, setSeller] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [disconnecting, setDisconnecting] = useState(false);

  const load = useCallback(async () => {
    try {
      const params = new URLSearchParams(window.location.search);
      const linkState = params.get("link_state");
      if (linkState) {
        // the return page only hands the one-time state back; the server refetches the account
        await completeAccountLinkReturn(linkState);
        window.history.replaceState({}, "", window.location.pathname);
      }
      setStatus(await getOnboardingStatus());
      setError("");
    } catch (e) {
      setError(e?.message || "Could not load the Stripe status.");
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (!seller && entities.length) setSeller(String(entities[0].id)); }, [entities, seller]);

  const start = async () => {
    setBusy(true);
    try {
      const here = `${window.location.origin}${window.location.pathname}`;
      const res = await startAccountLink({ seller_entity_id: Number(seller), return_url: here, refresh_url: here });
      window.location.assign(res.url);
    } catch (e) {
      setError(e?.message || "Could not start onboarding.");
      setBusy(false);
    }
  };

  const disconnect = async () => {
    const confirmed = window.confirm(
      "Disconnect this Stripe account? Zoiko will stop routing payments through it immediately. You can reconnect (the same or a different account) at any time."
    );
    if (!confirmed) return;
    setDisconnecting(true);
    try {
      await stripeConnectApi.disconnect();
      await load();
    } catch (e) {
      setError(e?.detail || e?.message || "Could not disconnect the Stripe account.");
    } finally {
      setDisconnecting(false);
    }
  };

  if (error && status === null) return <ErrorState message={error} onRetry={load} />;
  if (status === null) return <Spinner />;
  const meta = STATE_TEXT[status.state] || STATE_TEXT.NOT_CONNECTED;
  const canStart = status.state !== "COMPLETE";
  const isConnected = status.state !== "NOT_CONNECTED" && status.state !== "DISCONNECTED";
  return (
    <div className="space-y-6">
      <PageHeader title="Stripe" description="Connect your own Stripe account so customers pay you directly. Zoiko never holds your money." icon={Link2} />
      {error ? <p role="alert" className="text-sm text-red-700">{error}</p> : null}
      <section aria-labelledby="stripe-state" aria-live="polite" className="space-y-3 rounded border p-4">
        <h2 id="stripe-state" className={`text-lg font-semibold ${meta.tone}`}>{meta.title}</h2>
        <p className="text-sm">{meta.help}</p>
        {status.state !== "NOT_CONNECTED" && status.state !== "DISCONNECTED" ? (
          <p className="text-sm">Charges: {status.charges_enabled ? "enabled" : "not enabled"}. Payouts: {status.payouts_enabled ? "enabled" : "not enabled"}.</p>
        ) : null}
        {status.disabled_reason ? <p className="text-sm">Reason given by Stripe: {status.disabled_reason}</p> : null}
        <Items title="Missing items" items={status.missing} />
        <Items title="Overdue items" items={status.past_due} />
        <Items title="Needed later" items={status.eventually_due} />
        <Items title="Being verified by Stripe" items={status.pending_verification} />
      </section>
      {canStart ? (
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-sm">Seller legal entity
            <select aria-label="Seller legal entity" className="block rounded border px-2 py-1" value={seller} onChange={(e) => setSeller(e.target.value)}>
              {entities.map((en) => <option key={en.id} value={en.id}>{en.legal_name || en.entity_code}</option>)}
            </select>
          </label>
          <Button onClick={start} disabled={busy || !seller}>{status.state === "NOT_CONNECTED" || status.state === "DISCONNECTED" ? "Start onboarding" : "Continue onboarding"}</Button>
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={load} variant="secondary">Refresh status from Stripe</Button>
        {isConnected ? (
          <Button onClick={disconnect} variant="secondary" disabled={disconnecting}>Disconnect Stripe account</Button>
        ) : null}
      </div>
      {isConnected ? (
        <p className="text-xs text-slate-500">
          Disconnecting stops Zoiko from routing new payments through this Stripe account. It does not remove
          Zoiko's access from your Stripe Dashboard; do that separately in Stripe if needed.
        </p>
      ) : null}
    </div>
  );
}
