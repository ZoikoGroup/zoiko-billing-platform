import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, AlertTriangle, ArrowRight, CheckCircle2, CreditCard, Link2, RefreshCw, Unlink } from "lucide-react";
import { completeAccountLinkReturn, getOnboardingStatus, startAccountLink } from "../../service/stripeReconciliationService";
import { stripeConnectApi } from "../../service/billingService";
import { useLegalEntities } from "../tax-governance/common";
import { PageHeader, Button, Field, Select } from "../../components/billing-ui";
import { ErrorState, Spinner, useConfirmationDialog } from "../../components/billing-shared";
import PanelSection from "./PanelSection";

const STATE_TEXT = {
  NOT_CONNECTED: { title: "Not connected", tone: "text-slate-800", help: "Connect a Stripe account to collect card payments. Stripe hosts the onboarding form." },
  ONBOARDING_INCOMPLETE: { title: "Onboarding incomplete", tone: "text-amber-800", help: "Stripe still needs details from you. Continue onboarding to finish." },
  ACTION_REQUIRED: { title: "Action required", tone: "text-amber-800", help: "Stripe needs the items below before the account works fully." },
  RESTRICTED: { title: "Restricted", tone: "text-red-800", help: "Stripe has restricted this account. Resolve the items below in Stripe." },
  COMPLETE: { title: "Complete", tone: "text-emerald-800", help: "Charges and payouts are enabled." },
  DISCONNECTED: { title: "Disconnected", tone: "text-slate-800", help: "This Stripe account was disconnected. Start onboarding again to reconnect." },
};

const STATE_ICON = { COMPLETE: CheckCircle2, ONBOARDING_INCOMPLETE: AlertTriangle, ACTION_REQUIRED: AlertTriangle, RESTRICTED: AlertCircle };

function Items({ title, items }) {
  if (!items || items.length === 0) return null;
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-600">{title}</h3>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700 wrap-anywhere">{items.map((i) => <li key={i}>{i}</li>)}</ul>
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
  const { confirm, ConfirmationDialog } = useConfirmationDialog();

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
    const confirmed = await confirm({
      title: "Disconnect this Stripe account?",
      message: "Zoiko will stop routing payments through it immediately. You can reconnect (the same or a different account) at any time.",
      confirmLabel: "Disconnect",
    });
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
  const StateIcon = STATE_ICON[status.state] || CreditCard;
  const canStart = status.state !== "COMPLETE";
  const isConnected = status.state !== "NOT_CONNECTED" && status.state !== "DISCONNECTED";
  return (
    <div className="space-y-6">
      <PageHeader title="Stripe" description="Connect your own Stripe account so customers pay you directly. Zoiko never holds your money." icon={Link2} />
      {error ? (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" /><span>{error}</span>
        </div>
      ) : null}
      <PanelSection title={meta.title} titleId="stripe-state" titleClassName={meta.tone} icon={StateIcon} description={meta.help}
        aria-labelledby="stripe-state" aria-live="polite"
        action={<Button onClick={load} icon={RefreshCw}>Refresh status from Stripe</Button>}>
        {isConnected || status.disabled_reason ? (
          <div className="mt-4 space-y-1 border-t border-slate-100 pt-4 text-sm text-slate-700">
            {isConnected ? (
              <p>Charges: {status.charges_enabled ? "enabled" : "not enabled"}. Payouts: {status.payouts_enabled ? "enabled" : "not enabled"}.</p>
            ) : null}
            {status.disabled_reason ? <p>Reason given by Stripe: {status.disabled_reason}</p> : null}
          </div>
        ) : null}
        <div className="mt-4 grid gap-3 empty:hidden md:grid-cols-2">
          <Items title="Missing items" items={status.missing} />
          <Items title="Overdue items" items={status.past_due} />
          <Items title="Needed later" items={status.eventually_due} />
          <Items title="Being verified by Stripe" items={status.pending_verification} />
        </div>
      </PanelSection>
      {canStart ? (
        <PanelSection title={isConnected ? "Finish connecting" : "Connect your account"} icon={Link2} aria-label="Connect a Stripe account"
          description="Choose the legal entity that sells to your customers, then continue on Stripe's secure form.">
          <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-end">
            <Field label="Seller legal entity" htmlFor="stripe-seller" className="w-full sm:max-w-sm">
              <Select id="stripe-seller" value={seller} onChange={setSeller} placeholder={entities.length ? "" : "No legal entity found"}
                options={entities.map((en) => ({ value: String(en.id), label: en.legal_name || en.entity_code }))} />
            </Field>
            <Button variant="primary" icon={ArrowRight} onClick={start} loading={busy} disabled={!seller}>{isConnected ? "Continue onboarding" : "Start onboarding"}</Button>
          </div>
        </PanelSection>
      ) : null}
      {isConnected ? (
        <PanelSection title="Disconnect" icon={Unlink} aria-label="Disconnect Stripe"
          description="Disconnecting stops Zoiko from routing new payments through this Stripe account. It does not remove Zoiko's access from your Stripe Dashboard; do that separately in Stripe if needed."
          action={<Button onClick={disconnect} variant="danger" loading={disconnecting}>Disconnect Stripe account</Button>} />
      ) : null}
      {ConfirmationDialog}
    </div>
  );
}
