import { useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { AlertCircle, Eye, EyeOff, Info, Loader2, ShieldCheck } from "lucide-react";
import { apiFetch, setSession } from "../api/client";
import { ROLE_DEFAULT_REDIRECT } from "../config/roles";
import { useAuth } from "../context/AuthContext";
import { MESSAGES, messageForAuthError } from "./LoginPage";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

// Zoiko staff sign-in (22 Dec 2026). It authenticates the Zoiko STAFF account only. A person who also has a customer (tenant)
// account with the same email uses the tenant sign-in for that one; the two accounts have separate passwords.
export default function StaffLoginPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [fieldErrors, setFieldErrors] = useState({});
  const submittingRef = useRef(false);
  const notice = location.state?.notice || null;

  async function handleSubmit(e) {
    e.preventDefault();
    if (submittingRef.current) return;
    const next = {};
    const trimmed = email.trim();
    if (!trimmed || !EMAIL_PATTERN.test(trimmed)) next.email = MESSAGES.invalidEmail;
    if (!password) next.password = MESSAGES.missingPassword;
    setFieldErrors(next);
    setError(null);
    if (Object.keys(next).length) return;
    submittingRef.current = true;
    setSubmitting(true);
    try {
      const data = await apiFetch("/api/auth/staff/login", { method: "POST", body: { email: trimmed, password } });
      if (!data?.access_token || !data?.user) throw { status: 502 };
      setSession(data);
      await login(data.user);
      navigate(location.state?.from?.pathname || ROLE_DEFAULT_REDIRECT[data.user.role] || "/super-admin/dashboard", { replace: true });
    } catch (err) {
      setError(messageForAuthError(err));
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  const input = (bad) =>
    `block w-full rounded-xl border bg-white px-4 py-3 text-[15px] text-slate-900 placeholder:text-slate-500 focus:outline-none focus:ring-4 ${
      bad ? "border-red-500 focus:ring-red-100" : "border-slate-300 hover:border-slate-400 focus:border-sky-500 focus:ring-sky-100"
    }`;
  const fieldError = (msg, id) => (msg ? <p id={id} role="alert" className="mt-1.5 text-xs font-medium text-red-700">{msg}</p> : null);

  return (
    <div className="flex min-h-dvh flex-col items-center justify-center bg-[#EEF2F8] px-4 py-10 font-sans">
      <main className="w-full max-w-[440px] rounded-3xl border border-slate-200 bg-white p-8 shadow-[0_24px_60px_-30px_rgba(15,23,42,0.35)]">
        <div className="flex items-center justify-center gap-2 text-sky-700">
          <ShieldCheck size={22} aria-hidden="true" />
          <span className="text-sm font-semibold uppercase tracking-wide">Zoiko staff</span>
        </div>
        <h1 className="mt-2 text-center text-[28px] font-extrabold leading-tight tracking-tight text-slate-950">Zoiko staff sign-in</h1>
        <p className="mt-1 text-center text-[15px] text-slate-700">For Zoiko team members only. Customers sign in on the regular page.</p>

        {notice && (
          <div role="status" data-testid="staff-login-notice" className="mt-5 flex items-start gap-2.5 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
            <Info size={16} className="mt-0.5 shrink-0" aria-hidden="true" /><span>{notice}</span>
          </div>
        )}
        {error && (
          <div role="alert" className="mt-5 flex items-start gap-2.5 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
            <AlertCircle size={16} className="mt-0.5 shrink-0" aria-hidden="true" /><span>{error}</span>
          </div>
        )}

        <form onSubmit={handleSubmit} noValidate className="mt-6 space-y-5">
          <div>
            <label htmlFor="staff-email" className="mb-2 block text-[15px] font-semibold text-slate-900">Zoiko work email</label>
            <input id="staff-email" type="email" autoComplete="username" value={email} placeholder="name@zoikogroup.com"
              onChange={(e) => { setEmail(e.target.value); setError(null); }}
              aria-invalid={Boolean(fieldErrors.email)} aria-describedby={fieldErrors.email ? "staff-email-error" : undefined}
              className={input(fieldErrors.email)} />
            {fieldError(fieldErrors.email, "staff-email-error")}
          </div>
          <div>
            <label htmlFor="staff-password" className="mb-2 block text-[15px] font-semibold text-slate-900">Staff password</label>
            <div className="relative">
              <input id="staff-password" type={showPassword ? "text" : "password"} autoComplete="current-password" value={password}
                onChange={(e) => { setPassword(e.target.value); setError(null); }} placeholder="Enter your staff password"
                aria-invalid={Boolean(fieldErrors.password)} aria-describedby={fieldErrors.password ? "staff-password-error" : undefined}
                className={`${input(fieldErrors.password)} pr-12`} />
              <button type="button" onClick={() => setShowPassword((v) => !v)} aria-label={showPassword ? "Hide password" : "Show password"}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-lg p-2 text-slate-600 hover:bg-slate-100">
                {showPassword ? <EyeOff size={20} /> : <Eye size={20} />}
              </button>
            </div>
            {fieldError(fieldErrors.password, "staff-password-error")}
          </div>
          <button type="submit" disabled={submitting} aria-busy={submitting}
            className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-700 px-4 py-3.5 text-lg font-semibold text-white hover:bg-blue-800 focus:outline-none focus-visible:ring-4 focus-visible:ring-sky-200 disabled:cursor-not-allowed disabled:opacity-60">
            {submitting && <Loader2 size={18} className="animate-spin" aria-hidden="true" />}
            {submitting ? "Signing in…" : "Sign in as Zoiko staff"}
          </button>
        </form>

        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 text-[15px]">
          <Link to="/super-admin/forgot-password" className="font-semibold text-sky-700 hover:underline">Forgot your staff password?</Link>
          <Link to="/login" className="font-semibold text-sky-700 hover:underline">Customer sign-in</Link>
        </div>
      </main>
    </div>
  );
}
