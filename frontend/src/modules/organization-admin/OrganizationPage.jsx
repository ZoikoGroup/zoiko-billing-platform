import { useState, useEffect, useCallback, useRef, useMemo } from "react";
import { createPortal } from "react-dom";
import { getOrganizationDetails, updateOrganizationDetails } from "../../service/orgAdminService";
import { stripeConnectApi } from "../../service/billingService";
import {
  STRIPE_CONNECT_CALLBACK_PATH,
  rememberStripeConnectReturnPath,
} from "../billing/payments/stripeConnectReturn";
import { X, CheckCircle, AlertTriangle, Copy, Check, RefreshCw, Users, UserCheck, ShieldCheck, Pencil, ExternalLink } from "lucide-react";
import { KPI_TONES, KpiCard } from "./KpiCard";
import { useAuth } from "../../context/AuthContext";
import { ROLES } from "../../config/roles";
import { formatDisplayDate } from "../../utils/billing-helpers";
import { countryCodeOf, postcodeField, postcodeWarning } from "../../utils/addressHelp";
import { phoneInput, phoneProblem } from "../../utils/phone-rules";
import { checkEmail } from "../../utils/credential-rules";
import { organizationNameError } from "../../utils/text-validation";
import { useUnsavedChangesGuard } from "../../components/billing-ui";
import AddressCopies from "../tax-governance/AddressCopies";
import EmailDeliveryStatusCard from "../../components/notifications/EmailDeliveryStatusCard";
import {
  INDUSTRIES, OTHER_OPTION, COUNTRIES, statesFor, currencyOptions, timezoneGroups, timezoneLabel,
  MONTH_OPTIONS, daysIn, formatMonthDay, FISCAL_START_PRESETS, FISCAL_END_PRESETS, applyCountryChange,
} from "./orgFormOptions";

