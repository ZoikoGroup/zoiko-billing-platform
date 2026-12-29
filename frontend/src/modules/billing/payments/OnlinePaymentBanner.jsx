import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle } from "lucide-react";
import { stripeConnectApi } from "../../../service/billingService";
import { mayEditBilling } from "../../../components/EditorOnly";

// Reason codes from GET /stripe/connect/payment-readiness (backend
// stripe_connect_service.online_payment_readiness).
const REASON_TEXT = {
  platform_key_missing: "Card payments aren't enabled on this platform yet. Contact Zoiko support.",
  not_connected: "No Stripe account is connected, so customers can't pay invoices online.",
  onboarding_incomplete: "Your Stripe onboarding isn't finished, so customers can't pay invoices online yet.",
  charges_disabled: "Stripe has disabled charges on your account, so customers can't pay invoices online.",
};

/**
 * Warns the org that invoices sent now can't be paid online, with a link to
 * Stripe Connect setup. Renders nothing when online payment is available or
 * the readiness check fails (it must never block the page it sits on).
 */
export default function OnlinePaymentBanner({ className = "" }) {
  const [readiness, setReadiness] = useState(null);

  useEffect(() => {
    let alive = true;
    Promise.resolve()
      .then(() => stripeConnectApi.getPaymentReadiness())
      .then((r) => { if (alive) setReadiness(r); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  if (!readiness || readiness.available) return null;
  const text = REASON_TEXT[readiness.reason] || "Customers can't pay invoices online yet.";
  const action = readiness.reason === "onboarding_incomplete" ? "Resume Stripe onboarding" : "Set up Stripe Connect";

  return (
    <div role="status" className={`flex flex-wrap items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800 ${className}`}>
      <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" aria-hidden="true" />
      <span className="flex-1 min-w-0">
        <strong>Online payment unavailable.</strong> {text}
      </span>
      {readiness.reason !== "platform_key_missing" && mayEditBilling() && (
        <Link to="/billing/payments/stripe" className="font-medium underline hover:text-amber-900">
          {action}
        </Link>
      )}
    </div>
  );
}
