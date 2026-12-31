import React, { useCallback, useEffect, useState } from "react";
import { AlertCircle, AlertTriangle, ArrowRight, CheckCircle2, CreditCard, Link2, RefreshCw, Unlink } from "lucide-react";
import { completeAccountLinkReturn, getOnboardingStatus, startAccountLink } from "../../service/stripeReconciliationService";
import { stripeConnectApi } from "../../service/billingService";
import { useLegalEntities } from "../tax-governance/common";
import { PageHeader, Button, Field, Select } from "../../components/billing-ui";
import { ErrorState, Spinner, useConfirmationDialog } from "../../components/billing-shared";
import { StatusPill } from "../../components/saas-ui";
import { STRIPE_CONNECT_CALLBACK_PATH, rememberStripeConnectReturnPath } from "../billing/payments/stripeConnectReturn";
import companyLabel from "../../utils/companyLabel";
import PanelSection from "./PanelSection";
import { needsInWords, stateInWords } from "./stripeWords";

const STATE_ICON = { green: CheckCircle2, amber: AlertTriangle, red: AlertCircle };
const yes = (on) => (on ? "on" : "not on yet");

function Items({ title, codes }) {
  const items = needsInWords(codes);
  if (!items.length) return null;
  return (
    <div className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3">
      <h3 className="text-sm font-semibold text-slate-800">{title}</h3>
      <ul className="mt-2 list-disc space-y-1 pl-5 text-sm text-slate-700 wrap-anywhere">{items.map((i) => <li key={i}>{i}</li>)}</ul>
    </div>
  );
}

/** An account the company already has is linked by signing in to Stripe. Stripe only comes back to the one registered callback page,
 *  which finishes the link and returns here. */
function ExistingAccount({ onError }) {
  const [offered, setOffered] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let on = true;
    Promise.resolve().then(() => stripeConnectApi.getStatus()).then((s) => { if (on) setOffered(s?.connect_configured !== false); }).catch(() => { if (on) setOffered(true); });
    return () => { on = false; };
  }, []);
  const connect = async () => {
    setBusy(true);
    try {
      rememberStripeConnectReturnPath(window.location.pathname);
      const res = await stripeConnectApi.getOnboardingUrl(`${window.location.origin}${STRIPE_CONNECT_CALLBACK_PATH}`);
      if (!res?.url) throw new Error("Stripe's sign-in page could not be opened. Try again in a minute.");
      window.location.assign(res.url);
    } catch (e) {
      onError(e?.detail || e?.message || "Could not open Stripe.");
      setBusy(false);
    }
  };
  if (offered === null) return null;
  return (
    <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 pt-4 text-sm text-slate-700">
      <p className="min-w-0">{offered ? "Already have a Stripe account? Sign in to Stripe and link it." : "Linking an account you already have isn't available yet. Contact Zoiko support to turn it on."}</p>
      <Button onClick={connect} icon={Link2} loading={busy} disabled={!offered}>Link an existing account</Button>
    </div>
  );
}

/**
 * The one Stripe screen (R3-7): onboarding through Account Links with the requirements status, the seller entity
 * picker, linking an account the company already has, a refresh from Stripe and disconnect. The old Billing "Payments > Stripe Connect" screen redirects here.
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
      setError(e?.message || "Could not open Stripe's form.");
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
  const meta = stateInWords(status);
  const StateIcon = STATE_ICON[meta.tone] || CreditCard;
  const canStart = status.state !== "COMPLETE";
  const isConnected = status.state !== "NOT_CONNECTED" && status.state !== "DISCONNECTED";
  return (
    <div className="saas-page space-y-6">
      <PageHeader title="Stripe" description="Connect your own Stripe account so customers pay you directly. Zoiko never holds your money." icon={Link2} />
      {error ? (
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <AlertCircle size={16} aria-hidden="true" className="mt-0.5 shrink-0" /><span>{error}</span>
        </div>
      ) : null}
      <PanelSection title={meta.title} titleId="stripe-state" icon={StateIcon} description={meta.help} badge={meta.chip === meta.title ? null : <StatusPill tone={meta.tone}>{meta.chip}</StatusPill>}
        aria-labelledby="stripe-state" aria-live="polite"
        action={<Button onClick={load} icon={RefreshCw}>Refresh status from Stripe</Button>}>
        {isConnected ? (
          <p className="mt-4 border-t border-slate-100 pt-4 text-sm text-slate-700">Card payments: {yes(status.charges_enabled)}. Payouts to your bank: {yes(status.payouts_enabled)}.</p>
        ) : null}
        <div className="mt-4 grid gap-3 empty:hidden md:grid-cols-2">
          <Items title="Late: send these first" codes={status.past_due} />
          <Items title="Stripe needs from you" codes={(status.missing || []).filter((c) => !(status.past_due || []).includes(c))} />
          <Items title="Stripe is checking" codes={status.pending_verification} />
          <Items title="Needed later" codes={(status.eventually_due || []).filter((c) => !(status.missing || []).includes(c))} />
        </div>
      </PanelSection>
      {canStart ? (
        <PanelSection title={isConnected ? "Finish connecting" : "Connect your account"} icon={Link2} aria-label="Connect a Stripe account"
          description="Choose the company that sells to your customers, then continue on Stripe's secure form.">
          <div className="mt-5 flex flex-col gap-3 sm:flex-row sm:items-end">
            <Field label="Company" htmlFor="stripe-seller" className="w-full sm:max-w-sm">
              <Select id="stripe-seller" value={seller} onChange={setSeller} placeholder={entities.length ? "" : "No company found"}
                options={entities.map((en) => ({ value: String(en.id), label: companyLabel(en) }))} />
            </Field>
            <Button variant="primary" icon={ArrowRight} onClick={start} loading={busy} disabled={!seller}>{isConnected ? "Continue on Stripe" : "Connect Stripe"}</Button>
          </div>
          {isConnected ? null : <ExistingAccount onError={setError} />}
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
