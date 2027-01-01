import React, { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useSearchParams } from "react-router-dom";
import { publicInvoiceApi } from "../service/billingService";
import VatInvoiceDocument from "./VatInvoiceDocument";
import { formatDisplayCurrency, formatDisplayDate, deductionSign } from "../utils/billing-helpers";

// After a successful Stripe Checkout redirect, the webhook (not this page) is
// the source of truth for money movement. We poll the public invoice a few
// times in case the browser redirect wins the race against webhook delivery,
// so the customer sees a real "confirmed" state instead of a stale "unpaid"
// one flashing right after they paid. Mirrors PaymentSuccessPage's approach.
const POLL_INTERVAL_MS = 2000;
const MAX_POLLS = 6;

/* ─── helpers ─────────────────────────────────────────────────────────────── */
function fmtCcy(v, currency) {
  return formatDisplayCurrency(v, "—", currency);
}
function fmtDate(d) {
  return formatDisplayDate(d);
}
function classNames(...cls) {
  return cls.filter(Boolean).join(" ");
}

/* ─── status colour map ───────────────────────────────────────────────────── */
const STATUS_MAP = {
  draft:          { label: "Draft",           bg: "bg-slate-100",  text: "text-slate-600",  dot: "bg-slate-400"  },
  sent:           { label: "Sent",             bg: "bg-blue-100",   text: "text-blue-700",   dot: "bg-blue-500"   },
  paid:           { label: "Paid",             bg: "bg-emerald-100",text: "text-emerald-700",dot: "bg-emerald-500"},
  overdue:        { label: "Overdue",          bg: "bg-red-100",    text: "text-red-700",    dot: "bg-red-500"    },
  partially_paid: { label: "Partially Paid",   bg: "bg-amber-100",  text: "text-amber-700",  dot: "bg-amber-500"  },
  cancelled:      { label: "Cancelled",        bg: "bg-slate-100",  text: "text-slate-500",  dot: "bg-slate-300"  },
  refunded:       { label: "Refunded",         bg: "bg-pink-100",   text: "text-pink-700",   dot: "bg-pink-500"   },
  written_off:    { label: "Written Off",      bg: "bg-slate-100",  text: "text-slate-500",  dot: "bg-slate-300"  },
};

/* ─── sub-components ─────────────────────────────────────────────────────── */

function Spinner() {
  return (
    <div className="pub-spinner-wrap">
      <div className="pub-spinner" />
    </div>
  );
}

function StatusBadge({ status }) {
  const s = (status || "").toLowerCase();
  const cfg = STATUS_MAP[s] || { label: s || "Unknown", bg: "bg-gray-100", text: "text-gray-600", dot: "bg-gray-400" };
  return (
    <span className={`pub-badge ${cfg.bg} ${cfg.text}`}>
      <span className={`pub-badge-dot ${cfg.dot}`} />
      {cfg.label}
    </span>
  );
}

function SectionCard({ title, icon, children, accent }) {
  return (
    <div className={classNames("pub-card", accent && "pub-card--accent")}>
      {title && (
        <div className="pub-card-header">
          {icon && <span className="pub-card-icon">{icon}</span>}
          <h2 className="pub-card-title">{title}</h2>
        </div>
      )}
      {children}
    </div>
  );
}

function InfoRow({ label, value, mono }) {
  return (
    <div className="pub-info-row">
      <span className="pub-info-label">{label}</span>
      <span className={classNames("pub-info-value", mono && "pub-mono")}>{value || "—"}</span>
    </div>
  );
}

/* Progress bar for paid vs outstanding */
function PaymentProgress({ paid, total }) {
  const pct = total > 0 ? Math.min(100, (paid / total) * 100) : 0;
  return (
    <div className="pub-progress-wrap">
      <div className="pub-progress-bar">
        <div className="pub-progress-fill" style={{ width: `${pct}%` }} />
      </div>
      <div className="pub-progress-labels">
        <span className="pub-progress-paid">{pct.toFixed(0)}% paid</span>
        <span className="pub-progress-remaining">{(100 - pct).toFixed(0)}% remaining</span>
      </div>
    </div>
  );
}

/* ─── main page ──────────────────────────────────────────────────────────── */
function isInvoiceSettled(data) {
  const status = (data?.status || "").toLowerCase();
  if (status === "paid") return true;
  const raw = String(data?.balance_due ?? data?.amount_due ?? "0").replace(/,/g, "").trim();
  const bal = parseFloat(raw);
  return !isNaN(bal) && bal <= 0.005;
}

// Why online payment is unavailable (payment.stripe.reason from the public
// invoice payload). Customer-facing, so it says what is true without
// exposing the merchant's account details.
const UNAVAILABLE_MESSAGES = {
  platform_key_missing: "Online card payment isn't available for this invoice.",
  not_connected: "The sender hasn't set up online card payments yet.",
  onboarding_incomplete: "The sender's online payment setup isn't finished yet, so card payment isn't available right now.",
  charges_disabled: "Online card payment is temporarily unavailable for this sender.",
  default: "Online card payment isn't available for this invoice.",
};

// Offline methods the merchant accepts (payment.gateways).
const OFFLINE_METHOD_LABELS = {
  bank_transfer: "Bank transfer",
  upi: "UPI",
  cash: "Cash",
  offline: "Cheque or other offline payment",
};

