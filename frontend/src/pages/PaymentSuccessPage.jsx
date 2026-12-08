import React, { useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { publicPlatformInvoiceApi } from "../service/platformPublicService";
import { invalidateZoikoSubscriptionCache } from "../service/platformSelfServiceApi";

function fmtCcy(v, currency) {
  const num = Number(v ?? 0);
  if (Number.isNaN(num)) return `${currency || ""} ${v}`.trim();
  return num.toLocaleString("en-US", { style: "currency", currency: currency || "USD" });
}

// Reached via Stripe Checkout's success_url after a completed payment. Stripe
// appends ?session_id=cs_...; the page first asks the backend to verify that
// session with Stripe (server-side, nothing from the URL is trusted) and apply
// it if the webhook has not yet, then polls the invoice until it reads paid.
// Activation therefore no longer depends on webhook delivery alone.
const POLL_INTERVAL_MS = 2000;
const MAX_POLLS = 10;

export default function PaymentSuccessPage() {
  const { token } = useParams();
  const [searchParams] = useSearchParams();
  const sessionId = searchParams.get("session_id");
  const [invoice, setInvoice] = useState(null);
  const [error, setError] = useState(null);
  const [confirmed, setConfirmed] = useState(false);
  // Paid, but the backend could not switch the plan on automatically.
  const [activationPending, setActivationPending] = useState(false);
  const pollCount = useRef(0);

  const load = useCallback(async () => {
    if (!token) {
      setError("Invalid invoice link.");
      return;
    }
    try {
      const data = await publicPlatformInvoiceApi.getView(token);
      setInvoice(data);
      const isPaid = (data.status || "").toLowerCase() === "paid" || Number(data.balance_due) <= 0.005;
      if (isPaid) {
        // The webhook has activated the plan; drop any cached trial/suspended
        // state so the workspace shows the paid plan on the next screen.
        invalidateZoikoSubscriptionCache();
        setConfirmed(true);
        return;
      }
      pollCount.current += 1;
      if (pollCount.current < MAX_POLLS) {
        setTimeout(load, POLL_INTERVAL_MS);
      }
    } catch (err) {
      setError(err?.detail || err?.message || "Unable to load invoice.");
    }
  }, [token]);

  useEffect(() => {
    let cancelled = false;
    const confirm = sessionId && token
      ? publicPlatformInvoiceApi.confirm(token, sessionId).catch(() => null) // the webhook may still settle it
      : Promise.resolve(null);
    confirm.then((res) => {
      if (cancelled) return;
      if (res?.activation_pending_review) setActivationPending(true);
      load();
    });
    return () => { cancelled = true; };
  }, [load, sessionId, token]);

  const stillWaiting = invoice && !confirmed && pollCount.current >= MAX_POLLS;

  return (
    <div className="psp-root">
      <div className="psp-card">
        {error ? (
          <>
            <span className="psp-icon psp-icon--error">⚠️</span>
            <h1 className="psp-title">Something Went Wrong</h1>
            <p className="psp-msg">{error}</p>
          </>
        ) : confirmed ? (
          <>
            <span className="psp-icon psp-icon--success">✅</span>
            <h1 className="psp-title">Payment Received</h1>
            <p className="psp-msg">
              Thank you — your payment for invoice{" "}
              <span className="psp-mono">{invoice?.invoice_number}</span> has been confirmed.
            </p>
            {invoice && (
              <div className="psp-amount-card">
                <p className="psp-amount-label">Amount Paid</p>
                <p className="psp-amount-value">{fmtCcy(invoice.total_amount, invoice.currency)}</p>
              </div>
            )}
            {activationPending ? (
              <p className="psp-hint">
                Your payment is recorded, but your plan couldn't be switched on automatically. Zoiko
                support has been notified and will activate it — you don't need to pay again.
              </p>
            ) : (
              <p className="psp-hint">
                Your Zoiko plan is now active — every billing feature is unlocked. A receipt has been (or will
                shortly be) emailed to your organization's admin.
              </p>
            )}
            <Link to="/billing/workspace/zoiko-subscription" className="psp-cta">
              Continue to your workspace →
            </Link>
          </>
        ) : (
          <>
            <div className="psp-spinner" />
            <h1 className="psp-title">Confirming Your Payment…</h1>
            <p className="psp-msg">
              This usually takes just a few seconds while we confirm with Stripe.
            </p>
            {stillWaiting && (
              <p className="psp-hint">
                Still processing — this can occasionally take a minute. Refresh this page shortly,
                or check your email for a confirmation.
              </p>
            )}
          </>
        )}

        {token && (
          <Link to={`/platform-invoice/${token}`} className="psp-link">
            View full invoice →
          </Link>
        )}
      </div>
      <style>{STYLES}</style>
    </div>
  );
}

const STYLES = `
  .psp-root { min-height: 100vh; background: linear-gradient(135deg, #0f172a 0%, #1e293b 50%, #0f172a 100%); font-family: 'Inter', 'Segoe UI', system-ui, sans-serif; display: flex; align-items: center; justify-content: center; padding: 2rem 1rem; }
  .psp-card { max-width: 460px; width: 100%; text-align: center; background: rgba(30,41,59,0.75); border: 1px solid rgba(255,255,255,0.08); border-radius: 1.5rem; padding: 3rem 2.25rem; box-shadow: 0 20px 60px rgba(0,0,0,0.35); }
  .psp-icon { font-size: 3.5rem; display: block; margin-bottom: 1.25rem; }
  .psp-spinner { width: 3rem; height: 3rem; margin: 0 auto 1.5rem; border-radius: 50%; border: 3px solid rgba(59,130,246,0.2); border-top-color: #3b82f6; animation: psp-spin 0.8s linear infinite; }
  @keyframes psp-spin { to { transform: rotate(360deg); } }
  .psp-title { font-size: 1.4rem; font-weight: 800; color: #f8fafc; margin: 0 0 0.75rem; }
  .psp-msg { font-size: 0.92rem; color: #cbd5e1; line-height: 1.6; margin: 0 0 1.25rem; }
  .psp-mono { font-family: 'JetBrains Mono', 'Fira Mono', monospace; color: #93c5fd; }
  .psp-amount-card { background: linear-gradient(135deg, rgba(16,185,129,0.12), rgba(5,150,105,0.08)); border: 1px solid rgba(16,185,129,0.25); border-radius: 1rem; padding: 1.25rem; margin-bottom: 1.25rem; }
  .psp-amount-label { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.1em; color: #94a3b8; margin: 0 0 0.35rem; }
  .psp-amount-value { font-size: 1.9rem; font-weight: 800; color: #34d399; margin: 0; }
  .psp-hint { font-size: 0.8rem; color: #94a3b8; line-height: 1.6; margin: 0 0 1.5rem; }
  .psp-cta { display: block; margin: 0 0 1rem; padding: 0.8rem 1rem; border-radius: 0.75rem; background: linear-gradient(135deg, #2563eb, #1d4ed8); color: #fff; font-weight: 700; font-size: 0.9rem; text-decoration: none; box-shadow: 0 8px 20px rgba(37,99,235,0.35); }
  .psp-cta:hover { filter: brightness(1.08); }
  .psp-link { display: inline-block; margin-top: 0.5rem; font-size: 0.85rem; font-weight: 600; color: #60a5fa; text-decoration: none; }
  .psp-link:hover { text-decoration: underline; }
`;
