import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, ArrowRight, Loader2, Mail } from "lucide-react";
import { apiFetch } from "../api/client";
import LandingHeader from "../landing/LandingHeader";
import Footer from "../landing/Footer";
import { PLAN_CATALOG } from "../modules/billing-admin/zoikoPlanCatalog";

function Shell({ children }) {
  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900" style={{ colorScheme: "light" }}>
      <LandingHeader />
      <main className="flex flex-1 items-center justify-center px-4 py-12">
        <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-8 text-center shadow-sm">{children}</div>
      </main>
      <Footer />
    </div>
  );
}

/** Item 316: the same page for every email. A new one gets a link, the owner of a known one gets a message instead. */
export default function RegisterCheckEmailPage() {
  const navigate = useNavigate();
  const email = useLocation().state?.email;
  useEffect(() => { if (!email) navigate("/register", { replace: true }); }, [email, navigate]);
  return (
    <Shell>
      <Mail className="mx-auto h-10 w-10 text-blue-700" aria-hidden="true" />
      <h1 className="mt-4 text-xl font-bold">Check your email to continue</h1>
      <p className="mt-2 text-sm text-slate-600">We sent an email to <strong className="break-words text-slate-900">{email}</strong>. Open it and follow the link. The link works for 24 hours.</p>
      <p className="mt-4 text-sm text-slate-600">Nothing after a few minutes? Look in your spam folder, or <Link to="/register" className="font-semibold text-blue-700 underline">register again</Link>.</p>
      <p className="mt-2 text-sm text-slate-600">Already have an account? <Link to="/login" className="font-semibold text-blue-700 underline">Sign in</Link></p>
    </Shell>
  );
}

/** Opened from the email. The organization is created by the button, so a mail scanner that opens links creates nothing. */
export function RegisterConfirmPage() {
  const navigate = useNavigate();
  const token = new URLSearchParams(useLocation().hash.slice(1)).get("token");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(token ? null : "This link is not complete. Open it again from your email.");
  const create = async () => {
    setBusy(true); setError(null);
    try {
      const res = await apiFetch("/api/auth/register/confirm", { method: "POST", timeout: 60000, body: { token } });
      if (res.start_mode === "paid" && res.payment_token) { navigate(`/platform-invoice/${res.payment_token}/checkout`, { replace: true }); return; }
      navigate("/register/success", { replace: true, state: { organizationName: res.organization_name, email: res.user?.email || "", startMode: res.start_mode,
        planName: PLAN_CATALOG[res.intended_plan]?.name, trialEndsAt: res.trial_ends_at || null } });
    } catch (err) {
      setError(err.message || "Your account could not be created. Try again.");
      setBusy(false);
    }
  };
  return (
    <Shell>
      <h1 className="text-xl font-bold">Create your Zoiko Billing account</h1>
      {error ? (
        <p role="alert" className="mt-4 flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-left text-sm text-red-900">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />{error}
        </p>
      ) : <p className="mt-2 text-sm text-slate-600">Your email is confirmed. Create the account with the details you entered.</p>}
      {token && (
        <button type="button" onClick={create} disabled={busy}
          className="mt-6 inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-lg bg-blue-700 px-4 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-60">
          {busy ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" /> : null}{busy ? "Creating account…" : "Create account"}{busy ? null : <ArrowRight className="h-4 w-4" aria-hidden="true" />}
        </button>
      )}
      <p className="mt-4 text-sm text-slate-600"><Link to="/register" className="font-semibold text-blue-700 underline">Register again</Link> or <Link to="/login" className="font-semibold text-blue-700 underline">sign in</Link></p>
    </Shell>
  );
}
