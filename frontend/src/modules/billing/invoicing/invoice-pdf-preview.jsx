import { formatDisplayCurrency, formatDisplayDate, formatDisplayDateTime, deductionSign } from "../../../utils/billing-helpers";
import React from "react";
import { countryName } from "../../../utils/geo";
import { invoiceName } from "../../../utils/companyLabel";
import { taxWordFor } from "../tax/tax-word";
import { EstimateTotals, estimateMessage, rateText } from "../tax/tax-estimate";
import { calcItemNet } from "../utils/calculation-engine";
import { allInclusive } from "./invoice-line-items";

// Single source of truth for reading organization branding out of the
// BillingConfiguration API response — the org's own address/contact fields
// are address_line1/2, city, state, postal_code, country, billing_email,
// billing_phone (NOT "address"/"email"/"phone", which don't exist on the
// response and previously always rendered blank here).
function getOrgBranding(orgSettings = {}) {
  const name = invoiceName(orgSettings.company_name) || invoiceName(orgSettings.organization_name) || "Your Company";
  const address = [
    orgSettings.address_line1,
    orgSettings.address_line2,
    [orgSettings.city, orgSettings.state, orgSettings.postal_code].filter(Boolean).join(", "),
    orgSettings.country,
  ].filter(Boolean).join("\n");
  const email = orgSettings.billing_email || "";
  const phone = orgSettings.billing_phone || "";
  const website = orgSettings.website || "";
  const taxRegistration = orgSettings.gst_number || orgSettings.vat_number || orgSettings.business_registration_number || "";
  const logo = orgSettings.invoice_logo_url || orgSettings.logo_url || null;
  return { name, address, email, phone, website, taxRegistration, logo };
}

// "VAT Registration Number" -> "VAT": the same short word the emails use (issuing_company.py).
const taxNumberWord = (seller) => ["ABN", "GST", "VAT"].find((w) => String(seller.primary_tax_id_type || "").toUpperCase().includes(w))
  || (seller.country_code === "GB" ? "VAT" : "Tax");

/* Item 77: the company that issues the invoice, by the same rule as the final PDF (issuing_company.py on the server): a further
 * company, or any company on governed tax, prints its own details; the default company on manual tax prints Billing Settings. */
function withIssuer(org, seller, governed) {
  if (!seller || (seller.is_default && !governed)) return org;
  const ownName = invoiceName(seller.display_name) && ![org.organization_name, org.company_name].includes(seller.display_name) ? seller.display_name : null;
  const taxId = seller.primary_tax_id ? `${taxNumberWord(seller)} no. ${seller.primary_tax_id}` : "";
  const own = { ...org, company_name: ownName || invoiceName(seller.legal_name) || org.organization_name || org.company_name };
  if (seller.address_line1 || !seller.is_default) {
    Object.assign(own, { address_line1: seller.address_line1, address_line2: seller.address_line2, city: seller.city, state: null,
      postal_code: seller.postal_code, country: countryName(seller.country_code) || seller.country_code });
  }
  if (taxId || !seller.is_default) Object.assign(own, { gst_number: taxId, vat_number: "", business_registration_number: "" });
  // Item 87: the company's own contact details. A further company without them prints none, never the organization's.
  if (!seller.is_default) Object.assign(own, { billing_email: "", billing_phone: "", website: "" });
  if (seller.contact_email) own.billing_email = seller.contact_email;
  if (seller.contact_phone) own.billing_phone = seller.contact_phone;
  return own;
}

const NO_ESTIMATE = { status: "later", totals: null, lineAt: () => null };