// Palette + type match the Login page: Inter/JetBrains Mono, blue/navy primary,
// emerald success, red danger, slate ink. See src/pages/LoginPage.jsx.
const styles = `
  @import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@500;600;700&display=swap');

  .org-dash{
    --bg:transparent;
    --glass: rgba(255,255,255,0.85);
    --glass-solid:#FFFFFF;
    --glass-border: #E5E7EB;
    --ink:#0F172A;
    --ink-soft:#374151;
    --ink-faint:#5B6B80;
    --primary:#2563EB;
    --primary-deep:#1D4ED8;
    --primary-soft: rgba(37,99,235,0.08);
    --accent:#60A5FA;
    --success:#047857;
    --success-soft:rgba(5,150,105,0.10);
    --danger:#DC2626;
    --danger-soft:#FEF2F2;
    --radius:14px;

    position:relative;
    background:var(--bg);
    color:var(--ink);
    font-family:'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    -webkit-font-smoothing:antialiased;
    min-height:100vh;
    overflow-x:clip;
    isolation:isolate;
  }
  .org-dash *{ box-sizing:border-box; }
  /* Dialog root, rendered into <body>: keeps the .org-dash styles and colours
     but none of the page's own box or stacking context. */
  .org-dash.org-dash-portal{ position:static; min-height:0; background:none; overflow:visible; isolation:auto; }

  .org-dash .orb{ position:absolute; border-radius:50%; filter:blur(100px); z-index:0; pointer-events:none; }
  .org-dash .orb-1{ width:560px; height:560px; top:-220px; right:-160px; background:radial-gradient(circle, rgba(37,99,235,0.08), transparent 70%); }
  .org-dash .orb-2{ width:480px; height:480px; bottom:-200px; left:-160px; background:radial-gradient(circle, rgba(37,99,235,0.06), transparent 70%); }

  .org-dash .page{ position:relative; z-index:2; margin:0 auto; padding:4px 0 24px; }

  @keyframes org-rise{ from{ opacity:0; transform:translateY(14px);} to{ opacity:1; transform:translateY(0);} }
  .org-dash .rise{ animation:org-rise .6s cubic-bezier(.2,.7,.3,1) both; }
  @media (prefers-reduced-motion: reduce){ .org-dash .rise{ animation:none; } }

  .org-dash .hero{
    display:flex; align-items:flex-start; justify-content:space-between; gap:20px;
    margin-bottom:20px; flex-wrap:wrap;
  }
  .org-dash h1.title{
    font-family:'Inter', sans-serif; font-weight:800; font-size:32px; line-height:1.2;
    margin:0 0 10px; letter-spacing:-0.5px; color:var(--ink);
  }
  @media (max-width:640px){ .org-dash h1.title{ font-size:26px; } }
  .org-dash .subtitle{ color:var(--ink-soft); font-size:15px; margin:0; max-width:520px; }
  .org-dash .head-actions{ display:flex; gap:10px; flex:none; margin-top:2px; }

  .org-dash .btn{
    font-family:'Inter', sans-serif; font-size:13.5px; font-weight:600;
    padding:12px 22px; border-radius:8px; cursor:pointer;
    display:inline-flex; align-items:center; gap:8px; border:1px solid transparent;
    transition:transform .18s ease, box-shadow .18s ease, background .18s ease, border-color .18s ease;
    white-space:nowrap;
  }
  .org-dash .btn:hover{ transform:translateY(-2px); }
  .org-dash .btn-primary{
    background:linear-gradient(135deg, var(--primary), var(--primary-deep));
    color:#fff; box-shadow:0 4px 16px rgba(37,99,235,0.35);
  }
  .org-dash .btn-primary:hover{ box-shadow:0 8px 22px rgba(37,99,235,0.45); }
  .org-dash .btn-ghost{ background:var(--glass-solid); color:var(--ink-soft); border-color:var(--glass-border); border-radius:8px; }
  .org-dash .btn-ghost:hover{ border-color:#D1D5DB; background:#F9FAFB; }
  .org-dash .btn[disabled]{ opacity:0.5; cursor:not-allowed; transform:none; }

  .org-dash .glass{
    background:var(--glass-solid); border:1.5px solid var(--glass-border); border-radius:var(--radius);
    box-shadow:0 1px 2px rgba(15,23,42,0.04), 0 8px 24px -12px rgba(15,23,42,0.10);
    transition:border-color .2s ease, transform .2s ease, box-shadow .2s ease;
  }
  .org-dash .glass:hover{ border-color:#D1D5DB; }

  .org-dash .id-card{
    padding:22px 28px; display:flex; align-items:center; justify-content:space-between;
    gap:20px; margin:0 0 20px; flex-wrap:wrap; position:relative; overflow:hidden;
  }
  .org-dash .id-left{ display:flex; align-items:center; gap:18px; }
  .org-dash .org-mark{
    width:60px; height:60px; border-radius:16px; flex:none; position:relative;
    background:linear-gradient(135deg, var(--primary), var(--primary-deep));
    display:flex; align-items:center; justify-content:center;
    box-shadow:0 4px 16px rgba(37,99,235,0.35);
  }
  .org-dash .org-mark svg{ width:27px; height:27px; }
  .org-dash .org-name{ font-family:'Inter', sans-serif; font-weight:800; font-size:22px; margin:0 0 8px; color:var(--ink); letter-spacing:-0.3px; }
  .org-dash .org-meta{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; font-size:13px; color:var(--ink-soft); }
  .org-dash .code-tag{
    font-family:'JetBrains Mono', monospace; font-size:11.5px; letter-spacing:0.03em;
    background:var(--primary-soft); color:var(--primary-deep); border:1px solid rgba(37,99,235,0.22);
    padding:3px 9px; border-radius:6px;
  }
  .org-dash .status-pill{
    display:inline-flex; align-items:center; gap:6px; font-size:12.5px; font-weight:600;
    padding:3px 10px 3px 8px; border-radius:100px; background:var(--success-soft); color:var(--success);
    border:1px solid rgba(5,150,105,0.22);
  }
  .org-dash .status-pill .dot{ width:6px; height:6px; border-radius:100px; background:currentColor; box-shadow:0 0 6px currentColor; }
  .org-dash .dim{ color:var(--ink-faint); }

  .org-dash .banner{
    display:flex; align-items:flex-start; gap:14px; padding:17px 20px; margin-bottom:32px;
    border-radius:8px; background:var(--danger-soft); border:1px solid #FECACA;
  }
  .org-dash .banner-icon{
    width:30px; height:30px; border-radius:9px; background:rgba(220,38,38,0.12);
    border:1px solid rgba(220,38,38,0.3); display:flex; align-items:center; justify-content:center;
    flex:none; color:var(--danger); font-weight:700; font-size:15px;
  }
  .org-dash .banner-text{ font-size:13.5px; line-height:1.6; color:#7F1D1D; }
  .org-dash .banner-text b{ color:var(--danger); }

  .org-dash .stat-strip{ display:grid; grid-template-columns:repeat(3, 1fr); gap:16px; margin-bottom:20px; }
  @media (max-width:860px){ .org-dash .stat-strip{ grid-template-columns:repeat(1, 1fr); gap:12px; } }
  .org-dash .stat-tile{
    padding:20px 22px; position:relative; overflow:hidden;
    display:flex; flex-direction:column; justify-content:space-between;
    min-height:114px;
  }
  .org-dash .stat-tile .glow{
    position:absolute; width:120px; height:120px; border-radius:50%; filter:blur(44px);
    top:-40px; right:-30px; opacity:0.18; pointer-events:none;
  }
  .org-dash .stat-label{ font-size:11.5px; font-weight:600; letter-spacing:0.05em; text-transform:uppercase; color:var(--ink-faint); margin:0 0 8px; }
  .org-dash .stat-value{ font-family:'Inter', sans-serif; font-size:28px; font-weight:800; margin:0 0 6px; line-height:1.1; color:var(--ink); letter-spacing:-0.02em; }
  .org-dash .stat-sub{ font-size:12px; color:var(--ink-soft); margin:0; line-height:1.4; }

  .org-dash .grid{ display:grid; grid-template-columns:repeat(auto-fit, minmax(320px, 1fr)); gap:16px; margin-bottom:16px; align-items:start; }
  @media (max-width:860px){ .org-dash .grid{ grid-template-columns:1fr; gap:14px; } }

  .org-dash .panel-head{
    display:flex; align-items:center; gap:12px; padding:20px 24px; border-bottom:1px solid var(--glass-border);
  }
  .org-dash .panel-icon{
    width:34px; height:34px; border-radius:10px; flex:none;
    display:flex; align-items:center; justify-content:center;
  }
  .org-dash .icon-blue{ background:#EFF6FF; color:#1D4ED8; border:1px solid #BFDBFE; }
  .org-dash .icon-violet{ background:#F5F3FF; color:#6D28D9; border:1px solid #DDD6FE; }
  .org-dash .icon-amber{ background:#FFFBEB; color:#B45309; border:1px solid #FDE68A; }
  .org-dash .icon-emerald{ background:#ECFDF5; color:#047857; border:1px solid #A7F3D0; }
  .org-dash .icon-indigo{ background:#EEF2FF; color:#4338CA; border:1px solid #C7D2FE; }
  .org-dash .glass.panel{ overflow:hidden; }
  .org-dash .glass.panel:hover{ box-shadow:0 1px 2px rgba(15,23,42,0.04), 0 14px 30px -16px rgba(15,23,42,0.18); }
  .org-dash .panel-accent{ height:3px; }

  /* identity card */
  .org-dash .id-card{ padding:0; display:block; }
  .org-dash .id-banner{ height:64px; background:linear-gradient(120deg, #1D4ED8 0%, #4F46E5 45%, #7C3AED 100%); position:relative; overflow:hidden; }
  .org-dash .id-banner::after{ content:""; position:absolute; inset:0; opacity:.14;
    background-image:linear-gradient(rgba(255,255,255,.7) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,.7) 1px, transparent 1px);
    background-size:22px 22px; }
  .org-dash .id-body{ display:flex; align-items:center; justify-content:space-between; gap:20px; flex-wrap:wrap; padding:16px 28px 22px; position:relative; }
  .org-dash .id-body .id-left{ align-items:flex-start; }
  .org-dash .id-body .org-mark{ margin-top:-46px; border:4px solid #fff; width:72px; height:72px; border-radius:18px; font-size:28px; font-weight:800; color:#fff;
    background:linear-gradient(135deg, #2563EB, #7C3AED); }
  .org-dash .copy-btn{
    display:inline-flex; align-items:center; gap:4px; border:1px solid rgba(37,99,235,0.22); background:#fff; color:var(--primary-deep);
    font-size:11px; font-weight:600; padding:3px 8px; border-radius:6px; cursor:pointer; transition:background .15s ease;
  }
  .org-dash .copy-btn:hover{ background:var(--primary-soft); }
  .org-dash .completeness{ min-width:240px; padding:14px 16px; border-radius:12px; background:#F8FAFC; border:1px solid var(--glass-border); }
  .org-dash .completeness-top{ display:flex; align-items:center; justify-content:space-between; gap:12px; font-size:12px; font-weight:600; color:var(--ink-soft); }
  .org-dash .completeness-pct{ font-size:18px; font-weight:800; color:var(--ink); }
  .org-dash .meter{ height:6px; border-radius:99px; background:#E2E8F0; overflow:hidden; margin:8px 0 6px; }
  .org-dash .meter > span{ display:block; height:100%; border-radius:99px; transition:width .7s ease; }
  .org-dash .completeness-hint{ font-size:12px; color:var(--ink-soft); margin:0; }
  .org-dash .link-btn{ background:none; border:none; padding:0; color:var(--primary-deep); font-weight:600; font-size:12.5px; cursor:pointer; text-decoration:underline; }
  .org-dash .link-btn:focus-visible{ outline:2px solid var(--primary); outline-offset:2px; border-radius:4px; }
  .org-dash .missing-list{ list-style:none; margin:4px 0 0; padding:0; display:flex; flex-wrap:wrap; gap:4px 12px; font-size:12.5px; color:var(--ink-soft); max-width:320px; }
  @media (max-width:640px){ .org-dash .missing-list{ max-width:none; } .org-dash .missing-list .link-btn{ min-height:44px; } }
  .org-dash .not-set{ display:inline-block; font-family:inherit; font-size:12px; font-style:italic; font-weight:500; color:#92400E; background:#FFFBEB; border:1px dashed #D97706; border-radius:6px; padding:0 7px; line-height:1.6; }
  .org-dash .label-line{ display:flex; align-items:center; justify-content:space-between; gap:8px; }
  .org-dash .form-field input::placeholder{ font-style:italic; }
  .org-dash .link-btn:hover{ text-decoration:underline; }
  .org-dash .row .value a{ color:var(--primary-deep); text-decoration:none; display:inline-flex; align-items:center; gap:4px; }
  .org-dash .row .value a:hover{ text-decoration:underline; }
  .org-dash .row:hover{ background:linear-gradient(90deg, transparent, #F8FAFC 12%, #F8FAFC 88%, transparent); }
  .org-dash .yesno{ display:inline-flex; align-items:center; gap:6px; font-size:12px; font-weight:600; padding:3px 10px; border-radius:100px; }
  .org-dash .yesno.on{ background:#ECFDF5; color:#047857; border:1px solid #A7F3D0; }
  .org-dash .yesno.off{ background:#F1F5F9; color:#475569; border:1px solid #E2E8F0; }
  .org-dash .stat-grid{ display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:16px; margin-bottom:20px; }
  @media (max-width:860px){ .org-dash .stat-grid{ grid-template-columns:1fr; gap:12px; } }

  /* support-access switch in the edit form */
  .org-dash .switch-row{ display:flex; align-items:flex-start; gap:12px; padding:12px 14px; border-radius:10px; border:1.5px solid var(--glass-border); background:#fff; cursor:pointer; }
  .org-dash .switch-row:hover{ border-color:#CBD5E1; }
  .org-dash .switch-row input{ position:absolute; opacity:0; width:1px; height:1px; }
  .org-dash .switch{ flex:none; width:38px; height:22px; border-radius:99px; background:#CBD5E1; position:relative; transition:background .2s ease; margin-top:1px; }
  .org-dash .switch::after{ content:""; position:absolute; top:3px; left:3px; width:16px; height:16px; border-radius:50%; background:#fff; box-shadow:0 1px 3px rgba(0,0,0,.2); transition:transform .2s ease; }
  .org-dash .switch-row input:checked + .switch{ background:var(--primary); }
  .org-dash .switch-row input:checked + .switch::after{ transform:translateX(16px); }
  .org-dash .switch-row input:focus-visible + .switch{ box-shadow:0 0 0 3px rgba(37,99,235,0.3); }
  .org-dash .switch-title{ font-size:13.5px; font-weight:600; color:var(--ink); margin:0; }
  .org-dash .switch-desc{ font-size:12px; color:var(--ink-faint); margin:2px 0 0; line-height:1.5; }
  .org-dash .form-warn{ margin:6px 0 0; font-size:12px; color:#B45309; }
  .org-dash .form-note{ margin:6px 0 0; font-size:12px; color:#1D4ED8; }
  .org-dash .form-inline{ display:grid; grid-template-columns:1.4fr 1fr; gap:8px; margin-top:8px; }
  .org-dash .form-field select:disabled{ background:#F9FAFB; color:#9CA3AF; }
  .org-dash .discard-bar{ display:flex; align-items:center; gap:10px; flex-wrap:wrap; padding:10px 12px; border-radius:8px; background:#FFFBEB; border:1px solid #FDE68A; color:#92400E; font-size:13px; }
  .org-dash .discard-bar span{ flex:1; min-width:180px; }
  .org-dash .dirty-dot{ display:inline-flex; align-items:center; gap:6px; font-size:12px; color:var(--ink-faint); margin-right:auto; }
  .org-dash .dirty-dot::before{ content:""; width:7px; height:7px; border-radius:50%; background:#F59E0B; }
  .org-dash .panel-title{ font-size:14.5px; font-weight:600; margin:0 0 2px; color:var(--ink); }
  .org-dash .panel-sub{ font-size:12px; color:var(--ink-faint); margin:0; }

  .org-dash .rows{ padding:6px 24px 18px; }
  .org-dash .row{
    display:flex; align-items:center; justify-content:space-between;
    gap:16px; padding:13px 0; border-bottom:1px solid #F3F4F6;
    font-size:13.5px;
  }
  .org-dash .row .label{ flex:none; }
  .org-dash .row .value{ min-width:0; overflow-wrap:anywhere; }
  .org-dash .row:last-child{ border-bottom:none; }
  .org-dash .row .label{ color:var(--ink-soft); }
  .org-dash .row .value{ font-weight:600; color:var(--ink); text-align:right; }
  .org-dash .row .value.mono{ font-family:'JetBrains Mono', monospace; font-weight:500; font-size:13px; }
  .org-dash .row .value.faint{ color:var(--ink-faint); font-weight:500; }

  .org-dash .modal-overlay{
    position:fixed; inset:0; z-index:100; display:flex; align-items:center; justify-content:center;
    background:rgba(15,23,42,0.45); padding:16px;
  }
  .org-dash .modal{
    width:100%; max-width:760px; max-height:90vh; max-height:90dvh; display:flex; flex-direction:column; overflow:hidden;
  }
  .org-dash .modal-head{
    display:flex; align-items:flex-start; justify-content:space-between; gap:12px;
    padding:22px 26px 18px; border-bottom:1px solid var(--glass-border);
  }
  .org-dash .modal-title{ font-family:'Inter', sans-serif; font-weight:800; font-size:19px; margin:0 0 3px; color:var(--ink); letter-spacing:-0.3px; }
  .org-dash .modal-sub{ font-size:12px; color:var(--ink-faint); margin:0; }
  .org-dash .modal-close{
    width:32px; height:32px; border-radius:8px; border:1px solid var(--glass-border);
    background:var(--glass-solid); color:var(--ink-soft); cursor:pointer; flex:none;
    display:flex; align-items:center; justify-content:center;
  }
  .org-dash .modal-close:hover{ color:var(--ink); border-color:#D1D5DB; }
  @media (max-width:639.98px){ .org-dash .modal-close{ width:44px; height:44px; } }
  .org-dash .modal-body{ padding:20px 26px; overflow-y:auto; display:flex; flex-direction:column; gap:16px; }
  .org-dash .form-grid{ display:grid; grid-template-columns:1fr 1fr; gap:14px; }
  @media (max-width:520px){ .org-dash .form-grid{ grid-template-columns:1fr; } }
  .org-dash .form-grid-3{ display:grid; grid-template-columns:repeat(3, 1fr); gap:14px; }
  @media (max-width:640px){ .org-dash .form-grid-3{ grid-template-columns:1fr; } }
  .org-dash .form-section{ display:flex; flex-direction:column; gap:14px; }
  .org-dash .form-section + .form-section{ padding-top:18px; border-top:1px solid var(--glass-border); }
  .org-dash .form-section-title{ margin:0; font-size:12px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; color:var(--ink-faint); }
  .org-dash .form-field label.req::after{ content:" *"; color:var(--danger); }
  .org-dash .form-hint{ margin:6px 0 0; font-size:12px; color:var(--ink-faint); }
  .org-dash .form-readonly{ display:flex; flex-wrap:wrap; gap:8px 18px; padding:10px 12px; border-radius:8px; background:#F9FAFB; border:1px dashed var(--glass-border); font-size:12.5px; color:var(--ink-soft); }
  .org-dash .form-readonly b{ color:var(--ink); font-weight:600; }
  .org-dash .form-alert{ padding:10px 12px; border-radius:8px; background:#FEF2F2; border:1px solid #FECACA; color:#B91C1C; font-size:13px; }
  .org-dash .form-field select{ width:100%; font-family:'Inter', sans-serif; font-size:14px; color:#111827; background:#fff; border:1.5px solid var(--glass-border); border-radius:8px; padding:11px 14px; outline:none; }
  .org-dash .form-field select:focus{ border-color:var(--primary); box-shadow:0 0 0 3px var(--primary-soft); }
  .org-dash .form-field .field-error{ margin:6px 0 0; font-size:12px; color:var(--danger); }
  .org-dash .form-field [aria-invalid="true"]{ border-color:var(--danger); }
  .org-dash .form-field label{ display:block; font-size:13px; font-weight:500; color:var(--ink-soft); margin-bottom:6px; }
  .org-dash .form-field input, .org-dash .form-field textarea{
    width:100%; font-family:'Inter', sans-serif; font-size:14px; color:#111827;
    background:#fff; border:1.5px solid var(--glass-border); border-radius:8px;
    padding:11px 14px; outline:none; transition:border-color .18s ease, box-shadow .18s ease;
  }
  .org-dash .form-field input:focus, .org-dash .form-field textarea:focus{
    border-color:var(--primary); box-shadow:0 0 0 3px var(--primary-soft);
  }
  .org-dash .form-field .mono{ font-family:'JetBrains Mono', monospace; font-size:13px; }
  .org-dash .modal-foot{
    display:flex; justify-content:flex-end; gap:10px; padding:16px 26px;
    border-top:1px solid var(--glass-border); background:#F9FAFB;
  }

  .org-dash .toast{
    position:fixed; bottom:26px; right:26px; z-index:70;
    display:flex; align-items:center; gap:10px; padding:14px 18px; border-radius:8px;
    font-size:13.5px; font-weight:600; color:#fff; box-shadow:0 18px 40px -14px rgba(15,23,42,0.4);
    animation:org-rise .4s cubic-bezier(.2,.7,.3,1) both;
    max-width:calc(100vw - 32px);
  }
  .org-dash .toast-success{ background:var(--success); }
  .org-dash .toast-danger{ background:var(--danger); }
  .org-dash .toast button{
    background:transparent; border:none; color:#fff; cursor:pointer; padding:2px; display:flex; align-items:center;
    border-radius:6px; margin-left:2px;
  }
  .org-dash .toast button:hover{ background:rgba(255,255,255,0.18); }

  /* ── Stripe panel ── */
  .org-dash .btn-sm{ padding:9px 16px; font-size:12.5px; border-radius:8px; }
  .org-dash .btn-danger{
    background:var(--glass-solid); color:var(--danger); border-color:rgba(220,38,38,0.35); border-radius:8px;
  }
  .org-dash .btn-danger:hover{ background:#FEF2F2; border-color:rgba(220,38,38,0.5); }

  .org-dash .stripe-panel{ padding:0; margin-top:16px; overflow:hidden; }
  .org-dash .stripe-panel-head{
    display:flex; align-items:center; gap:12px; padding:20px 24px; border-bottom:1px solid var(--glass-border);
    flex-wrap:wrap;
  }
  .org-dash .stripe-panel-title-wrap{ flex:1; min-width:200px; }
  .org-dash .stripe-panel-actions{ display:flex; gap:8px; flex:none; }
  .org-dash .stripe-panel-body{ padding:6px 24px 20px; }
  .org-dash .stripe-loading{ padding:16px 0; font-size:13px; color:var(--ink-faint); }
  .org-dash .stripe-status-summary{
    display:flex; align-items:center; gap:10px; margin:10px 0 4px; flex-wrap:wrap;
  }
  .org-dash .env-tag{
    font-size:11px; font-weight:600; padding:3px 9px; border-radius:100px;
    background:var(--primary-soft); color:var(--primary-deep); border:1px solid rgba(37,99,235,0.22);
  }
  .org-dash .env-tag--live{ background:rgba(5,150,105,0.10); color:var(--success); border-color:rgba(5,150,105,0.25); }
  .org-dash .stripe-ready-badge{
    display:inline-flex; align-items:center; gap:5px; font-size:11px; font-weight:600;
    padding:3px 9px; border-radius:100px; background:var(--success-soft); color:var(--success);
    border:1px solid rgba(5,150,105,0.25);
  }
  .org-dash .stripe-hint{
    margin-top:10px; padding:12px 14px; border-radius:8px; font-size:13px; line-height:1.5;
    background:var(--primary-soft); border:1px solid rgba(37,99,235,0.15); color:var(--ink-soft);
  }
  .org-dash .stripe-inline-error{
    display:flex; align-items:flex-start; gap:10px; margin:12px 0 8px; padding:12px 14px;
    border-radius:8px; background:#FEF2F2; border:1px solid #FECACA; color:#B91C1C;
    font-size:13px; line-height:1.5;
  }
  .org-dash .stripe-inline-error-icon{ flex:none; margin-top:2px; color:#DC2626; }
  .org-dash .stripe-inline-error-text{ flex:1; min-width:0; overflow-wrap:anywhere; }
  .org-dash .stripe-inline-error-dismiss{
    flex:none; background:transparent; border:none; color:#991B1B; cursor:pointer;
    padding:2px; border-radius:4px; display:flex; align-items:center;
  }
  .org-dash .stripe-inline-error-dismiss:hover{ background:rgba(220,38,38,0.12); }
  .org-dash .stripe-warning{
    margin-top:10px; padding:12px 14px; border-radius:8px; font-size:13px; line-height:1.6;
    background:rgba(245,158,11,0.08); border:1px solid rgba(245,158,11,0.28); color:#7C2D12;
  }
  .org-dash .stripe-warning-title{ font-weight:700; margin-bottom:4px; color:#B45309; }
  .org-dash .stripe-warning-item{ margin:2px 0; }
  .org-dash .stripe-warning-btn{ margin-top:8px; }

  @media (max-width:640px){
    .org-dash .page{ padding:20px 16px 64px; }
    .org-dash .hero{ flex-direction:column; align-items:stretch; gap:16px; }
    .org-dash .head-actions{ width:100%; margin-top:0; }
    .org-dash .head-actions .btn{ width:100%; justify-content:center; }
    .org-dash .id-body{ padding:14px 16px 18px; }
    .org-dash .completeness{ width:100%; }
    .org-dash .id-left{ gap:14px; }
    .org-dash .id-body .org-mark{ width:56px; height:56px; border-radius:14px; font-size:22px; margin-top:-40px; }
    .org-dash .org-mark svg{ width:22px; height:22px; }
    .org-dash .org-name{ font-size:19px; }
    .org-dash .org-meta{ font-size:12px; gap:8px; }
    .org-dash .panel-head{ padding:16px; }
    .org-dash .rows{ padding:4px 16px 14px; }
    .org-dash .row{ font-size:13px; padding:11px 0; }
    .org-dash .stripe-panel-head{ padding:16px; flex-direction:column; align-items:stretch; gap:14px; }
    .org-dash .stripe-panel-title-wrap{ min-width:0; }
    .org-dash .stripe-panel-actions{ width:100%; }
    .org-dash .stripe-panel-actions .btn{ width:100%; justify-content:center; padding:11px 16px; font-size:13.5px; min-height:44px; }
    .org-dash .stripe-panel-body{ padding:4px 16px 18px; }
    .org-dash .toast{
      left:16px; right:16px; bottom:16px; max-width:calc(100vw - 32px); justify-content:space-between;
    }
  }
  /* Phones: nothing below 12px (kept last so it wins over the tag rules above). */
  @media (max-width:639.98px){ .org-dash .code-tag, .org-dash .stat-label, .org-dash .env-tag, .org-dash .stripe-ready-badge{ font-size:12px; } }
`;