export default function PublicInvoicePage() {
  const { id: rawId } = useParams();
  const [searchParams] = useSearchParams();
  const paidParam      = searchParams.get("paid") === "true";
  const cancelledParam = searchParams.get("cancelled") === "true";

  const [loading, setLoading]   = useState(true);
  const [error, setError]       = useState(null);
  const [invoice, setInvoice]   = useState(null);
  const [items, setItems]       = useState([]);
  const [company, setCompany]   = useState(null);
  const [payment, setPayment]   = useState(null);
  const [checkoutLoading, setCheckoutLoading] = useState(false);
  const [checkoutError, setCheckoutError]     = useState(null);

  // Only relevant right after a Stripe Checkout redirect (?paid=true): true
  // while we're still polling for the webhook to land, so we can show a
  // "Confirming your payment..." state instead of a stale "unpaid" invoice.
  const [confirmingPayment, setConfirmingPayment] = useState(paidParam);
  const [dismissedCancelled, setDismissedCancelled] = useState(false);
  const pollCountRef = useRef(0);

  const handleCheckout = useCallback(async () => {
    setCheckoutError(null);
    setCheckoutLoading(true);
    try {
      const result = await publicInvoiceApi.createCheckout(rawId);
      if (result?.checkout_url) {
        window.location.href = result.checkout_url;
        return;
      } else if (result?.configured === false) {
        setCheckoutError(result.message || "Online payments are not enabled yet. Please contact the sender.");
      }
    } catch (err) {
      setCheckoutError(err?.detail || err?.message || "Unable to initiate checkout. Please try again later.");
    } finally {
      setCheckoutLoading(false);
    }
  }, [rawId]);

  const loadInvoice = useCallback(async ({ silent = false } = {}) => {
    if (!rawId) {
      setError("Invalid invoice link. Please check the URL and try again.");
      setLoading(false);
      return;
    }
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const token = rawId;
      const data = await publicInvoiceApi.getView(token);
      setInvoice(data);
      setItems(Array.isArray(data.items) ? data.items : []);
      setCompany(data.company || null);
      setPayment(data.payment || null);

      if (paidParam) {
        if (isInvoiceSettled(data)) {
          setConfirmingPayment(false);
        } else {
          pollCountRef.current += 1;
          if (pollCountRef.current < MAX_POLLS) {
            setTimeout(() => loadInvoice({ silent: true }), POLL_INTERVAL_MS);
          } else {
            // Gave it a fair chance — stop the spinner and fall back to the
            // normal invoice view with a "still processing" note; the
            // webhook remains the source of truth and will settle this
            // shortly even if we stop polling here.
            setConfirmingPayment(false);
          }
        }
      }
    } catch (err) {
      if (!silent) {
        setError(err?.detail || err?.message || "Unable to load invoice. The link may have expired or is invalid.");
      }
    } finally {
      if (!silent) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rawId, paidParam]);

  useEffect(() => { loadInvoice(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  /* derived values — public API returns amounts as formatted strings */
  const parseMoney = (v) => {
    if (v == null) return 0;
    if (typeof v === "number") return v;
    const s = String(v).replace(/,/g, "").trim();
    const n = parseFloat(s);
    return isNaN(n) ? 0 : n;
  };
  const customer = invoice?.customer || {};
  const currency     = invoice?.currency;
  // Tax tab: the org's tax label ("GST"), whether tax is shown, seller registration, watermark.
  const taxLabel = invoice?.display?.tax_label || "Tax";
  // UK Part A: a UK VAT invoice always shows its VAT rate, net amount and VAT, whatever the display switches say.
  // An Australian tax invoice uses the same table with its own words (GST, ABN).
  const auGst = invoice?.tax_layout === "AU";
  const ukVat = invoice?.uk_vat_layout === true || auGst;
  const taxWord = (auGst && invoice.tax_word) || "VAT";
  const hideTaxColumn = !ukVat && invoice?.display?.hide_tax_column === true;
  const compact = invoice?.display?.template === "compact";   // Compact template: no Type column
  const watermarkText = invoice?.display?.watermark
    || (invoice?.status === "draft" ? "DRAFT" : invoice?.status === "paid" ? "PAID" : ["cancelled", "void"].includes(invoice?.status) ? "VOID" : "");
  const status       = (invoice?.status || "").toLowerCase();
  const isCancelled  = ["cancelled", "void", "written_off"].includes(status);
  const invoiceTotal = parseMoney(invoice?.total_amount ?? invoice?.amount ?? 0);
  const balanceDue   = parseMoney(invoice?.balance_due ?? invoice?.amount_due ?? invoiceTotal);
  const paidAmount   = Math.max(0, invoiceTotal - balanceDue);
  const isOverdue    = status === "overdue";
  // Once we've returned from a successful Stripe Checkout redirect, treat a
  // near-zero balance as paid even a beat before the webhook flips the
  // invoice's own status — the polling above already gave the webhook a
  // window to land, so this just avoids one last stale render.
  const isPaid       = status === "paid" || (paidParam && !confirmingPayment && balanceDue <= 0.005);
  const stillConfirmingNote = paidParam && !confirmingPayment && !isPaid;
  // Nothing left to pay: marked paid, or paid in full (not a cancelled/void one).
  const settled      = isPaid || (balanceDue <= 0.005 && paidAmount > 0.005 && !isCancelled);
  const canPay       = payment?.payable === true && !isPaid && !isCancelled && balanceDue > 0.005;
  // The public view reports whether card payments are set up; don't offer a
  // Pay button that can only fail.
  const onlinePayAvailable = payment?.stripe?.configured === true;
  const unavailableMessage = UNAVAILABLE_MESSAGES[payment?.stripe?.reason] || UNAVAILABLE_MESSAGES.default;
  const offlineOptions = (payment?.gateways || []).filter((g) => OFFLINE_METHOD_LABELS[g]);

  /* ── loading ── */
  if (loading) return (
    <div className="pub-root">
      <Spinner />
    </div>
  );

  /* ── error ── */
  if (error) return (
    <div className="pub-root">
      <div className="pub-error-card">
        <span className="pub-error-icon">⚠️</span>
        <h1 className="pub-error-title">Invoice Unavailable</h1>
        <p className="pub-error-msg">{error}</p>
        <p className="pub-error-help">
          If you believe this is a mistake, please contact the sender directly.
        </p>
      </div>
    </div>
  );

  /* ── confirming payment (just returned from Stripe Checkout) ── */
  if (confirmingPayment) return (
    <div className="pub-root">
      <div className="pub-confirm-card">
        <div className="pub-spinner pub-confirm-spinner" />
        <h1 className="pub-confirm-title">Confirming Your Payment…</h1>
        <p className="pub-confirm-msg">
          This usually takes just a few seconds while we confirm with Stripe. Please don't close this page.
        </p>
      </div>
    </div>
  );

  return (
    <div className="pub-root">
      {/* ─── top strip ─── */}
      <div className="pub-top-strip">
        <div className="pub-brand">
          <img className="pub-brand-logo" src="/zoiko-billing-logo-sm.png" alt="Zoiko Billing" width="132" height="46" />
        </div>
        <div className="pub-top-strip-right">
          <StatusBadge status={invoice.status} />
          {isOverdue && (
            <span className="pub-overdue-chip">⚠ Overdue</span>
          )}
        </div>
      </div>

      <div className="pub-content">

        {/* ─── stripe redirect notices ─── */}
        {stillConfirmingNote && (
          <div className="pub-notice pub-notice--info">
            <span className="pub-notice-icon">⏳</span>
            <div>
              <p className="pub-notice-title">Still confirming your payment</p>
              <p className="pub-notice-msg">
                This can occasionally take a minute. Refresh this page shortly, or check your email for a confirmation.
              </p>
            </div>
          </div>
        )}
        {cancelledParam && !dismissedCancelled && !isPaid && (
          <div className="pub-notice pub-notice--warn">
            <span className="pub-notice-icon">⚠</span>
            <div>
              <p className="pub-notice-title">Payment cancelled</p>
              <p className="pub-notice-msg">You cancelled the checkout before completing payment. No charge was made — you can try again below.</p>
            </div>
            <button type="button" className="pub-notice-dismiss" onClick={() => setDismissedCancelled(true)} aria-label="Dismiss">✕</button>
          </div>
        )}

        {/* Watermark: the Invoicing setting, else DRAFT / PAID / VOID by status. */}
        {watermarkText && <div className="pub-watermark" data-testid="invoice-watermark" aria-hidden="true">{watermarkText}</div>}

        {/* Item 397: a UK VAT or Australian GST invoice in the new design. Older invoices keep the page below. */}
        {invoice.vat_invoice ? <VatInvoiceDocument doc={invoice.vat_invoice} logoUrl={company?.logo_url} /> : (<>

        {/* ─── invoice hero ─── */}
        <div className="pub-hero">
          <div className="pub-hero-left">
            <p className="pub-hero-eyebrow">{auGst ? (invoice.document_title || "Invoice") : invoice.document_title || (taxLabel === "Tax" ? "Tax Invoice" : `${taxLabel} Invoice`)}</p>
            <h1 className="pub-hero-number">{invoice.invoice_number || "Invoice"}</h1>
            <p className="pub-hero-customer">
              {customer.name || "Customer"}
            </p>
            {customer.email && (
              <p className="pub-hero-email">{customer.email}</p>
            )}
            {auGst ? (
              <p className="pub-hero-email" data-testid="seller-tax-number">{invoice.seller_tax_number}</p>
            ) : ukVat && invoice.seller_vat_number ? (
              <p className="pub-hero-email" data-testid="seller-vat-number">VAT No. {invoice.seller_vat_number}</p>
            ) : invoice.seller_registration && (
              <p className="pub-hero-email" data-testid="seller-registration">{invoice.seller_registration}</p>
            )}
          </div>
          <div className="pub-hero-right">
            {/* BUG-11: once nothing is owed, the card leads with what was
                paid, not "Amount Due 0.00". */}
            {settled ? (
              <div className="pub-amount-card" data-testid="amount-card">
                <p className="pub-amount-label">Total Paid</p>
                <p className="pub-amount-value pub-amount-value--paid">{fmtCcy(paidAmount || invoiceTotal, currency)}</p>
                <p className="pub-amount-currency">{currency}</p>
                <p className="pub-amount-due">{invoice.paid_at ? `Paid on ${fmtDate(invoice.paid_at)}` : "Paid in full"}</p>
              </div>
            ) : (
              <div className="pub-amount-card" data-testid="amount-card">
                <p className="pub-amount-label">Amount Due</p>
                <p className={classNames("pub-amount-value", isOverdue && "pub-amount-value--overdue")}>
                  {fmtCcy(balanceDue, currency)}
                </p>
                <p className="pub-amount-currency">{currency}</p>
                {invoice.due_date && (
                  <p className={classNames("pub-amount-due", isOverdue && "pub-amount-due--overdue")}>
                    Due {fmtDate(invoice.due_date)}
                  </p>
                )}
              </div>
            )}
          </div>
        </div>

        {/* ─── payment progress (if any paid) ─── */}
        {paidAmount > 0 && (
          <SectionCard>
            <div className="pub-progress-section">
              <div className="pub-progress-amounts">
                <div className="pub-progress-amt">
                  <span className="pub-progress-amt-label">Paid</span>
                  <span className="pub-progress-amt-val pub-progress-amt-val--paid">{fmtCcy(paidAmount, currency)}</span>
                </div>
                <div className="pub-progress-amt">
                  <span className="pub-progress-amt-label">Remaining</span>
                  <span className="pub-progress-amt-val">{fmtCcy(balanceDue, currency)}</span>
                </div>
                <div className="pub-progress-amt">
                  <span className="pub-progress-amt-label">Total</span>
                  <span className="pub-progress-amt-val">{fmtCcy(invoiceTotal, currency)}</span>
                </div>
              </div>
              <PaymentProgress paid={paidAmount} total={invoiceTotal} />
            </div>
          </SectionCard>
        )}

        <div className="pub-grid">

          {/* ─── invoice details ─── */}
          <SectionCard title="Invoice Details" icon="📋">
            <div className="pub-details-grid">
              <InfoRow label="Invoice #"       value={invoice.invoice_number || "Invoice"} mono />
              <InfoRow label="Issue Date"      value={fmtDate(invoice.issue_date || invoice.created_at)} />
              {ukVat && invoice.tax_point && (
                <InfoRow label="Tax point (time of supply)" value={invoice.tax_point} />
              )}
              <InfoRow label="Due Date"        value={fmtDate(invoice.due_date)} />
              <InfoRow label="Payment Terms"   value={invoice.payment_terms?.replace(/_/g, " ") || "—"} />
              {invoice.po_number && <InfoRow label="PO Number" value={invoice.po_number} mono />}
              <InfoRow label="Currency"        value={currency} />
            </div>
          </SectionCard>

          {/* ─── billing address ─── */}
          <SectionCard title="Billed To" icon="📍">
            <div className="pub-billing-block">
              <p className="pub-billing-name">
                {customer.name || "—"}
              </p>
              {customer.email && (
                <p className="pub-billing-detail">✉ {customer.email}</p>
              )}
              {(customer.phone || customer.mobile) && (
                <p className="pub-billing-detail">📞 {customer.phone || customer.mobile}</p>
              )}
              {customer.billing_address && (
                <p className="pub-billing-addr">{customer.billing_address}</p>
              )}
              {customer.shipping_address && customer.shipping_address !== customer.billing_address && (
                <p className="pub-billing-addr"><strong>Ship to:</strong> {customer.shipping_address}</p>
              )}
              {auGst && (invoice.buyer_tax_lines || []).map((line) => <p key={line} className="pub-billing-tax">{line}</p>)}
              {!auGst && customer.gst_number && (
                <p className="pub-billing-tax">GST: {customer.gst_number}</p>
              )}
              {!auGst && customer.vat_number && (
                <p className="pub-billing-tax">VAT: {customer.vat_number}</p>
              )}
              {customer.pan && (
                <p className="pub-billing-tax">PAN: {customer.pan}</p>
              )}
            </div>
          </SectionCard>

          <SectionCard title="From" icon="🏢">
            <div className="pub-billing-block">
              {company?.logo_url && (
                <img src={company.logo_url} alt={company.name ? `${company.name} logo` : "Seller logo"} data-testid="seller-logo"
                  onError={(e) => { e.currentTarget.style.display = "none"; }}
                  style={{ display: "block", maxWidth: 160, maxHeight: 56, objectFit: "contain", background: "#fff", marginBottom: 8 }} />
              )}
              <p className="pub-billing-name">{company?.name || "Invoice issuer"}</p>
              {company?.billing_address && <p className="pub-billing-addr">{company.billing_address}</p>}
              {company?.support_email && (
                <a className="pub-billing-detail" href={`mailto:${company.support_email}`}>{company.support_email}</a>
              )}
              {company?.website && <p className="pub-billing-detail">{company.website}</p>}
            </div>
          </SectionCard>
        </div>

        {/* ─── products & services table ─── */}
        <SectionCard title="Products & Services" icon="📦">
          {items.length === 0 ? (
            <p className="pub-empty-items">No line items found for this invoice.</p>
          ) : (
            <>
              <div className="pub-table-wrap">
                <table className="pub-table">
                  <thead>
                    <tr>
                      <th className="pub-th pub-th--left">#</th>
                      <th className="pub-th pub-th--left">Description</th>
                      {!compact && <th className="pub-th pub-th--left">Type</th>}
                      <th className="pub-th pub-th--right">Qty</th>
                      <th className="pub-th pub-th--right">Unit Price</th>
                      <th className="pub-th pub-th--right">Discount</th>
                      {!hideTaxColumn && <th className="pub-th pub-th--right">{ukVat ? `${taxWord} rate` : taxLabel}</th>}
                      {ukVat && <th className="pub-th pub-th--right">Net amount</th>}
                      {ukVat && <th className="pub-th pub-th--right">{taxWord}</th>}
                      <th className="pub-th pub-th--right">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((item, i) => {
                      const lineTotal = parseMoney(item.total_amount ?? item.total ?? (parseMoney(item.quantity || 0) * parseMoney(item.unit_price || 0)));
                      const discAmt   = parseMoney(item.unit_price || 0) * parseMoney(item.quantity || 0) * parseMoney(item.discount_percentage || 0) / 100;
                      return (
                        <tr key={item.id || item.line_number || i} className="pub-tr">
                          <td className="pub-td pub-td--muted">{item.line_number || i + 1}</td>
                          <td className="pub-td">
                            <p className="pub-item-name">{item.description || "Item"}</p>
                          </td>
                          {!compact && <td className="pub-td pub-td--type">
                            <span className="pub-type-badge">{item.item_type || "product"}</span>
                          </td>}
                          <td className="pub-td pub-td--right pub-mono">{parseMoney(item.quantity || 0).toFixed(2)}</td>
                          <td className="pub-td pub-td--right pub-mono">{fmtCcy(parseMoney(item.unit_price), currency)}</td>
                          <td className="pub-td pub-td--right">
                            {parseMoney(item.discount_percentage || 0) > 0 ? (
                              <span className="pub-discount">
                                -{parseMoney(item.discount_percentage).toFixed(1)}%
                                <span className="pub-discount-amt">&nbsp;(-{fmtCcy(discAmt, currency)})</span>
                              </span>
                            ) : (
                              <span className="pub-td--muted">—</span>
                            )}
                          </td>
                          {!hideTaxColumn && <td className="pub-td pub-td--right">
                            {ukVat ? (
                              <span className="pub-tax-pct" data-testid="uk-vat-rate">{item.tax_rate_label}</span>
                            ) : parseMoney(item.tax_percentage || 0) > 0 ? (
                              <span className="pub-tax-pct">{parseMoney(item.tax_percentage).toFixed(1)}%</span>
                            ) : (
                              <span className="pub-td--muted">—</span>
                            )}
                          </td>}
                          {ukVat && <td className="pub-td pub-td--right pub-mono" data-testid="uk-net-amount">
                            {fmtCcy(parseMoney(item.net_amount), currency)}
                          </td>}
                          {ukVat && <td className="pub-td pub-td--right pub-mono">
                            {fmtCcy(parseMoney(item.tax_amount), currency)}
                          </td>}
                          <td className="pub-td pub-td--right pub-td--bold pub-mono">
                            {fmtCcy(lineTotal, currency)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {/* Phones: one card per line instead of an 8-column table swiped
                  sideways (CSS switches at 640px; the table stays for print). */}
              <ul className="pub-item-cards">
                {items.map((item, i) => {
                  const lineTotal = parseMoney(item.total_amount ?? item.total ?? (parseMoney(item.quantity || 0) * parseMoney(item.unit_price || 0)));
                  const discAmt   = parseMoney(item.unit_price || 0) * parseMoney(item.quantity || 0) * parseMoney(item.discount_percentage || 0) / 100;
                  return (
                    <li key={item.id || item.line_number || i} className="pub-item-card">
                      <div className="pub-item-card-head">
                        <p className="pub-item-name"><span className="pub-td--muted">{item.line_number || i + 1}.</span> {item.description || "Item"}</p>
                        <p className="pub-td--bold pub-mono pub-item-card-total">{fmtCcy(lineTotal, currency)}</p>
                      </div>
                      <span className="pub-type-badge">{item.item_type || "product"}</span>
                      <dl className="pub-item-card-grid">
                        <div><dt>Qty</dt><dd className="pub-mono">{parseMoney(item.quantity || 0).toFixed(2)}</dd></div>
                        <div><dt>Unit Price</dt><dd className="pub-mono">{fmtCcy(parseMoney(item.unit_price), currency)}</dd></div>
                        <div><dt>Discount</dt><dd>
                          {parseMoney(item.discount_percentage || 0) > 0 ? (
                            <span className="pub-discount">
                              -{parseMoney(item.discount_percentage).toFixed(1)}%
                              <span className="pub-discount-amt">&nbsp;(-{fmtCcy(discAmt, currency)})</span>
                            </span>
                          ) : (
                            <span className="pub-td--muted">—</span>
                          )}
                        </dd></div>
                        {ukVat && <div><dt>Net amount</dt><dd className="pub-mono">{fmtCcy(parseMoney(item.net_amount), currency)}</dd></div>}
                        {ukVat && <div><dt>{taxWord}</dt><dd className="pub-mono">{fmtCcy(parseMoney(item.tax_amount), currency)}</dd></div>}
                        {!hideTaxColumn && <div><dt>{ukVat ? `${taxWord} rate` : taxLabel}</dt><dd>
                          {ukVat ? (
                            <span className="pub-tax-pct">{item.tax_rate_label}</span>
                          ) : parseMoney(item.tax_percentage || 0) > 0 ? (
                            <span className="pub-tax-pct">{parseMoney(item.tax_percentage).toFixed(1)}%</span>
                          ) : (
                            <span className="pub-td--muted">—</span>
                          )}
                        </dd></div>}
                      </dl>
                    </li>
                  );
                })}
              </ul>
            </>
          )}
        </SectionCard>

        {/* ─── financial summary ─── */}
        <SectionCard title="Financial Summary" icon="📊">
          <div className="pub-fin-grid">
            <div className="pub-fin-col">
              <h3 className="pub-fin-col-title">Charges Breakdown</h3>
              <div className="pub-fin-rows">
                {/* Item 394: without a discount or shipping it is the same figure as "Total excluding VAT" */}
                {(!ukVat || parseMoney(invoice.discount_amount || 0) !== 0 || parseMoney(invoice.shipping_amount || 0) !== 0) && <div className="pub-fin-row">
                  <span>Subtotal</span>
                  <span className="pub-mono">{fmtCcy(parseMoney(invoice.subtotal || 0), currency)}</span>
                </div>}
                {/* Billing Configuration -> Invoicing display switches */}
                {invoice.display?.show_discount !== false && parseMoney(invoice.discount_percentage || 0) > 0 && (
                  <div className="pub-fin-row pub-fin-row--discount">
                    <span>Discount ({invoice.discount_percentage}%)</span>
                    <span className="pub-mono">{deductionSign(parseMoney(invoice.discount_amount || 0))}{fmtCcy(parseMoney(invoice.discount_amount || 0), currency)}</span>
                  </div>
                )}
                {ukVat && (
                  <div className="pub-fin-row" data-testid="uk-total-excluding-vat">
                    <span>Total excluding {taxWord}</span>
                    <span className="pub-mono">{fmtCcy(parseMoney(invoice.total_excluding_tax || 0), currency)}</span>
                  </div>
                )}
                {ukVat ? (
                  <div className="pub-fin-row" data-testid="uk-vat-total">
                    <span>{taxWord}</span>
                    <span className="pub-mono">{fmtCcy(parseMoney(invoice.tax_amount || 0), currency)}</span>
                  </div>
                ) : invoice.display?.show_tax_breakdown !== false && parseMoney(invoice.tax_amount || 0) > 0 && (
                  <div className="pub-fin-row">
                    <span>{taxLabel}</span>
                    <span className="pub-mono">{fmtCcy(parseMoney(invoice.tax_amount), currency)}</span>
                  </div>
                )}
                {(invoice.display ? invoice.display.show_shipping === true : true) && parseMoney(invoice.shipping_amount || 0) > 0 && (
                  <div className="pub-fin-row">
                    <span>Shipping</span>
                    <span className="pub-mono">{fmtCcy(parseMoney(invoice.shipping_amount), currency)}</span>
                  </div>
                )}
                {parseMoney(invoice.round_off || 0) !== 0 && (
                  <div className="pub-fin-row">
                    <span>Round Off</span>
                    <span className="pub-mono">{fmtCcy(parseMoney(invoice.round_off), currency)}</span>
                  </div>
                )}
                <div className="pub-fin-row pub-fin-row--total">
                  <span>Invoice Total</span>
                  <span className="pub-mono">{fmtCcy(invoiceTotal, currency)}</span>
                </div>
                {ukVat && items.length > 0 && items.every((i) => i.price_includes_tax) && (
                  <p className="pub-td--muted" data-testid="prices-include-tax">Prices include {taxWord}</p>
                )}
              </div>
            </div>

            <div className="pub-fin-col">
              <h3 className="pub-fin-col-title">Payment Status</h3>
              <div className="pub-fin-rows">
                <div className="pub-fin-row">
                  <span>Invoice Total</span>
                  <span className="pub-mono">{fmtCcy(invoiceTotal, currency)}</span>
                </div>
                {paidAmount > 0 && (
                  <div className="pub-fin-row pub-fin-row--paid">
                    <span>Already Paid</span>
                    <span className="pub-mono">{deductionSign(paidAmount)}{fmtCcy(paidAmount, currency)}</span>
                  </div>
                )}
                <div className={classNames("pub-fin-row pub-fin-row--due", isOverdue && "pub-fin-row--overdue")}>
                  <span className="pub-fin-row-due-label">Balance Due</span>
                  <span className="pub-mono pub-fin-row-due-val">{fmtCcy(balanceDue, currency)}</span>
                </div>
              </div>

              {invoice.paid_at && (
                <p className="pub-paid-note">✓ Paid on {fmtDate(invoice.paid_at)}</p>
              )}
              {invoice.cancelled_at && (
                <p className="pub-cancelled-note">✕ Cancelled on {fmtDate(invoice.cancelled_at)}</p>
              )}
              {isOverdue && !isPaid && (
                <div className="pub-overdue-banner">
                  <p className="pub-overdue-banner-title">⚠ Payment Overdue</p>
                  <p className="pub-overdue-banner-msg">
                    This invoice was due on {fmtDate(invoice.due_date)}. Please complete payment as soon as possible to avoid further charges.
                  </p>
                </div>
              )}
            </div>
          </div>
        </SectionCard>

        </>)}

        {/* ─── payment section ─── */}
        {canPay && (
          <SectionCard title="Pay This Invoice" icon="💳" accent>
            <div className="pub-pay-section">
              <div className="pub-pay-amount-row">
                <div>
                  <p className="pub-pay-label">Amount to Pay</p>
                  <p className="pub-pay-amount">{fmtCcy(balanceDue, currency)}</p>
                </div>
                <div className="pub-pay-secure">
                  <span className="pub-pay-secure-icon">🔒</span>
                  <span>Secured by Stripe</span>
                </div>
              </div>

              {onlinePayAvailable ? (
                <p className="pub-stripe-hosted-note">
                  You'll be taken to Stripe's secure hosted checkout page to complete your
                  payment. Your card details are entered directly on Stripe and are never
                  seen or stored by us.
                </p>
              ) : (
                <div className="pub-stripe-hosted-note" role="note">
                  <p>{unavailableMessage}</p>
                  {offlineOptions.length > 0 && (
                    <div className="pub-offline-options">
                      <p className="pub-offline-title">You can pay this invoice by:</p>
                      <ul>
                        {offlineOptions.map((g) => <li key={g}>{OFFLINE_METHOD_LABELS[g]}</li>)}
                      </ul>
                      <p>
                        Contact {company?.name || "the sender"}
                        {company?.support_email ? <> at <a href={`mailto:${company.support_email}`}>{company.support_email}</a></> : null}
                        {" "}for payment details, quoting invoice {invoice.invoice_number}.
                      </p>
                    </div>
                  )}
                </div>
              )}

              {checkoutError && (
                <p className="pub-checkout-error">{checkoutError}</p>
              )}

              <button
                type="button"
                className={`pub-pay-btn${onlinePayAvailable ? "" : " pub-pay-btn-unavailable"}`}
                onClick={handleCheckout}
                disabled={checkoutLoading || !onlinePayAvailable}
                aria-describedby={!onlinePayAvailable ? "pub-payment-unavailable" : undefined}
              >
                {checkoutLoading ? (
                  <span className="pub-pay-btn-spinner" />
                ) : (
                  <span className="pub-pay-btn-icon">🔒</span>
                )}
                {checkoutLoading
                  ? "Redirecting to Stripe…"
                  : onlinePayAvailable
                  ? `Pay ${fmtCcy(balanceDue, currency)} with Stripe`
                  : "Pay online — unavailable"}
              </button>

              {!onlinePayAvailable && <span id="pub-payment-unavailable" className="sr-only">{unavailableMessage}</span>}

              {onlinePayAvailable && (
                <>
                  <p className="pub-pay-terms">
                    By clicking "Pay with Stripe", you agree to our&nbsp;
                    <span className="pub-pay-link">Terms of Service</span> and&nbsp;
                    <span className="pub-pay-link">Privacy Policy</span>.
                    Payments are processed securely by Stripe.
                  </p>
                  <div className="pub-pay-footer">
                    <div className="pub-pay-badges">
                      <span className="pub-pay-badge">🔐 SSL Encrypted</span>
                      <span className="pub-pay-badge">🛡 PCI Compliant</span>
                      <span className="pub-pay-badge">✅ Stripe Powered</span>
                    </div>
                  </div>
                </>
              )}
            </div>
          </SectionCard>
        )}

        {isPaid && (
          <div className="pub-paid-banner">
            <span className="pub-paid-banner-icon">✅</span>
            <div>
              <p className="pub-paid-banner-title">Invoice Fully Paid</p>
              <p className="pub-paid-banner-msg">
                Thank you for your payment of {fmtCcy(invoiceTotal, currency)}.
                {invoice.paid_at && ` Recorded on ${fmtDate(invoice.paid_at)}.`}
              </p>
            </div>
          </div>
        )}

        {/* ─── notes ─── */}
        {invoice.notes && (
          <SectionCard title="Notes" icon="📝">
            <p className="pub-notes">{invoice.notes}</p>
          </SectionCard>
        )}

        {invoice.payment_notes && (
          <SectionCard title="Payment notes" icon="💳">
            <p className="pub-notes" data-testid="payment-notes">{invoice.payment_notes}</p>
          </SectionCard>
        )}

        {/* ─── footer ─── */}
        {!invoice.vat_invoice && <div className="pub-page-footer">
          <p>Invoice issued by <strong>{company?.name || "Zoiko Billing Platform"}</strong></p>
          <p className="pub-footer-inv">Invoice {invoice.invoice_number || "Invoice"} · {currency}</p>
        </div>}

      </div>

      {/* ── styles ── */}
      <style>{`
        /* ── root / layout ── */
        .pub-root {
          min-height: 100vh;
          background: linear-gradient(135deg, #0f172a 0%, #1e293b 50%, #0f172a 100%);
          font-family: 'Inter', 'Segoe UI', system-ui, sans-serif;
          color: #e2e8f0;
          padding-bottom: 3rem;
        }
        .pub-spinner-wrap {
          min-height: 100vh;
          display: flex;
          align-items: center;
          justify-content: center;
        }
        .pub-spinner {
          width: 3rem; height: 3rem;
          border-radius: 50%;
          border: 3px solid rgba(251,191,36,0.2);
          border-top-color: #f59e0b;
          animation: pub-spin 0.8s linear infinite;
        }
        @keyframes pub-spin { to { transform: rotate(360deg); } }

        /* ── top strip ── */
        .pub-top-strip {
          background: rgba(15,23,42,0.95);
          border-bottom: 1px solid rgba(255,255,255,0.06);
          padding: 1rem 2rem;
          display: flex;
          align-items: center;
          justify-content: space-between;
          position: sticky; top: 0; z-index: 50;
          backdrop-filter: blur(12px);
        }
        .pub-brand { display: flex; align-items: center; gap: 0.5rem; font-weight: 700; font-size: 1rem; }
        .pub-brand-icon { font-size: 1.25rem; }
        .pub-brand-logo { display: block; max-width: 2.25rem; max-height: 2.25rem; object-fit: contain; border-radius: 0.35rem; }
        .pub-brand-name { background: linear-gradient(90deg, #f59e0b, #fb923c); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
        .pub-top-strip-right { display: flex; align-items: center; gap: 0.75rem; }
        .pub-overdue-chip {
          font-size: 0.7rem; font-weight: 700; padding: 0.2rem 0.6rem;
          background: rgba(239,68,68,0.15); border: 1px solid rgba(239,68,68,0.4);
          border-radius: 999px; color: #fca5a5; letter-spacing: 0.05em;
          animation: pub-pulse 2s infinite;
        }
        @keyframes pub-pulse { 0%,100%{opacity:1} 50%{opacity:0.6} }

        /* ── status badge ── */
        .pub-badge {
          display: inline-flex; align-items: center; gap: 0.35rem;
          font-size: 0.7rem; font-weight: 600; letter-spacing: 0.05em;
          padding: 0.25rem 0.75rem; border-radius: 999px;
        }
        .pub-badge-dot { width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }

        /* ── content wrapper ── */
        .pub-content {
          max-width: 960px; margin: 0 auto; padding: 2rem 1rem;
          display: flex; flex-direction: column; gap: 1.5rem;
        }

        /* ── hero ── */
        .pub-hero {
          display: flex; align-items: flex-start; justify-content: space-between;
          gap: 1.5rem; flex-wrap: wrap;
          background: linear-gradient(135deg, rgba(30,41,59,0.9), rgba(15,23,42,0.9));
          border: 1px solid rgba(255,255,255,0.08);
          border-radius: 1.25rem; padding: 2rem;
          backdrop-filter: blur(8px);
        }
        .pub-hero-eyebrow {
          font-size: 0.7rem; font-weight: 700; text-transform: uppercase;
          letter-spacing: 0.15em; color: #f59e0b; margin-bottom: 0.5rem;
        }
        .pub-hero-number {
          font-size: 2rem; font-weight: 800; color: #f8fafc;
          margin: 0 0 0.5rem;
        }
        .pub-hero-customer { font-size: 1.1rem; font-weight: 600; color: #cbd5e1; }
        .pub-hero-email    { font-size: 0.85rem; color: #94a3b8; margin-top: 0.25rem; }

        .pub-amount-card {
          text-align: right;
          background: linear-gradient(135deg, rgba(245,158,11,0.12), rgba(251,146,60,0.08));
          border: 1px solid rgba(245,158,11,0.25); border-radius: 1rem;
          padding: 1.5rem 2rem;
        }
        .pub-amount-label  { font-size: 0.7rem; text-transform: uppercase; letter-spacing: 0.12em; color: #94a3b8; margin-bottom: 0.25rem; }
        .pub-amount-value  { font-size: 2.25rem; font-weight: 800; color: #f8fafc; line-height: 1; }
        .pub-amount-value--paid    { color: #34d399; }
        .pub-amount-value--overdue { color: #f87171; }
        .pub-amount-currency { font-size: 0.75rem; color: #64748b; margin-top: 0.25rem; }
        .pub-amount-due     { font-size: 0.8rem; color: #94a3b8; margin-top: 0.5rem; }
        .pub-amount-due--overdue { color: #f87171; font-weight: 600; }

        /* ── section card ── */
        .pub-card {
          background: rgba(30,41,59,0.7);
          border: 1px solid rgba(255,255,255,0.07);
          border-radius: 1.25rem; padding: 1.75rem;
          backdrop-filter: blur(8px);
        }
        .pub-card--accent {
          border-color: rgba(245,158,11,0.3);
          background: linear-gradient(135deg, rgba(30,41,59,0.9), rgba(15,23,42,0.95));
          box-shadow: 0 0 40px rgba(245,158,11,0.08);
        }
        .pub-card-header {
          display: flex; align-items: center; gap: 0.6rem; margin-bottom: 1.25rem;
          border-bottom: 1px solid rgba(255,255,255,0.06); padding-bottom: 1rem;
        }
        .pub-card-icon { font-size: 1.1rem; }
        .pub-card-title { font-size: 1rem; font-weight: 700; color: #f8fafc; margin: 0; }

        /* ── two-col grid ── */
        .pub-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 1.5rem; }
        @media(max-width:640px){ .pub-grid { grid-template-columns: 1fr; } }

        /* ── info rows ── */
        .pub-details-grid { display: flex; flex-direction: column; gap: 0.75rem; }
        .pub-info-row { display: flex; justify-content: space-between; align-items: center; font-size: 0.85rem; gap: 1rem; }
        .pub-info-label { color: #64748b; white-space: nowrap; }
        .pub-info-value { color: #e2e8f0; font-weight: 500; text-align: right; }
        .pub-mono { font-family: 'JetBrains Mono', 'Fira Mono', monospace; font-size: 0.82rem; }

        /* ── billing block ── */
        .pub-billing-block { display: flex; flex-direction: column; gap: 0.4rem; }
        .pub-billing-name    { font-size: 1rem; font-weight: 700; color: #f8fafc; }
        .pub-billing-contact { font-size: 0.85rem; color: #94a3b8; }
        .pub-billing-detail  { font-size: 0.85rem; color: #94a3b8; }
        .pub-billing-addr    { font-size: 0.85rem; color: #94a3b8; margin-top: 0.5rem; white-space: pre-line; }
        .pub-billing-tax     { font-size: 0.78rem; color: #64748b; font-family: monospace; }

        /* ── table ── */
        .pub-table-wrap { overflow-x: auto; margin: 0 -0.5rem; }
        .pub-item-cards { display: none; list-style: none; margin: 0; padding: 0; }
        .pub-item-card { padding: 0.875rem 0; border-bottom: 1px solid rgba(255,255,255,0.04); color: #e2e8f0; font-size: 0.85rem; }
        .pub-item-card:last-child { border-bottom: 0; }
        .pub-item-card-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 0.75rem; margin-bottom: 0.375rem; }
        .pub-item-card-head .pub-item-name { min-width: 0; overflow-wrap: anywhere; }
        .pub-item-card-total { flex-shrink: 0; text-align: right; }
        .pub-item-card-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 0.375rem 1rem; margin: 0.5rem 0 0; font-size: 0.8125rem; }
        .pub-item-card-grid dt { color: #94a3b8; font-size: 0.75rem; }
        .pub-item-card-grid dd { margin: 0; color: #e2e8f0; }
        @media screen and (max-width:640px){ .pub-table-wrap { display: none; } .pub-item-cards { display: block; } }
        .pub-table { width: 100%; border-collapse: separate; border-spacing: 0; min-width: 640px; }
        .pub-th {
          font-size: 0.68rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.1em;
          color: #64748b; padding: 0.75rem 1rem;
          border-bottom: 1px solid rgba(255,255,255,0.07);
          background: rgba(15,23,42,0.4);
        }
        .pub-th--left  { text-align: left;  }
        .pub-th--right { text-align: right; }
        .pub-tr { transition: background 0.15s; }
        .pub-tr:hover { background: rgba(255,255,255,0.02); }
        .pub-tr:not(:last-child) .pub-td { border-bottom: 1px solid rgba(255,255,255,0.04); }
        .pub-td { padding: 1rem; font-size: 0.85rem; color: #e2e8f0; vertical-align: top; }
        .pub-td--right { text-align: right; }
        .pub-td--muted { color: #64748b; }
        .pub-td--bold  { font-weight: 700; color: #f8fafc; }
        .pub-td--type  { white-space: nowrap; }

        .pub-item-name  { font-weight: 600; color: #f1f5f9; }
        .pub-item-sku   { font-size: 0.72rem; color: #64748b; margin-top: 0.2rem; font-family: monospace; }
        .pub-item-tag   { display: inline-block; font-size: 0.65rem; padding: 0.1rem 0.4rem; background: rgba(99,102,241,0.15); border: 1px solid rgba(99,102,241,0.3); border-radius: 4px; color: #a5b4fc; margin-top: 0.2rem; }
        .pub-item-notes { font-size: 0.75rem; color: #94a3b8; margin-top: 0.3rem; }

        .pub-type-badge {
          font-size: 0.65rem; font-weight: 600; padding: 0.15rem 0.5rem;
          border-radius: 4px; text-transform: capitalize;
          background: rgba(148,163,184,0.1); border: 1px solid rgba(148,163,184,0.2);
          color: #94a3b8;
        }
        .pub-type-badge--plan   { background: rgba(99,102,241,0.15); border-color: rgba(99,102,241,0.3); color: #a5b4fc; }
        .pub-type-badge--manual { background: rgba(100,116,139,0.15); border-color: rgba(100,116,139,0.3); color: #94a3b8; }

        .pub-discount     { color: #fb923c; font-size: 0.8rem; font-weight: 600; }
        .pub-discount-amt { font-size: 0.72rem; opacity: 0.7; }
        .pub-watermark    { position: fixed; inset: 0; display: flex; align-items: center; justify-content: center; font-size: 8rem; font-weight: 800; letter-spacing: 0.2em; color: rgba(148,163,184,0.12); transform: rotate(-28deg); pointer-events: none; z-index: 0; text-transform: uppercase; }
        .pub-tax-pct      { color: #60a5fa; font-size: 0.8rem; font-weight: 600; }

        .pub-empty-items { color: #64748b; font-size: 0.9rem; text-align: center; padding: 2rem 0; }

        /* conversion note */
        .pub-conversion-note {
          margin-top: 1rem; padding: 0.75rem 1rem;
          background: rgba(245,158,11,0.05); border: 1px solid rgba(245,158,11,0.15);
          border-radius: 0.75rem;
        }
        .pub-conversion-title { font-size: 0.75rem; font-weight: 700; color: #f59e0b; margin-bottom: 0.5rem; }
        .pub-conversion-row   { font-size: 0.8rem; color: #d97706; margin: 0.2rem 0; }

        /* ── financial summary ── */
        .pub-fin-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 2rem; }
        @media(max-width:640px){ .pub-fin-grid { grid-template-columns: 1fr; } }
        .pub-fin-col-title { font-size: 0.75rem; font-weight: 700; text-transform: uppercase; letter-spacing: 0.1em; color: #64748b; margin-bottom: 1rem; }
        .pub-fin-rows { display: flex; flex-direction: column; gap: 0.6rem; }
        .pub-fin-row {
          display: flex; justify-content: space-between; align-items: center;
          font-size: 0.85rem; color: #94a3b8;
          padding: 0.5rem 0; border-bottom: 1px solid rgba(255,255,255,0.04);
        }
        .pub-fin-row--discount span { color: #fb923c; }
        .pub-fin-row--paid    span  { color: #34d399; }
        .pub-fin-row--total {
          color: #f8fafc; font-weight: 700; font-size: 0.95rem;
          border-top: 2px solid rgba(255,255,255,0.1); border-bottom: none;
          padding-top: 0.75rem; margin-top: 0.25rem;
        }
        .pub-fin-row--due { color: #f8fafc; font-weight: 700; border-bottom: none; }
        .pub-fin-row--overdue .pub-fin-row-due-label,
        .pub-fin-row--overdue .pub-fin-row-due-val { color: #f87171; }
        .pub-fin-row-due-label { font-size: 0.95rem; }
        .pub-fin-row-due-val   { font-size: 1.1rem; }

        .pub-paid-note      { font-size: 0.8rem; color: #34d399; margin-top: 1rem; }
        .pub-cancelled-note { font-size: 0.8rem; color: #f87171; margin-top: 1rem; }

        .pub-overdue-banner {
          margin-top: 1rem; padding: 0.85rem 1rem;
          background: rgba(239,68,68,0.08); border: 1px solid rgba(239,68,68,0.25);
          border-radius: 0.75rem;
        }
        .pub-overdue-banner-title { font-size: 0.8rem; font-weight: 700; color: #f87171; margin-bottom: 0.3rem; }
        .pub-overdue-banner-msg   { font-size: 0.78rem; color: #fca5a5; }

        /* ── payment progress ── */
        .pub-progress-section {}
        .pub-progress-amounts {
          display: flex; gap: 2rem; margin-bottom: 1rem; flex-wrap: wrap;
        }
        .pub-progress-amt { display: flex; flex-direction: column; gap: 0.25rem; }
        .pub-progress-amt-label { font-size: 0.7rem; color: #64748b; text-transform: uppercase; letter-spacing: 0.1em; }
        .pub-progress-amt-val   { font-size: 1rem; font-weight: 700; color: #f8fafc; font-family: monospace; }
        .pub-progress-amt-val--paid { color: #34d399; }
        .pub-progress-wrap { }
        .pub-progress-bar  { height: 10px; background: rgba(255,255,255,0.07); border-radius: 999px; overflow: hidden; }
        .pub-progress-fill { height: 100%; background: linear-gradient(90deg, #10b981, #34d399); border-radius: 999px; transition: width 0.6s ease; }
        .pub-progress-labels { display: flex; justify-content: space-between; margin-top: 0.5rem; font-size: 0.72rem; color: #64748b; }
        .pub-progress-paid      { color: #34d399; }
        .pub-progress-remaining { }

        /* ── pay tiles ── */
        .pub-pay-section { display: flex; flex-direction: column; gap: 1.5rem; }
        .pub-pay-amount-row {
          display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 1rem;
        }
        .pub-pay-label  { font-size: 0.72rem; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.1em; margin-bottom: 0.3rem; }
        .pub-pay-amount { font-size: 2rem; font-weight: 800; color: #f8fafc; font-family: monospace; }
        .pub-pay-secure {
          display: flex; align-items: center; gap: 0.4rem;
          font-size: 0.75rem; color: #64748b;
          background: rgba(255,255,255,0.03); border: 1px solid rgba(255,255,255,0.07);
          padding: 0.4rem 0.8rem; border-radius: 0.5rem;
        }
        .pub-pay-secure-icon { font-size: 1rem; }

        .pub-stripe-hosted-note {
          padding: 0.75rem 1rem; border-radius: 0.6rem;
          background: rgba(245,158,11,0.05); border: 1px solid rgba(245,158,11,0.18);
          font-size: 0.8rem; color: #94a3b8; line-height: 1.6;
        }

        /* pay button */
        .pub-pay-btn {
          display: flex; align-items: center; justify-content: center; gap: 0.6rem;
          width: 100%; padding: 1rem; border-radius: 0.875rem; border: none; cursor: pointer;
          font-size: 1rem; font-weight: 800; letter-spacing: 0.02em;
          background: linear-gradient(135deg, #f59e0b, #fb923c);
          color: #0f172a; transition: all 0.2s;
          box-shadow: 0 4px 20px rgba(245,158,11,0.35);
        }
        .pub-pay-btn:hover:not(:disabled) { transform: translateY(-1px); box-shadow: 0 8px 28px rgba(245,158,11,0.45); }
        .pub-pay-btn:active:not(:disabled) { transform: translateY(0); }
        .pub-pay-btn:disabled { opacity: 0.75; cursor: not-allowed; }
        .pub-pay-btn-icon { font-size: 1.1rem; }
        .pub-pay-btn-spinner {
          width: 1.1rem; height: 1.1rem; border-radius: 50%;
          border: 2px solid rgba(15,23,42,0.25); border-top-color: #0f172a;
          animation: pub-spin 0.7s linear infinite;
        }

        .pub-checkout-error {
          font-size: 0.82rem; color: #f87171; text-align: center;
          background: rgba(239,68,68,0.08); border: 1px solid rgba(239,68,68,0.25);
          border-radius: 0.6rem; padding: 0.65rem 1rem;
        }

        .pub-pay-terms {
          font-size: 0.72rem; color: #475569; text-align: center; line-height: 1.6;
        }
        .pub-pay-link { color: #f59e0b; cursor: pointer; }

        .pub-pay-footer { margin-top: 0.5rem; }

        /* ── stripe redirect notices (returning from Checkout) ── */
        .pub-notice {
          display: flex; align-items: flex-start; gap: 0.75rem;
          border-radius: 1rem; padding: 1rem 1.25rem;
        }
        .pub-notice--info {
          background: rgba(59,130,246,0.08); border: 1px solid rgba(59,130,246,0.25);
        }
        .pub-notice--warn {
          background: rgba(245,158,11,0.08); border: 1px solid rgba(245,158,11,0.25);
        }
        .pub-notice-icon { font-size: 1.25rem; line-height: 1; flex-shrink: 0; }
        .pub-notice-title { font-size: 0.88rem; font-weight: 700; color: #f8fafc; margin: 0 0 0.2rem; }
        .pub-notice-msg { font-size: 0.8rem; color: #94a3b8; line-height: 1.5; margin: 0; }
        .pub-notice-dismiss {
          margin-left: auto; background: none; border: none; cursor: pointer;
          color: #64748b; font-size: 0.9rem; padding: 0.1rem 0.3rem; flex-shrink: 0;
        }
        .pub-notice-dismiss:hover { color: #cbd5e1; }

        /* ── confirming payment (post-Checkout redirect) ── */
        .pub-confirm-card {
          max-width: 460px; margin: 8rem auto; text-align: center; padding: 3rem 2.25rem;
          background: rgba(30,41,59,0.75); border: 1px solid rgba(255,255,255,0.08);
          border-radius: 1.5rem; box-shadow: 0 20px 60px rgba(0,0,0,0.35);
        }
        .pub-confirm-spinner { margin: 0 auto 1.5rem; }
        .pub-confirm-title { font-size: 1.3rem; font-weight: 800; color: #f8fafc; margin: 0 0 0.75rem; }
        .pub-confirm-msg { font-size: 0.88rem; color: #cbd5e1; line-height: 1.6; margin: 0; }
        .pub-pay-badges { display: flex; gap: 0.75rem; flex-wrap: wrap; justify-content: center; }
        .pub-pay-badge {
          font-size: 0.7rem; font-weight: 600;
          padding: 0.25rem 0.75rem; border-radius: 999px;
          background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.08);
          color: #64748b;
        }

        /* ── paid banner ── */
        .pub-paid-banner {
          display: flex; align-items: center; gap: 1rem;
          padding: 1.5rem 2rem; border-radius: 1.25rem;
          background: linear-gradient(135deg, rgba(16,185,129,0.1), rgba(5,150,105,0.08));
          border: 1px solid rgba(16,185,129,0.25);
        }
        .pub-paid-banner-icon  { font-size: 2rem; }
        .pub-paid-banner-title { font-size: 1rem; font-weight: 700; color: #34d399; }
        .pub-paid-banner-msg   { font-size: 0.85rem; color: #6ee7b7; margin-top: 0.25rem; }

        /* ── notes ── */
        .pub-notes { font-size: 0.88rem; color: #94a3b8; line-height: 1.7; white-space: pre-wrap; }

        /* ── error ── */
        .pub-error-card {
          max-width: 480px; margin: 8rem auto; text-align: center; padding: 2.5rem;
          background: rgba(30,41,59,0.8); border: 1px solid rgba(239,68,68,0.2);
          border-radius: 1.25rem;
        }
        .pub-error-icon  { font-size: 3rem; display: block; margin-bottom: 1rem; }
        .pub-error-title { font-size: 1.25rem; font-weight: 700; color: #f8fafc; margin-bottom: 0.75rem; }
        .pub-error-msg   { font-size: 0.9rem; color: #f87171; margin-bottom: 1rem; }
        .pub-error-help  { font-size: 0.82rem; color: #64748b; }

        /* ── page footer ── */
        .pub-page-footer {
          text-align: center; padding: 1rem 0; margin-top: 1rem;
          font-size: 0.78rem; color: #334155;
          border-top: 1px solid rgba(255,255,255,0.04);
        }
        .pub-footer-inv { margin-top: 0.25rem; font-family: monospace; font-size: 0.72rem; }

        /* Customer-facing invoice palette: clean white surfaces, calm blue
           actions, and strong contrast for a professional billing document. */
        .pub-root { background: #f3f7fc; color: #172b4d; padding-bottom: 3rem; }
        .pub-spinner { border-color: #dbeafe; border-top-color: #2563eb; }
        .pub-top-strip {
          position: sticky; background: rgba(255,255,255,0.96);
          border-bottom: 1px solid #e2e8f0; padding: 0.65rem max(1rem, calc((100vw - 960px) / 2));
          box-shadow: 0 2px 10px rgba(15,23,42,0.04); backdrop-filter: blur(12px);
        }
        .pub-brand-logo { width: 132px; height: auto; max-width: min(132px, 42vw); max-height: 46px; object-fit: contain; }
        .pub-content { padding: 2rem 1rem; }
        .pub-hero {
          background: linear-gradient(135deg, #ffffff 0%, #f8fbff 100%);
          border: 1px solid #dbe5f1; box-shadow: 0 10px 30px rgba(30,64,125,0.06);
          backdrop-filter: none;
        }
        .pub-hero-eyebrow { color: #2563eb; }
        .pub-hero-number { color: #102a56; letter-spacing: -0.035em; }
        .pub-hero-customer { color: #334155; }
        .pub-hero-email { color: #64748b; }
        .pub-amount-card {
          background: linear-gradient(145deg, #eff6ff, #f8fbff);
          border: 1px solid #bfdbfe; box-shadow: inset 0 1px 0 #fff;
        }
        .pub-amount-label { color: #52657d; }
        .pub-amount-value { color: #123b7a; }
        .pub-amount-value--paid { color: #047857; }
        .pub-amount-currency { color: #64748b; }
        .pub-amount-due { color: #52657d; }
        .pub-card {
          background: #fff; border: 1px solid #e2e8f0; border-radius: 1rem;
          box-shadow: 0 4px 18px rgba(15,23,42,0.035); backdrop-filter: none;
        }
        .pub-card--accent { border-color: #bfdbfe; background: #fff; box-shadow: 0 8px 24px rgba(37,99,235,0.07); }
        .pub-card-header { border-bottom-color: #e8eef6; }
        .pub-card-title { color: #16345f; }
        .pub-info-label { color: #64748b; }
        .pub-info-value { color: #1e293b; }
        .pub-billing-name { color: #172b4d; }
        .pub-billing-detail, .pub-billing-addr { color: #475569; }
        .pub-billing-tax { color: #64748b; }
        .pub-billing-detail[href] { text-decoration: underline; text-decoration-color: #bfdbfe; text-underline-offset: 3px; }
        .pub-th {
          color: #475569; background: #f1f6fc; border-bottom-color: #dbe5f1;
        }
        .pub-tr:hover { background: #f8fbff; }
        .pub-tr:not(:last-child) .pub-td { border-bottom-color: #edf2f7; }
        .pub-td { color: #334155; }
        .pub-td--muted { color: #64748b; }
        .pub-td--bold { color: #172b4d; }
        .pub-item-name { color: #1e293b; }
        .pub-item-sku { color: #64748b; }
        .pub-item-tag { color: #1d4ed8; background: #eff6ff; border-color: #bfdbfe; }
        .pub-type-badge { color: #475569; background: #f1f5f9; border-color: #e2e8f0; }
        .pub-type-badge--plan { color: #1d4ed8; background: #eff6ff; border-color: #bfdbfe; }
        .pub-type-badge--manual { color: #475569; background: #f1f5f9; border-color: #e2e8f0; }
        .pub-empty-items { color: #64748b; }
        .pub-conversion-note { background: #fffbeb; border-color: #fde68a; }
        .pub-conversion-title { color: #b45309; }
        .pub-conversion-row { color: #92400e; }
        .pub-fin-col-title { color: #64748b; }
        .pub-fin-row { color: #475569; border-bottom-color: #edf2f7; }
        .pub-fin-row--total { color: #172b4d; border-top-color: #cbd5e1; }
        .pub-fin-row--due { color: #172b4d; }
        .pub-paid-note { color: #047857; }
        .pub-cancelled-note { color: #b91c1c; }
        .pub-progress-amt-label { color: #64748b; }
        .pub-progress-amt-val { color: #172b4d; }
        .pub-progress-bar { background: #e2e8f0; }
        .pub-progress-labels { color: #64748b; }
        .pub-pay-label { color: #64748b; }
        .pub-pay-amount { color: #123b7a; }
        .pub-pay-secure { color: #475569; background: #f8fafc; border-color: #e2e8f0; }
        .pub-stripe-hosted-note { color: #475569; background: #f8fbff; border-color: #dbeafe; }
        .pub-pay-btn {
          background: linear-gradient(135deg, #2563eb, #1d4ed8); color: #fff;
          box-shadow: 0 5px 15px rgba(37,99,235,0.22);
        }
        .pub-pay-btn:hover:not(:disabled) { box-shadow: 0 8px 20px rgba(37,99,235,0.3); }
        .pub-pay-btn-spinner { border-color: rgba(255,255,255,0.35); border-top-color: #fff; }
        .pub-pay-btn.pub-pay-btn-unavailable,
        .pub-pay-btn.pub-pay-btn-unavailable:disabled {
          background: #e2e8f0; color: #64748b; box-shadow: none; opacity: 1; cursor: not-allowed; transform: none;
        }
        .pub-offline-options { margin-top: 0.75rem; }
        .pub-offline-options ul { margin: 0.25rem 0 0.5rem 1.25rem; list-style: disc; }
        .pub-offline-title { font-weight: 600; color: #334155; }
        .pub-pay-terms { color: #64748b; }
        .pub-pay-link { color: #1d4ed8; }
        .pub-pay-badge { color: #475569; background: #f8fafc; border-color: #e2e8f0; }
        .pub-notice--info { background: #eff6ff; border-color: #bfdbfe; }
        .pub-notice--warn { background: #fffbeb; border-color: #fde68a; }
        .pub-notice-title { color: #1e3a5f; }
        .pub-notice-msg { color: #475569; }
        .pub-notice-dismiss { color: #64748b; }
        .pub-confirm-card, .pub-error-card { background: #fff; border-color: #dbe5f1; box-shadow: 0 12px 36px rgba(15,23,42,0.08); }
        .pub-confirm-title, .pub-error-title { color: #16345f; }
        .pub-confirm-msg, .pub-error-help { color: #64748b; }
        .pub-error-msg { color: #b91c1c; }
        .pub-paid-banner { background: #ecfdf5; border-color: #a7f3d0; }
        .pub-paid-banner-title { color: #047857; }
        .pub-paid-banner-msg { color: #065f46; }
        .pub-notes { color: #475569; }
        .pub-page-footer { color: #64748b; border-top-color: #e2e8f0; }
        @media (max-width: 640px) {
          .pub-top-strip { padding: 0.55rem 1rem; }
          .pub-content { padding: 1rem 0.75rem; gap: 1rem; }
          .pub-hero { padding: 1.25rem; }
          .pub-amount-card { width: 100%; text-align: left; padding: 1.1rem 1.25rem; }
          .pub-card { padding: 1.2rem; }
          .pub-grid { gap: 1rem; }
        }
      `}</style>
    </div>
  );
}