export default function InvoicePDFPreview({
  form,
  lineItems = [],
  totals = {},
  orgSettings = {},
  seller = null,
  governed = false,
  estimate = NO_ESTIMATE,
  customerName = "",
  billingAddress = "",
  shippingAddress = "",
}) {
  const { name: orgName, address: orgAddress, email: orgEmail, phone: orgPhone, website: orgWebsite, taxRegistration: orgTaxRegistration, logo: orgLogo } = getOrgBranding(withIssuer(orgSettings || {}, seller, governed));
  const watermark = String(orgSettings?.invoice_watermark || "").trim();
  const currency = form.currency || orgSettings.default_currency;
  const invoiceNumber = form.invoice_number || (orgSettings?.auto_generate_invoice_number ? "Auto-generated on save" : "Draft Invoice");
  const showTaxBreakdown = orgSettings.show_tax_breakdown !== false;
  const showDiscount = orgSettings.show_discount !== false;
  const invoiceFooter = orgSettings.invoice_footer || "";
  const invoiceTerms = orgSettings.invoice_terms_and_conditions || "";
  const invoiceNotes = form.notes || orgSettings.invoice_notes || "";
  const taxWord = governed ? taxWordFor(seller) : "Tax";
  // The columns of the PDF (item 394). A company on automatic tax gets every figure from the server's estimate.
  const columns = [["#", "left"], ["Description", "left"], ["Qty"], ["Rate"], [`${taxWord} %`], ...(governed ? [["Net"], [taxWord]] : []), ["Amount"]];
  const cell = "py-2.5 pl-2 sm:pl-4 text-right text-xs whitespace-nowrap text-slate-600";
  const money = (v) => formatDisplayCurrency(v, "—", currency);
  const wide = governed ? "hidden sm:table-cell" : "";      // on a phone the VAT is under the lines, so that Amount stays in view
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold text-slate-700">Invoice Preview</h3>
      </div>
      <div role="note" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
        Preview — tax numbers are shown in full on the issued invoice. Registration and tax numbers appear masked here
        and are never printed from this screen: save the invoice, then download its PDF, which the server builds.
      </div>
      {watermark && (
        <p role="note" data-testid="preview-watermark" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          Watermark: <strong>{watermark}</strong>. It prints on every invoice, whatever its status. Change it in Invoice Settings.
        </p>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden print:shadow-none print:border-none">
        <div className="bg-gradient-to-r from-brand to-brand-hover px-8 py-6">
          <div className="flex items-start justify-between">
            <div>
              <h1 className="text-2xl font-bold text-white tracking-tight uppercase" data-testid="preview-heading">{estimate?.documentTitle || "Invoice"}</h1>
              <p className="text-white/80 text-sm mt-1">
                {invoiceNumber}
              </p>
            </div>
              <div className="text-right text-white">
                {orgLogo && <img src={orgLogo} alt="" className="mb-2 ml-auto h-12 max-w-45 w-auto object-contain" />}
                <p className="font-bold text-lg">{orgName}</p>
                {orgAddress && <p className="text-white/80 text-xs mt-0.5 whitespace-pre-line">{orgAddress}</p>}
                {orgEmail && <p className="text-white/80 text-xs">{orgEmail}</p>}
                {orgPhone && <p className="text-white/80 text-xs">{orgPhone}</p>}
                {orgWebsite && <p className="text-white/80 text-xs">{orgWebsite}</p>}
                {orgTaxRegistration && <p className="text-white/80 text-xs">{orgTaxRegistration}</p>}
              </div>
          </div>
        </div>

        <div className="px-8 py-6">
          <div className="grid grid-cols-2 gap-8 mb-8">
            <div>
              <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-2">Bill To</p>
              <p className="text-sm font-bold text-slate-800">{customerName || "—"}</p>
              {billingAddress && (
                <p className="text-xs text-slate-600 mt-1 whitespace-pre-line">{billingAddress}</p>
              )}
            </div>
            <div className="text-right">
              <div className="space-y-1.5">
                <div className="flex justify-end gap-3 text-xs">
                  <span className="shrink-0 text-slate-500 w-24 text-left">Invoice Date:</span>
                  <span className="font-medium text-slate-700 w-32 text-right">
                    {form.issue_date ? formatDisplayDate(form.issue_date) : "—"}
                  </span>
                </div>
                <div className="flex justify-end gap-3 text-xs">
                  <span className="shrink-0 text-slate-500 w-24 text-left">Due Date:</span>
                  <span className="font-medium text-slate-700 w-32 text-right">
                    {form.due_date ? formatDisplayDate(form.due_date) : "—"}
                  </span>
                </div>
                <div className="flex justify-end gap-3 text-xs">
                  <span className="shrink-0 text-slate-500 w-24 text-left">Terms:</span>
                  <span className="font-medium text-slate-700 w-32 text-right">
                    {form.payment_terms?.replace(/_/g, " ") || "—"}
                  </span>
                </div>
                {form.po_number && (
                  <div className="flex justify-end gap-3 text-xs">
                    <span className="shrink-0 text-slate-500 w-24 text-left">PO Number:</span>
                    <span className="font-medium text-slate-700 w-32 text-right">{form.po_number}</span>
                  </div>
                )}
              </div>
            </div>
          </div>

          {shippingAddress && (
            <div className="mb-6">
              <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-1">Ship To</p>
              <p className="text-xs text-slate-600 whitespace-pre-line">{shippingAddress}</p>
            </div>
          )}

          <div className="overflow-x-auto mb-6">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b-2 border-slate-200">
                  {columns.map(([label, align], i) => (
                    <th key={label} className={`py-2 text-xs font-semibold text-slate-500 uppercase whitespace-nowrap ${align ? "text-left" : "text-right"} ${i ? "pl-2 sm:pl-4" : ""} ${i > 3 && i < columns.length - 1 ? wide : ""}`}>{label}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {lineItems.length === 0 ? (
                  <tr>
                    <td colSpan={columns.length} className="py-6 text-center text-slate-500 text-xs">
                      No line items added
                    </td>
                  </tr>
                ) : (
                  lineItems.map((item, idx) => {
                    const qty = Number(item.quantity) || 0;
                    const rate = Number(item.unit_price) || 0;
                    const taxPct = Number(item.tax_percentage) || 0;
                    const line = governed ? estimate.lineAt(idx) : null;
                    return (
                      <tr key={idx} className="border-b border-slate-100">
                        <td className="py-2.5 text-slate-500 text-xs">{idx + 1}</td>
                        <td className="py-2.5 pl-2 sm:pl-4">
                          <p className="min-w-20 sm:min-w-32 font-medium text-slate-800">{item.description || `Item ${idx + 1}`}</p>
                          {item.sku && <p className="text-xs text-slate-500 mt-0.5">SKU: {item.sku}</p>}
                        </td>
                        <td className={cell}>{qty}</td>
                        <td className={cell}>
                          {money(rate)}
                          {governed && item.is_tax_inclusive && <span className="block text-[11px]">incl. {taxWord}</span>}
                        </td>
                        <td className={`${line || !governed ? cell : cell.replace("whitespace-nowrap", "min-w-24")} ${wide}`}>
                          {governed ? (line ? rateText(line.rate) : estimateMessage(estimate)) : taxPct > 0 ? `${taxPct}%` : "—"}
                        </td>
                        {governed && <td className={`${cell} ${wide}`}>{line ? money(line.taxable) : "—"}</td>}
                        {governed && <td className={`${cell} ${wide}`}>{line ? money(line.tax_amount) : "—"}</td>}
                        <td className={`${cell} font-medium text-slate-800`} data-testid={`preview-line-amount-${idx}`}>
                          {governed ? (line ? money(line.line_total) : item.is_tax_inclusive ? money(calcItemNet({ ...item, tax_percentage: 0 })) : "—") : money(calcItemNet(item))}
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          <div className="flex justify-end">
            <div className="w-64 space-y-1.5">
              {!governed && <div className="flex justify-between text-xs">
                <span className="text-slate-500">Subtotal</span>
                <span className="font-medium text-slate-700">{formatDisplayCurrency(totals.subtotal || 0, "—", currency)}</span>
              </div>}
              {!governed && (totals.discount || 0) > 0 && showDiscount && (
                <div className="flex justify-between text-xs">
                  <span className="text-slate-500">Discount</span>
                  <span className={`font-medium ${Number(totals.discount) > 0 ? "text-red-600" : "text-slate-800"}`}>{deductionSign(totals.discount)}{formatDisplayCurrency(totals.discount, "—", currency)}</span>
                </div>
              )}
              {!governed && (totals.tax || 0) > 0 && showTaxBreakdown && (
                <div className="flex justify-between text-xs">
                  <span className="text-slate-500">Tax</span>
                  <span className="font-medium text-slate-700">{formatDisplayCurrency(totals.tax, "—", currency)}</span>
                </div>
              )}
              {(totals.shipping || 0) > 0 && (
                <div className="flex justify-between text-xs">
                  <span className="text-slate-500">Shipping</span>
                  <span className="font-medium text-slate-700">{formatDisplayCurrency(totals.shipping, "—", currency)}</span>
                </div>
              )}
              {(totals.roundOff || 0) !== 0 && (
                <div className="flex justify-between text-xs">
                  <span className="text-slate-500">Round Off</span>
                  <span className="font-medium text-slate-700">{formatDisplayCurrency(totals.roundOff, "—", currency)}</span>
                </div>
              )}
              {governed ? (
                <EstimateTotals estimate={estimate} taxWord={taxWord} rowClass="text-xs" totalClass="text-lg"
                  format={money} entered={totals} inclusive={allInclusive(lineItems)} />
              ) : (
              <div className="border-t-2 border-slate-200 pt-2 flex justify-between">
                <span className="font-bold text-slate-800">Total</span>
                <span className="font-bold text-lg text-brand-600">
                  {formatDisplayCurrency(totals.grandTotal || 0, "—", currency)}
                </span>
              </div>
              )}
              <div className="text-right text-xs text-slate-500 mt-1">
                {currency}
              </div>
              {lineItems.some(item => item.exchange_rate && item.original_currency && item.original_currency !== currency) && (
                <div className="mt-2 pt-2 border-t border-slate-100 space-y-1">
                  <div className="text-xs font-semibold text-slate-500 uppercase">Exchange Rate Info</div>
                  {(() => {
                    const firstConverted = lineItems.find(item => item.exchange_rate && item.original_currency && item.original_currency !== currency);
                    return firstConverted ? (
                      <>
                        <div className="flex justify-between text-xs">
                          <span className="text-slate-500">Source</span>
                          <span className="text-slate-600">{firstConverted.exchange_rate_source || 'ExchangeRate-API'}</span>
                        </div>
                        <div className="flex justify-between text-xs">
                          <span className="text-slate-500">Rate ({firstConverted.original_currency}/{currency})</span>
                          <span className="text-slate-600">{firstConverted.exchange_rate?.toFixed(6)}</span>
                        </div>
                        {firstConverted.exchange_rate_timestamp && (
                          <div className="flex justify-between text-xs">
                            <span className="text-slate-500">Fetched</span>
                            <span className="text-slate-600">{formatDisplayDateTime(firstConverted.exchange_rate_timestamp)}</span>
                          </div>
                        )}
                      </>
                    ) : null;
                  })()}
                </div>
              )}
            </div>
          </div>

          {invoiceNotes && (
            <div className="mt-8 pt-4 border-t border-slate-100">
              <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-1">Notes</p>
              <p className="text-xs text-slate-600 whitespace-pre-line">{invoiceNotes}</p>
            </div>
          )}

          {invoiceTerms && (
            <div className="mt-4">
              <p className="text-xs font-semibold text-slate-500 uppercase tracking-wider mb-1">Terms &amp; Conditions</p>
              <p className="text-xs text-slate-600 whitespace-pre-line">{invoiceTerms}</p>
            </div>
          )}

          <div className="mt-8 pt-4 border-t border-slate-100 text-center">
            {invoiceFooter ? (
              <p className="text-xs text-slate-500 whitespace-pre-line">{invoiceFooter}</p>
            ) : (
              <p className="text-xs text-slate-500">Generated by {orgName} — Zoiko Billing</p>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