const STATUS_STYLES = {
  active: { bg: "rgba(5,150,105,0.10)", color: "#047857", border: "rgba(5,150,105,0.22)" },
  deactivated: { bg: "#F3F4F6", color: "#374151", border: "#E5E7EB" },
};

function StatusPill({ status }) {
  if (!status) return <span className="dim">—</span>;
  const s = STATUS_STYLES[status] || STATUS_STYLES.deactivated;
  return (
    <span className="status-pill" style={{ background: s.bg, color: s.color, borderColor: s.border }}>
      <span className="dot" />
      {status.charAt(0).toUpperCase() + status.slice(1)}
    </span>
  );
}

const STRIPE_STATUS_STYLES = {
  pending_onboarding:    { bg: "rgba(37,99,235,0.10)", color: "#1D4ED8", border: "rgba(37,99,235,0.22)" },
  onboarding_incomplete: { bg: "rgba(245,158,11,0.10)", color: "#B45309", border: "rgba(245,158,11,0.25)" },
  action_required:       { bg: "rgba(245,158,11,0.12)", color: "#B45309", border: "rgba(245,158,11,0.3)" },
  active:                { bg: "rgba(5,150,105,0.10)", color: "#047857", border: "rgba(5,150,105,0.22)" },
  restricted:            { bg: "rgba(220,38,38,0.10)", color: "#DC2626", border: "rgba(220,38,38,0.22)" },
  disabled:              { bg: "#F3F4F6", color: "#374151", border: "#E5E7EB" },
  disconnected:          { bg: "#F3F4F6", color: "#6B7280", border: "#E5E7EB" },
};

function StripeStatusPill({ status }) {
  if (!status) return <span className="dim">Not connected</span>;
  const s = STRIPE_STATUS_STYLES[status] || { bg: "#F3F4F6", color: "#374151", border: "#E5E7EB" };
  const label = status.replace(/_/g, " ");
  return (
    <span className="status-pill" style={{ background: s.bg, color: s.color, borderColor: s.border }}>
      <span className="dot" />
      {label.charAt(0).toUpperCase() + label.slice(1)}
    </span>
  );
}

/** Item 333: an empty field never looks like a saved value. */
const NotSet = (props) => <span className="not-set" {...props}>Not set</span>;

const DetailRow = ({ label, value, mono, faint, pill, href, external, children }) => (
  <div className="row">
    <span className="label">{label}</span>
    {pill ? (
      <span className="value"><StatusPill status={value} /></span>
    ) : children ? (
      <span className="value">{children}</span>
    ) : (
      <span className={`value ${mono ? "mono" : ""} ${faint ? "faint" : ""}`}>
        {value && href ? (
          <a href={href} target={external ? "_blank" : undefined} rel={external ? "noopener noreferrer" : undefined}>
            {value}{external && <ExternalLink size={12} aria-hidden="true" />}
          </a>
        ) : (value || <NotSet />)}
      </span>
    )}
  </div>
);

// Website values are stored as typed; make them clickable without turning a
// bare "acme.com" into a relative link.
const websiteHref = (w) => (!w ? null : /^https?:\/\//i.test(w) ? w : `https://${w}`);

// Fields that make the organization profile complete enough for invoices,
// tax documents and customer-facing email. Shown as a progress meter.
const PROFILE_FIELDS = [
  ["legal_name", "Legal name"], ["industry", "Industry"], ["email", "Email"], ["phone", "Phone"],
  ["website", "Website"], ["address", "Address"], ["city", "City"], ["state", "State"],
  ["postal_code", "Postal code"], ["country", "Country"], ["currency", "Currency"],
  ["tax_no", "Tax ID"], ["registration_number", "Registration number"],
];
export function profileCompleteness(org = {}) {
  // Item 319: the Tax ID comes from the registration; while that waits for approval it isn't missing.
  const waiting = (k) => k === "tax_no" && org.tax_registration_waiting;
  const fields = PROFILE_FIELDS.filter(([k]) => !waiting(k) && !String(org[k] ?? "").trim()).map(([key, label]) => ({ key, label }));
  const missing = fields.map((f) => f.label);
  const pct = Math.round(((PROFILE_FIELDS.length - missing.length) / PROFILE_FIELDS.length) * 100);
  return { pct, missing, fields };
}

// The fiscal year normally ends the day before it starts (04-01 -> 03-31).
// Returns the expected MM-DD end, or null when the start is not a valid MM-DD.
export function expectedFiscalYearEnd(start) {
  const mm = /^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.exec(String(start || "").trim());
  if (!mm) return null;
  const d = new Date(Date.UTC(2023, Number(mm[1]) - 1, Number(mm[2])));   // non-leap reference year
  if (d.getUTCMonth() !== Number(mm[1]) - 1) return null;                 // e.g. 02-30
  d.setUTCDate(d.getUTCDate() - 1);
  return `${String(d.getUTCMonth() + 1).padStart(2, "0")}-${String(d.getUTCDate()).padStart(2, "0")}`;
}

// Must stay at module scope: a component declared inside the page body is a new
// type on every render, so React remounts the input and focus is lost per keystroke.
const EditField = ({ id, label, value, onChange, onBlur, textarea, mono, error, warn, maxLength, type = "text", hint, placeholder, autoFocus, required, inputMode, autoComplete, readOnly, postcodeOf }) => {
  const Tag = textarea ? "textarea" : "input";
  const empty = !String(value || "").trim() && !/leave blank/.test(placeholder || "");
  const describedBy = [empty ? `${id}-empty` : null, error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className="form-field">
      <div className="label-line"><label htmlFor={id} className={required ? "req" : undefined}>{label}</label>{empty && <NotSet id={`${id}-empty`} />}</div>
      <Tag
        id={id}
        type={textarea ? undefined : type}
        readOnly={readOnly}
        {...(postcodeOf !== undefined ? postcodeField(value || "", postcodeOf, onChange) : {
          value: value || "", onBlur,
          onChange: readOnly ? undefined : type === "tel" ? phoneInput((e) => onChange(e.target.value)) : (e) => onChange(e.target.value),
        })}
        rows={textarea ? 3 : undefined}
        maxLength={maxLength}
        placeholder={placeholder}
        autoFocus={autoFocus}
        required={required}
        inputMode={inputMode}
        autoComplete={autoComplete}
        className={mono ? "mono" : undefined}
        aria-invalid={error ? "true" : undefined}
        aria-describedby={describedBy}
      />
      {hint && !error && !warn && <p id={`${id}-hint`} className="form-hint">{hint}</p>}
      {warn && !error && <p className="form-warn">{warn}</p>}
      {error && <p id={`${id}-error`} className="field-error">{error}</p>}
    </div>
  );
};

// A labelled <select>. `extra` keeps a saved value that isn't in the list
// selectable (shown as itself), so opening and saving never silently blanks it.
const SelectField = ({ id, label, value, onChange, options, placeholder, error, hint, note, required, groups, mono }) => {
  const flat = groups ? groups.flatMap((g) => g.options) : options;
  const known = flat.some((o) => o.value === value);
  const empty = !value;
  const describedBy = [empty ? `${id}-empty` : null, error ? `${id}-error` : null, hint ? `${id}-hint` : null].filter(Boolean).join(" ") || undefined;
  return (
    <div className="form-field">
      <div className="label-line"><label htmlFor={id} className={required ? "req" : undefined}>{label}</label>{empty && <NotSet id={`${id}-empty`} />}</div>
      <select id={id} value={value || ""} onChange={(e) => onChange(e.target.value)} className={mono ? "mono" : undefined}
        aria-invalid={error ? "true" : undefined} aria-describedby={describedBy}>
        <option value="">{placeholder || "Select…"}</option>
        {value && !known && <option value={value}>{value} (current)</option>}
        {groups
          ? groups.filter((g) => g.options.length).map((g) => (
            <optgroup key={g.label} label={g.label}>
              {g.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
            </optgroup>
          ))
          : options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
      </select>
      {hint && !error && !note && <p id={`${id}-hint`} className="form-hint">{hint}</p>}
      {note && !error && <p className="form-note" role="status">{note}</p>}
      {error && <p id={`${id}-error`} className="field-error">{error}</p>}
    </div>
  );
};

// Industry: a standard list plus "Other…" for anything else (typed).
const IndustryField = ({ value, onChange, custom, setCustom }) => {
  const inList = INDUSTRIES.includes(value);
  const selectValue = custom ? OTHER_OPTION : value || "";
  return (
    <div className="form-field">
      <div className="label-line"><label htmlFor="org-edit-industry">Industry</label>{!value && <NotSet id="org-edit-industry-empty" />}</div>
      <select id="org-edit-industry" value={selectValue} aria-describedby={value ? undefined : "org-edit-industry-empty"}
        onChange={(e) => {
          const v = e.target.value;
          if (v === OTHER_OPTION) { setCustom(true); onChange(inList ? "" : value || ""); }
          else { setCustom(false); onChange(v); }
        }}>
        <option value="">Select an industry…</option>
        {value && !inList && !custom && <option value={value}>{value} (current)</option>}
        {INDUSTRIES.map((i) => <option key={i} value={i}>{i}</option>)}
        <option value={OTHER_OPTION}>Other…</option>
      </select>
      {custom && (
        <input id="org-edit-industry-other" aria-label="Specify industry" style={{ marginTop: 8 }} value={value || ""}
          onChange={(e) => onChange(e.target.value)} maxLength={100} placeholder="Type your industry" autoFocus />
      )}
    </div>
  );
};

// Fiscal date (MM-DD): common presets, or a custom month + day.
const FiscalDateField = ({ id, label, value, onChange, presets, error, warn, hint }) => {
  const isPreset = presets.some((p) => p.value === value);
  const [custom, setCustom] = useState(Boolean(value) && !isPreset);
  const [mm, dd] = /^\d{2}-\d{2}$/.test(value || "") ? value.split("-") : ["", ""];
  const setPart = (m, d) => {
    if (!m) { onChange(""); return; }
    const day = Math.min(Number(d || 1), daysIn(m));
    onChange(`${m}-${String(day).padStart(2, "0")}`);
  };
  return (
    <div className="form-field">
      <label htmlFor={id}>{label}</label>
      <select id={id} value={custom ? (value || "custom") : (value || "")}
        onChange={(e) => {
          const v = e.target.value;
          if (v === "custom") { setCustom(true); if (!value) onChange(""); return; }
          setCustom(false); onChange(v);
        }}
        aria-invalid={error ? "true" : undefined}>
        <option value="">Not set</option>
        {presets.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
        {custom && value && !isPreset && <option value={value}>{formatMonthDay(value)} (custom)</option>}
        <option value="custom">Custom date…</option>
      </select>
      {custom && (
        <div className="form-inline">
          <select aria-label={`${label} month`} value={mm} onChange={(e) => setPart(e.target.value, dd)}>
            <option value="">Month</option>
            {MONTH_OPTIONS.map((mo) => <option key={mo.value} value={mo.value}>{mo.label}</option>)}
          </select>
          <select aria-label={`${label} day`} value={dd} disabled={!mm} onChange={(e) => setPart(mm, e.target.value)}>
            <option value="">Day</option>
            {Array.from({ length: daysIn(mm || "01") }, (_, i) => String(i + 1).padStart(2, "0")).map((d) => (
              <option key={d} value={d}>{Number(d)}</option>
            ))}
          </select>
        </div>
      )}
      {hint && !error && !warn && <p className="form-hint">{hint}</p>}
      {warn && !error && <p className="form-warn">{warn}</p>}
      {error && <p className="field-error">{error}</p>}
    </div>
  );
};

// Every field the API both returns (GET /organizations/me/detail) and accepts
// (PUT /organizations/me, OrganizationUpdate). The form used to expose only 5
// of them. Code, status, admin and registration date are system-controlled.
export const ORG_EDIT_FIELDS = [
  "name", "legal_name", "industry", "email", "phone", "website",
  "address", "city", "state", "postal_code", "country",
  "currency", "timezone", "fiscal_year_start", "fiscal_year_end",
  "tax_no", "registration_number", "require_tenant_approval_for_support_access",
];

export function orgToForm(org = {}) {
  const form = {};
  for (const k of ORG_EDIT_FIELDS) form[k] = org[k] ?? "";
  form.tax_no = "";                      // R2-14: the tax ID is stored encrypted; the form never prefills it (not even masked)
  form.timezone = org.timezone || "UTC";
  form.require_tenant_approval_for_support_access = Boolean(org.require_tenant_approval_for_support_access);
  return form;
}

// Only fields the user actually changed are sent; a cleared optional field is
// sent as null (an empty string would fail e.g. the email validator).
export function orgFormChanges(form, original) {
  const changes = {};
  for (const k of ORG_EDIT_FIELDS) {
    if (k === "require_tenant_approval_for_support_access") {
      const currentVal = Boolean(form[k]);
      const beforeVal = Boolean(original[k]);
      if (currentVal !== beforeVal) {
        changes[k] = currentVal;
      }
      continue;
    }
    let v = typeof form[k] === "string" ? form[k].trim() : form[k];
    if (k === "tax_no" && (!v || v.startsWith("•"))) continue;   // blank or a masked echo is never a new tax ID
    if (k === "currency" && v) v = v.toUpperCase();
    const before = original[k] ?? "";
    if ((v ?? "") === (typeof before === "string" ? before.trim() : before)) continue;
    changes[k] = v === "" && k !== "name" ? null : v;
  }
  return changes;
}

// Mirrors the backend OrganizationUpdate rules (organizations/schemas.py).
/** Name problems shown while typing. A name saved before this rule stays valid until it is changed. */
function orgNameProblems(form, original) {
  const check = (key, label) => ((form[key] || "").trim() === (original?.[key] || "").trim() ? "" : organizationNameError(label, form[key]));
  return { name: check("name", "Organization name"), legal_name: check("legal_name", "Legal name") };
}

/** Why this email can't be saved, or "". Covers the format, misspelled providers and impossible domains. */
function orgEmailProblem(form, original) {
  const email = (form.email || "").trim();
  if (!email || email === (original?.email || "").trim()) return "";
  const problem = checkEmail(email);
  if (!problem) return "";
  return problem.suggestion ? `${problem.message} Did you mean ${problem.suggestion}?` : problem.message;
}

export function validateOrgForm(form, original = null) {
  const errors = {};
  const names = orgNameProblems(form, original);
  const val = (k) => (form[k] || "").trim();
  const name = val("name");
  if (!name) errors.name = "Organization name is required.";
  else if (name.length > 200) errors.name = "Organization name must be 200 characters or fewer.";
  else if (names.name) errors.name = names.name;
  if (names.legal_name) errors.legal_name = names.legal_name;
  const max = { legal_name: 255, city: 100, state: 100, country: 100, postal_code: 20, website: 500 };
  for (const [k, n] of Object.entries(max)) if (val(k).length > n) errors[k] = `Must be ${n} characters or fewer.`;
  const currency = val("currency");
  if (currency && !/^[A-Za-z]{3}$/.test(currency)) errors.currency = "Use a 3-letter currency code, e.g. USD.";
  const email = orgEmailProblem(form, original);
  if (email) errors.email = email;
  const phone = phoneProblem(form.phone, { country: val("country") });
  if (phone) errors.phone = phone;
  const website = val("website");
  if (website && !/^(https?:\/\/)?[^\s/$.?#]+\.[^\s]{2,}$/i.test(website)) errors.website = "Enter a valid website, e.g. https://example.com.";
  for (const k of ["fiscal_year_start", "fiscal_year_end"]) {
    const v = val(k);
    if (v && !/^(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(v)) errors[k] = "Use MM-DD, e.g. 04-01.";
  }
  return errors;
}

const StatTile = ({ glowColor, label, value, sub, valueColor }) => (
  <div className="kpi-card kpi-edge stat-tile" style={{ "--kpi": glowColor }}>
    <p className="stat-label">{label}</p>
    <p className="stat-value" style={valueColor ? { color: valueColor } : undefined}>{value}</p>
    <p className="stat-sub">{sub}</p>
  </div>
);

export default function OrgAdminOrganizationPage() {
  const [org, setOrg] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [showEdit, setShowEdit] = useState(false);
  const [editForm, setEditForm] = useState({});
  const [saving, setSaving] = useState(false);
  const [formErrors, setFormErrors] = useState({});
  const [saveError, setSaveError] = useState(null);
  const editButtonRef = useRef(null);
  const [industryCustom, setIndustryCustom] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [countryNote, setCountryNote] = useState(null);
  const [toast, setToast] = useState({ msg: null, type: "success" });
  const { user } = useAuth();
  // PUT /organizations/me is org-admin only; billing admins get a read-only view.
  const canEdit = user?.role === ROLES.ORG_ADMIN || user?.role === ROLES.SUPER_ADMIN;
  const [stripe, setStripe] = useState(null);
  const [stripeLoading, setStripeLoading] = useState(false);
  const [stripeBusy, setStripeBusy] = useState(null);
  const [stripeError, setStripeError] = useState(null);
  const [codeCopied, setCodeCopied] = useState(false);

  const copyCode = (code) => {
    if (!code) return;
    const fail = () => setToast({ msg: "Could not copy the organization code.", type: "error" });
    const done = () => { setCodeCopied(true); setTimeout(() => setCodeCopied(false), 1800); };
    try {
      if (navigator.clipboard?.writeText) navigator.clipboard.writeText(code).then(done, fail);
      else fail();
    } catch {
      fail();
    }
  };

  const fetchStripeStatus = () => {
    setStripeLoading(true);
    return stripeConnectApi.getStatus()
      .then((data) => {
        setStripe(data);
      })
      .catch((err) => {
        // Shown inline in the Stripe card; a toast on page load duplicated it.
        setStripeError(err?.detail || err?.message || "Failed to load Stripe status.");
      })
      .finally(() => setStripeLoading(false));
  };

  const refreshStripeStatus = () => {
    setStripeBusy("sync");
    setStripeError(null);
    stripeConnectApi.sync()
      .then(setStripe)
      .then(() => setToast({ msg: "Stripe status refreshed.", type: "success" }))
      .catch((err) => {
        const msg = err?.detail || err?.message || "Failed to refresh Stripe status.";
        setStripeError(msg);
        setToast({ msg, type: "error" });
      })
      .finally(() => setStripeBusy(null));
  };

  const handleConnectStripe = async () => {
    setStripeBusy("connect");
    setStripeError(null);
    try {
      // Stripe only redirects to URIs registered in the Connect settings, and
      // the one registered is the dedicated callback page. Sending this page's
      // own URL made Stripe stop on "Invalid redirect URI". The callback page
      // completes the exchange and returns the admin here.
      const redirectUri = `${window.location.origin}${STRIPE_CONNECT_CALLBACK_PATH}`;
      rememberStripeConnectReturnPath(window.location.pathname);
      const result = await stripeConnectApi.getOnboardingUrl(redirectUri);
      if (result?.url) {
        window.location.href = result.url;
        return;
      }
      const msg = "Stripe onboarding URL could not be generated.";
      setStripeError(msg);
      setToast({ msg, type: "error" });
    } catch (err) {
      const msg = err?.detail || err?.message || "Failed to start Stripe onboarding.";
      setStripeError(msg);
      setToast({ msg, type: "error" });
    } finally {
      setStripeBusy(null);
    }
  };

  const handleDisconnectStripe = async () => {
    const ok = window.confirm(
      "Disconnect Stripe? Online payments for this organization will stop until you reconnect."
    );
    if (!ok) return;
    setStripeBusy("disconnect");
    setStripeError(null);
    try {
      await stripeConnectApi.disconnect();
      await fetchStripeStatus();
      setToast({ msg: "Stripe disconnected.", type: "success" });
    } catch (err) {
      const msg = err?.detail || err?.message || "Failed to disconnect Stripe.";
      setStripeError(msg);
      setToast({ msg, type: "error" });
    } finally {
      setStripeBusy(null);
    }
  };

  // Initial Stripe status load. On return from the Stripe Connect OAuth
  // callback (?code=&state=) the completeOAuth response IS the fresh status,
  // so the plain GET is skipped -- running both in parallel let a slower
  // GET (taken before the connection was saved) overwrite "connected" with
  // a stale "not connected". If the OAuth exchange fails we fall back to
  // the regular status GET so the card still renders.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("code");
    const state = params.get("state");
    const errorParam = params.get("error_description") || params.get("error");

    if (errorParam) {
      const msg = `Stripe connection was not completed: ${errorParam}`;
      setStripeError(msg);
      setToast({ msg, type: "error" });
      window.history.replaceState({}, document.title, window.location.pathname);
      fetchStripeStatus();
      return;
    }

    if (!code || !state) {
      fetchStripeStatus();
      return;
    }
    setStripeBusy("callback");
    setStripeError(null);
    stripeConnectApi.completeOAuth(code, state)
      .then((status) => { setStripe(status); setToast({ msg: "Stripe connected successfully.", type: "success" }); })
      .catch((err) => {
        const msg = err?.detail || err?.message || "Failed to complete Stripe connection.";
        setStripeError(msg);
        setToast({ msg, type: "error" });
        fetchStripeStatus();
      })
      .finally(() => {
        setStripeBusy(null);
        window.history.replaceState({}, document.title, window.location.pathname);
      });
  }, []);

  // `silent` refreshes after a save without swapping the page for the skeleton.
  const fetchOrg = ({ silent = false } = {}) => {
    if (!silent) setLoading(true);
    return getOrganizationDetails()
      .then(setOrg)
      .catch((err) => { if (!silent) setError(err?.detail || err?.message || "Failed to load organization details."); })
      .finally(() => { if (!silent) setLoading(false); });
  };

  useEffect(() => { fetchOrg(); }, []);

  // Auto-dismiss toasts so stale messages don't linger over the page.
  useEffect(() => {
    if (!toast.msg) return undefined;
    const t = setTimeout(() => setToast({ msg: null, type: "success" }), 5000);
    return () => clearTimeout(t);
  }, [toast.msg]);

  const pendingChanges = useMemo(
    () => (showEdit && org ? orgFormChanges(editForm, orgToForm(org)) : {}),
    [showEdit, editForm, org],
  );
  const nameProblems = showEdit && org ? orgNameProblems(editForm, orgToForm(org)) : {};
  const dirty = Object.keys(pendingChanges).length > 0;
  // BUG-24: reloading, closing the tab or following a link asks first.
  useUnsavedChangesGuard(dirty, "You have unsaved organization changes. Leave this page and discard them?");

  // Cancel discards edits; focus returns to the button that opened the dialog.
  const closeEdit = useCallback(() => {
    if (saving) return;
    setShowEdit(false);
    setConfirmDiscard(false);
    setTimeout(() => editButtonRef.current?.focus(), 0);
  }, [saving]);

  // Escape / clicking outside ask before throwing away unsaved edits.
  const requestClose = useCallback(() => {
    if (saving) return;
    if (dirty) setConfirmDiscard(true);
    else closeEdit();
  }, [saving, dirty, closeEdit]);

  useEffect(() => {
    if (!showEdit) return undefined;
    const onKey = (e) => { if (e.key === "Escape") requestClose(); };
    document.addEventListener("keydown", onKey);
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = prevOverflow;
    };
  }, [showEdit, requestClose]);

  const setField = (key) => (v) => {
    setEditForm((f) => ({ ...f, [key]: v }));
    setFormErrors((e) => (e[key] ? { ...e, [key]: undefined } : e));
    setConfirmDiscard(false);
  };

  // Checked when the user leaves the field, not after every letter.
  const checkEmailField = () => {
    const email = orgEmailProblem(editForm, orgToForm(org));
    if (email) setFormErrors((e) => ({ ...e, email }));
  };

  const setCountry = (country) => {
    const { form, notes } = applyCountryChange(editForm, country);
    setEditForm(form);
    setCountryNote(notes.length ? `${notes.join(" · ")} to match ${country}.` : null);
    setFormErrors((e) => ({ ...e, country: undefined, state: undefined, currency: undefined, phone: undefined }));
    setConfirmDiscard(false);
  };

  // Fiscal year end follows the start while it still matches the old start's
  // expected end (or is empty); a deliberately different end is kept.
  const setFiscalStart = (start) => {
    setEditForm((f) => {
      const oldExpected = expectedFiscalYearEnd(f.fiscal_year_start);
      const followEnd = !String(f.fiscal_year_end || "").trim() || f.fiscal_year_end === oldExpected;
      const newExpected = expectedFiscalYearEnd(start);
      return { ...f, fiscal_year_start: start, fiscal_year_end: followEnd && newExpected ? newExpected : f.fiscal_year_end };
    });
    setFormErrors((e) => ({ ...e, fiscal_year_start: undefined, fiscal_year_end: undefined }));
    setConfirmDiscard(false);
  };

  // `field`: a missing detail that was clicked in the list; the dialog opens on it.
  const openEdit = (field) => {
    if (typeof field === "string") setTimeout(() => { const el = document.getElementById(`org-edit-${field}`); el?.scrollIntoView?.({ block: "center" }); el?.focus(); }, 0);
    const form = orgToForm(org);
    setEditForm(form);
    setIndustryCustom(false);
    setCountryNote(null);
    setConfirmDiscard(false);
    setFormErrors({});
    setSaveError(null);
    setShowEdit(true);
  };

  const handleSave = async (e) => {
    e?.preventDefault?.();
    if (saving) return; // no duplicate submissions
    const errors = validateOrgForm(editForm, orgToForm(org));
    setFormErrors(errors);
    if (Object.keys(errors).length) return;
    const changes = orgFormChanges(editForm, orgToForm(org));
    if (!Object.keys(changes).length) { closeEdit(); return; }
    setSaving(true);
    setSaveError(null);
    try {
      await updateOrganizationDetails(changes);
      // Show the server's saved values (not the local form) once it confirms.
      await fetchOrg({ silent: true });
      setShowEdit(false);
      setConfirmDiscard(false);
      setToast({ msg: "Organization updated successfully.", type: "success" });
    } catch (err) {
      // Keep the dialog open with the user's input; the page still shows the
      // last saved values.
      // A refused email (e.g. its domain takes no mail) is shown on its field.
      if (changes.email && err?.status === 400 && /^email addresses at /i.test(err.message || "")) {
        setFormErrors((e) => ({ ...e, email: err.message }));
        document.getElementById("org-edit-email")?.focus();
      } else setSaveError(err?.message || "The organization could not be updated. Please try again.");
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="org-dash">
        <style>{styles}</style>
        <div className="orb orb-1" />
        <div className="orb orb-2" />
        <div className="page">
          <div className="hero rise">
            <div>
              <div style={{ width: 180, height: 32, borderRadius: 8, background: "#E5E7EB", marginBottom: 10 }} />
              <div style={{ width: 320, height: 16, borderRadius: 6, background: "#F1F5F9" }} />
            </div>
          </div>
          <div className="id-card glass rise" style={{ animationDelay: ".1s" }}>
            <div className="id-left" style={{ gap: 16 }}>
              <div style={{ width: 60, height: 60, borderRadius: 16, background: "#E5E7EB" }} />
              <div>
                <div style={{ width: 180, height: 24, borderRadius: 6, background: "#E5E7EB", marginBottom: 8 }} />
                <div style={{ width: 260, height: 14, borderRadius: 4, background: "#F1F5F9" }} />
              </div>
            </div>
          </div>
          <div className="stat-strip rise" style={{ animationDelay: ".2s" }}>
            {[1, 2, 3].map((i) => (
              <div key={i} style={{ flex: 1, padding: "20px 24px", borderRadius: 14, background: "#fff", border: "1.5px solid #E5E7EB" }}>
                <div style={{ width: 80, height: 12, borderRadius: 4, background: "#F1F5F9", marginBottom: 10 }} />
                <div style={{ width: 48, height: 28, borderRadius: 6, background: "#E5E7EB" }} />
              </div>
            ))}
          </div>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="org-dash">
        <style>{styles}</style>
        <div className="orb orb-1" />
        <div className="orb orb-2" />
        <div className="page">
          <div className="banner">
            <div className="banner-icon">!</div>
            <div className="banner-text" style={{ flex: 1 }}>
              <b>{error}</b>
              <div style={{ marginTop: 4 }}>Check your connection and try again.</div>
            </div>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setError(null); fetchOrg(); }}>
              <RefreshCw size={14} /> Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const totalCustomers = org.total_customers || 0;
  const activeCustomers = org.active_customers || 0;
  const billingAdmins = org.billing_admins || 0;
  const activePct = totalCustomers > 0 ? Math.round((activeCustomers / totalCustomers) * 100) : null;
  const currency = org.currency;
  const regDate = org.created_at ? formatDisplayDate(org.created_at) : "—";
  const profile = profileCompleteness(org);
  const profileColor = profile.pct >= 85 ? "#059669" : profile.pct >= 50 ? "#D97706" : "#DC2626";
  const supportApproval = Boolean(org.require_tenant_approval_for_support_access);
  const orgInitial = (org.name || "?").trim().charAt(0).toUpperCase();
  const expectedEnd = showEdit ? expectedFiscalYearEnd(editForm.fiscal_year_start) : null;
  const typedEnd = String(editForm.fiscal_year_end || "").trim();
  const fiscalEndWarning = expectedEnd && typedEnd && typedEnd !== expectedEnd
    ? `A fiscal year starting ${String(editForm.fiscal_year_start).trim()} normally ends ${expectedEnd}.`
    : null;

  return (
    <div className="org-dash">
      <style>{styles}</style>
      <div className="orb orb-1" />
      <div className="orb orb-2" />

      <div className="page">

        <div className="hero rise" style={{ animationDelay: ".05s" }}>
          <div>
            <h1 className="title">My Organization</h1>
            <p className="subtitle">A live record of your organization's identity, billing defaults and payment setup.</p>
          </div>
          {canEdit && (
            <div className="head-actions">
              <button ref={editButtonRef} className="btn btn-primary" onClick={openEdit}>
                <Pencil size={15} /> Edit organization
              </button>
            </div>
          )}
        </div>

        {/* Item 346: the company record or Billing Settings has another address */}
        <div className="mb-4 empty:hidden"><AddressCopies admin={user?.role === ROLES.ORG_ADMIN} reload={[org.address, org.city, org.postal_code, org.country].join("|")} onDone={() => fetchOrg({ silent: true })} /></div>

        <div className="id-card glass rise" style={{ animationDelay: ".1s", overflow: "hidden" }}>
          <div className="id-banner" aria-hidden="true" />
          <div className="id-body">
            <div className="id-left">
              <div className="org-mark" aria-hidden="true">{orgInitial}</div>
              <div style={{ minWidth: 0 }}>
                <p className="org-name">{org.name}</p>
                <div className="org-meta">
                  <span className="code-tag">{org.code}</span>
                  {org.code && (
                    <button type="button" className="copy-btn" onClick={() => copyCode(org.code)} aria-label="Copy organization code">
                      {codeCopied ? <Check size={12} /> : <Copy size={12} />}
                      {codeCopied ? "Copied" : "Copy"}
                    </button>
                  )}
                  <StatusPill status={org.status} />
                  <span className="dim">·</span>
                  <span>Admin&nbsp;<b style={{ color: "var(--ink)" }}>{org.admin_name || "—"}</b></span>
                  {org.admin_email && (
                    <>
                      <span className="dim">·</span>
                      <span>{org.admin_email}</span>
                    </>
                  )}
                </div>
              </div>
            </div>

            <div className="completeness" data-testid="profile-completeness">
              <div className="completeness-top">
                <span>Profile completeness</span>
                <span className="completeness-pct">{profile.pct}%</span>
              </div>
              <div className="meter" role="progressbar" aria-label="Profile completeness" aria-valuemin={0} aria-valuemax={100} aria-valuenow={profile.pct}>
                <span style={{ width: `${profile.pct}%`, background: profileColor }} />
              </div>
              {profile.missing.length === 0 ? (
                <p className="completeness-hint">All key details are filled in.</p>
              ) : (
                <>
                  <p className="completeness-hint" id="org-missing">{profile.missing.length} detail{profile.missing.length === 1 ? "" : "s"} missing{canEdit ? ". Choose one to fill it in:" : ":"}</p>
                  <ul className="missing-list" aria-labelledby="org-missing">
                    {profile.fields.map((f) => <li key={f.key}>{canEdit ? <button type="button" className="link-btn" onClick={() => openEdit(f.key)}>{f.label}</button> : f.label}</li>)}
                  </ul>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="stat-grid rise" style={{ animationDelay: ".2s" }}>
          <KpiCard label="Total Customers" value={totalCustomers} supporting="Across your organization" icon={Users} tone={KPI_TONES.blue} />
          <KpiCard label="Active Customers" value={activeCustomers}
            supporting={activePct == null ? "No customers yet" : `${activePct}% of customer base`}
            icon={UserCheck} tone={KPI_TONES.emerald} progress={activePct} />
          <KpiCard label="Billing Admins" value={billingAdmins} supporting="Users with the Billing Admin role" icon={ShieldCheck} tone={KPI_TONES.violet} />
        </div>

        <div className="grid rise" style={{ animationDelay: ".25s" }}>
          <div className="glass panel">
            <div className="panel-accent" style={{ background: "linear-gradient(90deg,#2563EB,#60A5FA)" }} />
            <div className="panel-head">
              <div className="panel-icon icon-blue">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M4 7h16M4 12h16M4 17h10" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" /></svg>
              </div>
              <div>
                <p className="panel-title">Organization details</p>
                <p className="panel-sub">Core identity information</p>
              </div>
            </div>
            <div className="rows">
              <DetailRow label="Organization Name" value={org.name} />
              <DetailRow label="Legal Name" value={org.legal_name} />
              <DetailRow label="Organization Code" value={org.code} mono />
              <DetailRow label="Industry" value={org.industry} />
              <DetailRow label="Organization Admin" value={org.admin_name} />
              <DetailRow label="Admin Email" value={org.admin_email} href={org.admin_email ? `mailto:${org.admin_email}` : null} />
              <DetailRow label="Organization Status" value={org.status} pill />
              <DetailRow label="Registration Date" value={regDate} mono />
            </div>
          </div>

          <div className="glass panel">
            <div className="panel-accent" style={{ background: "linear-gradient(90deg,#7C3AED,#A78BFA)" }} />
            <div className="panel-head">
              <div className="panel-icon icon-violet">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><path d="M12 21s-7-6.2-7-11a7 7 0 0 1 14 0c0 4.8-7 11-7 11Z" stroke="currentColor" strokeWidth="1.8" /><circle cx="12" cy="10" r="2.5" stroke="currentColor" strokeWidth="1.8" /></svg>
              </div>
              <div>
                <p className="panel-title">Contact &amp; address</p>
                <p className="panel-sub">How customers and Zoiko reach you</p>
              </div>
            </div>
            <div className="rows">
              <DetailRow label="Email" value={org.email} href={org.email ? `mailto:${org.email}` : null} />
              <DetailRow label="Phone" value={org.phone} href={org.phone ? `tel:${String(org.phone).replace(/[^+\d]/g, "")}` : null} />
              <DetailRow label="Website" value={org.website} href={websiteHref(org.website)} external />
              <DetailRow label="Address" value={org.address} />
              <DetailRow label="City" value={org.city} />
              <DetailRow label="State / Region" value={org.state} />
              <DetailRow label="Postal Code" value={org.postal_code} mono />
              <DetailRow label="Country" value={org.country} />
            </div>
          </div>

          <div className="glass panel">
            <div className="panel-accent" style={{ background: "linear-gradient(90deg,#D97706,#FBBF24)" }} />
            <div className="panel-head">
              <div className="panel-icon icon-amber">
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><rect x="3" y="6" width="18" height="13" rx="2" stroke="currentColor" strokeWidth="1.8" /><path d="M3 10h18" stroke="currentColor" strokeWidth="1.8" /></svg>
              </div>
              <div>
                <p className="panel-title">Billing &amp; compliance</p>
                <p className="panel-sub">Defaults used across invoices and subscriptions</p>
              </div>
            </div>
            <div className="rows">
              <DetailRow label="Currency" value={currency} mono />
              <DetailRow label="Timezone" value={timezoneLabel(org.timezone || "UTC")} />
              <DetailRow label="Fiscal Year" value={org.fiscal_year_start || org.fiscal_year_end
                ? `${formatMonthDay(org.fiscal_year_start) || "—"} – ${formatMonthDay(org.fiscal_year_end) || "—"}` : null} />
              <DetailRow label={org.tax_no_from_registration ? "Tax ID (from registration)" : "Tax ID"} mono
                value={org.tax_no || (org.tax_registration_waiting ? "Waiting for the registration to be approved" : org.tax_no)} />
              <DetailRow label="Registration Number" value={org.registration_number} mono />
              <DetailRow label="Support Access Approval">
                <span
                  className={`yesno ${supportApproval ? "on" : "off"}`}
                  title={supportApproval
                    ? "Zoiko support needs approval from your organization admins before it can access your data."
                    : "Zoiko platform approval alone is enough for support access."}
                >
                  {supportApproval && <ShieldCheck size={12} />}
                  {supportApproval ? "Your approval required" : "Platform approval only"}
                </span>
              </DetailRow>
            </div>
          </div>
        </div>

        {/* ── STRIPE PAYMENTS ── */}
        <div className="glass stripe-panel rise" style={{ animationDelay: ".3s" }}>
          <div className="panel-accent" style={{ background: "linear-gradient(90deg,#4F46E5,#818CF8)" }} />
          <div className="stripe-panel-head">
            <div className="panel-icon icon-indigo">
              <svg width="16" height="16" viewBox="0 0 24 24" fill="none"><rect x="2" y="5" width="20" height="14" rx="2" stroke="currentColor" strokeWidth="1.8" /><circle cx="8" cy="12" r="1.4" fill="currentColor" /><circle cx="12" cy="12" r="1.4" fill="currentColor" /><circle cx="16" cy="12" r="1.4" fill="currentColor" /></svg>
            </div>
            <div className="stripe-panel-title-wrap">
              <p className="panel-title">Stripe Payments</p>
              <p className="panel-sub">Connect your Stripe account to accept online invoice payments</p>
            </div>
            <div className="stripe-panel-actions">
              {stripe?.connected ? (
                <>
                  <button className="btn btn-ghost btn-sm" onClick={refreshStripeStatus} disabled={stripeBusy === "sync"}>
                    {stripeBusy === "sync" ? "Syncing..." : "Refresh Status"}
                  </button>
                  <button className="btn btn-danger btn-sm" onClick={handleDisconnectStripe} disabled={stripeBusy === "disconnect"}>
                    {stripeBusy === "disconnect" ? "Disconnecting..." : "Disconnect"}
                  </button>
                </>
              ) : (
                <button
                  className="btn btn-primary btn-sm"
                  onClick={handleConnectStripe}
                  disabled={stripe?.connect_configured === false || stripeBusy === "connect" || stripeBusy === "callback"}
                  title={stripe?.connect_configured === false ? "Online payments haven't been enabled for this platform yet — contact Zoiko support." : undefined}
                >
                  {stripeBusy === "connect" || stripeBusy === "callback" ? "Connecting..." : "Connect Stripe"}
                </button>
              )}
            </div>
          </div>

          <div className="stripe-panel-body">
            {stripeError && (
              <div className="stripe-inline-error" role="alert">
                <AlertTriangle className="stripe-inline-error-icon" size={16} />
                <span className="stripe-inline-error-text">{stripeError}</span>
                <button
                  type="button"
                  className="stripe-inline-error-dismiss"
                  onClick={() => setStripeError(null)}
                  aria-label="Dismiss error"
                >
                  <X size={14} />
                </button>
              </div>
            )}

            {stripeLoading && !stripe ? (
              <div className="stripe-loading" role="status">Loading Stripe connection status…</div>
            ) : (
              <>
                <div className="stripe-status-summary">
                  <StripeStatusPill status={stripe?.status} />
                  {stripe?.environment && (
                    <span className={`env-tag ${stripe.environment === "live" ? "env-tag--live" : ""}`}>
                      {stripe.environment === "live" ? "Live" : "Test"} mode
                    </span>
                  )}
                  {stripe?.connected && (
                    <span className="stripe-ready-badge">
                      <CheckCircle size={12} /> Ready for payments
                    </span>
                  )}
                </div>

                <div className="rows">
                  <DetailRow label="Account ID" value={stripe?.connected_account_id || "—"} mono faint={Boolean(stripe?.connected_account_id)} />
                  <DetailRow label="Country" value={stripe?.country || "—"} mono={Boolean(stripe?.country)} />
                  <DetailRow label="Default Currency" value={stripe?.default_currency || "—"} mono={Boolean(stripe?.default_currency)} />
                  <DetailRow label="Charges"><span className={`yesno ${stripe?.charges_enabled ? "on" : "off"}`}>{stripe?.charges_enabled ? "Enabled" : "Disabled"}</span></DetailRow>
                  <DetailRow label="Payouts"><span className={`yesno ${stripe?.payouts_enabled ? "on" : "off"}`}>{stripe?.payouts_enabled ? "Enabled" : "Disabled"}</span></DetailRow>
                  {stripe?.connected_at && (
                    <DetailRow label="Connected At" value={formatDisplayDate(stripe.connected_at)} mono />
                  )}
                </div>

                {!stripe?.connected && (
                  <div className="stripe-hint">
                    {stripe?.connect_configured === false
                      ? "Stripe Connect isn't available on this platform yet. Please contact Zoiko support to enable online card payments."
                      : stripe?.status === "pending_onboarding" || !stripe?.status
                      ? "Connect your Stripe account to start accepting card payments on invoices."
                      : "Complete the remaining Stripe requirements to activate online payments."}
                  </div>
                )}

                {(stripe?.requirements_currently_due?.length > 0 || stripe?.disabled_reason) && (
                  <div className="stripe-warning">
                    <p className="stripe-warning-title">Action needed</p>
                    {stripe?.disabled_reason && <p className="stripe-warning-item">Reason: {stripe.disabled_reason}</p>}
                    {stripe?.requirements_currently_due?.length > 0 && (
                      <p className="stripe-warning-item">Requirements due: {stripe.requirements_currently_due.join(", ")}</p>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        </div>

        {/* ── EMAIL DELIVERY STATUS ── */}
        <div className="rise" style={{ animationDelay: ".35s" }}>
          <EmailDeliveryStatusCard />
        </div>

      </div>

      {toast.msg && (
        <div className={`toast ${toast.type === "success" ? "toast-success" : "toast-danger"}`} role={toast.type === "success" ? "status" : "alert"}>
          {toast.type === "success" ? <CheckCircle className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
          {toast.msg}
          <button aria-label="Dismiss notification" onClick={() => setToast({ msg: null, type: "success" })}><X className="w-3.5 h-3.5" /></button>
        </div>
      )}

      {/* In <body>, not in the page: .org-dash isolates its stacking context, so
          a dialog inside it always sat under the fixed top bar (BUG-34). */}
      {showEdit && createPortal(
        <div className="org-dash org-dash-portal">
        <div className="modal-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) requestClose(); }}>
          <form className="glass modal" role="dialog" aria-modal="true" aria-labelledby="org-edit-title" aria-describedby="org-edit-sub" onSubmit={handleSave} noValidate>
            <div className="modal-head">
              <div>
                <h2 className="modal-title" id="org-edit-title">Edit Organization</h2>
                <p className="modal-sub" id="org-edit-sub">Fields marked * are required. Changes apply once you save.</p>
              </div>
              <button type="button" className="modal-close" aria-label="Close" onClick={requestClose} disabled={saving}><X className="w-4 h-4" /></button>
            </div>
            <div className="modal-body">
              {confirmDiscard && (
                <div className="discard-bar" role="alertdialog" aria-label="Discard unsaved changes">
                  <span>You have unsaved changes. Discard them?</span>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirmDiscard(false)}>Keep editing</button>
                  <button type="button" className="btn btn-danger btn-sm" onClick={closeEdit}>Discard</button>
                </div>
              )}
              {saveError && <div className="form-alert" role="alert">{saveError}</div>}
              <div className="form-readonly" aria-label="Read-only organization details">
                <span>Code <b>{org.code || "—"}</b></span>
                <span>Status <b>{org.status || "—"}</b></span>
                <span>Registered <b>{regDate}</b></span>
                <span>Set by Zoiko — not editable</span>
              </div>

              <section className="form-section" aria-labelledby="org-sec-identity">
                <h3 className="form-section-title" id="org-sec-identity">Identity</h3>
                <div className="form-grid">
                  <EditField id="org-edit-name" label="Organization Name" value={editForm.name} onChange={setField("name")} error={formErrors.name || nameProblems.name} maxLength={200} required autoFocus autoComplete="organization" />
                  <EditField id="org-edit-legal_name" label="Legal Name" value={editForm.legal_name} onChange={setField("legal_name")} error={formErrors.legal_name || nameProblems.legal_name} maxLength={255} />
                </div>
                <IndustryField value={editForm.industry} onChange={setField("industry")} custom={industryCustom} setCustom={setIndustryCustom} />
              </section>

              <section className="form-section" aria-labelledby="org-sec-contact">
                <h3 className="form-section-title" id="org-sec-contact">Contact</h3>
                <div className="form-grid-3">
                  <EditField id="org-edit-email" label="Email" type="email" value={editForm.email} onChange={setField("email")} onBlur={checkEmailField} error={formErrors.email} autoComplete="email" />
                  <EditField id="org-edit-phone" label="Phone" type="tel" value={editForm.phone} onChange={setField("phone")} error={formErrors.phone} autoComplete="tel" placeholder="e.g. +1 555 010 0000" maxLength={30} />
                  <EditField id="org-edit-website" label="Website" type="url" value={editForm.website} onChange={setField("website")} error={formErrors.website} maxLength={500} placeholder="e.g. https://example.com" />
                </div>
              </section>

              <section className="form-section" aria-labelledby="org-sec-address">
                <h3 className="form-section-title" id="org-sec-address">Address</h3>
                <EditField id="org-edit-address" label="Street Address" value={editForm.address} onChange={setField("address")} textarea autoComplete="off" />
                <div className="form-grid">
                  <SelectField id="org-edit-country" label="Country" value={editForm.country} onChange={setCountry}
                    options={COUNTRIES.map((c) => ({ value: c, label: c }))} placeholder="Select a country…"
                    error={formErrors.country} note={countryNote} />
                  {statesFor(editForm.country).length ? (
                    <SelectField id="org-edit-state" label="State / Region" value={editForm.state} onChange={setField("state")}
                      options={statesFor(editForm.country).map((st) => ({ value: st, label: st }))} placeholder="Select a state / region…"
                      error={formErrors.state} />
                  ) : (
                    <EditField id="org-edit-state" label="State / Region" value={editForm.state} onChange={setField("state")} error={formErrors.state} maxLength={100} autoComplete="off"
                      hint={editForm.country ? undefined : "Choose a country to pick from its states."} />
                  )}
                  <EditField id="org-edit-city" label="City" value={editForm.city} onChange={setField("city")} error={formErrors.city} maxLength={100} autoComplete="off" />
                  <EditField id="org-edit-postal_code" label="Postal Code" value={editForm.postal_code} onChange={setField("postal_code")} postcodeOf={countryCodeOf(editForm.country)}
                    warn={postcodeWarning(editForm.postal_code, countryCodeOf(editForm.country))} error={formErrors.postal_code} maxLength={20} mono autoComplete="off" />
                </div>
              </section>

              <section className="form-section" aria-labelledby="org-sec-billing">
                <h3 className="form-section-title" id="org-sec-billing">Billing &amp; compliance</h3>
                <div className="form-grid">
                  <SelectField id="org-edit-currency" label="Currency" value={(editForm.currency || "").toUpperCase()} onChange={setField("currency")}
                    options={currencyOptions()} placeholder="Select a currency…" error={formErrors.currency}
                    hint={org.currency && (editForm.currency || "").toUpperCase() !== org.currency
                      ? "Changing the currency also updates your billing configuration. Existing invoices keep their currency."
                      : "Default for new invoices, quotes and subscriptions."} />
                  {(() => {
                    const tz = timezoneGroups(editForm.country, editForm.timezone);
                    return (
                      <SelectField id="org-edit-timezone" label="Timezone" value={editForm.timezone} onChange={setField("timezone")}
                        placeholder="Select a timezone…"
                        groups={[
                          { label: editForm.country ? `Suggested for ${editForm.country}` : "Suggested", options: tz.suggested.map((z) => ({ value: z, label: timezoneLabel(z) })) },
                          { label: "All timezones", options: tz.all.map((z) => ({ value: z, label: timezoneLabel(z) })) },
                        ]} />
                    );
                  })()}
                  <FiscalDateField id="org-edit-fiscal_year_start" label="Fiscal Year Start" value={editForm.fiscal_year_start}
                    onChange={setFiscalStart} presets={FISCAL_START_PRESETS} error={formErrors.fiscal_year_start}
                    hint="Fiscal Year End follows automatically." />
                  <FiscalDateField id="org-edit-fiscal_year_end" label="Fiscal Year End" value={editForm.fiscal_year_end}
                    onChange={setField("fiscal_year_end")}
                    presets={(() => {
                      const exp = expectedFiscalYearEnd(editForm.fiscal_year_start);
                      return exp && !FISCAL_END_PRESETS.some((p) => p.value === exp)
                        ? [{ value: exp, label: formatMonthDay(exp) }, ...FISCAL_END_PRESETS] : FISCAL_END_PRESETS;
                    })()}
                    error={formErrors.fiscal_year_end} warn={fiscalEndWarning} />
                  {org?.tax_no_from_registration ? (
                    <EditField id="org-edit-tax_no" label="Tax ID" value={org.tax_no} readOnly mono hint="From registration. To change it, record a new registration in Tax governance." />
                  ) : <EditField id="org-edit-tax_no" label="Tax ID" value={editForm.tax_no} onChange={setField("tax_no")} maxLength={50} mono
                    placeholder={org?.tax_no ? `${org.tax_no} (leave blank to keep)` : undefined} autoComplete="off" />}
                  <EditField id="org-edit-registration_number" label="Registration Number" value={editForm.registration_number} onChange={setField("registration_number")} maxLength={100} mono />
                </div>
              </section>

              <section className="form-section" aria-labelledby="org-sec-security">
                <h3 className="form-section-title" id="org-sec-security">Security</h3>
                <label className="switch-row" htmlFor="org-edit-support-approval">
                  <input
                    id="org-edit-support-approval"
                    type="checkbox"
                    checked={Boolean(editForm.require_tenant_approval_for_support_access)}
                    onChange={(e) => setField("require_tenant_approval_for_support_access")(e.target.checked)}
                  />
                  <span className="switch" aria-hidden="true" />
                  <span>
                    <span className="switch-title" style={{ display: "block" }}>Require our approval for Zoiko support access</span>
                    <span className="switch-desc" style={{ display: "block" }}>When on, Zoiko support can only access your organization's data after one of your organization admins approves the request.</span>
                  </span>
                </label>
              </section>
            </div>
            <div className="modal-foot">
              {dirty && <span className="dirty-dot">{Object.keys(pendingChanges).length} unsaved change{Object.keys(pendingChanges).length === 1 ? "" : "s"}</span>}
              <button type="button" className="btn btn-ghost" onClick={closeEdit} disabled={saving}>Cancel</button>
              <button type="submit" className="btn btn-primary" disabled={saving || !dirty} aria-busy={saving}
                title={!dirty ? "Make a change to save" : undefined}>
                {saving ? "Saving..." : "Save Changes"}
              </button>
            </div>
          </form>
        </div>
        </div>,
        document.body
      )}
    </div>
  );
}
