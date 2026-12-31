import { api } from "../../service/api";

/** Help that reads the organization's own records (items 247 to 265). Only the two requests at the end store anything. */
const T = "/api/v1/tax";

/** The towns saved before, by country and postcode (item 265). A failure only means no warnings. */
export const getKnownTowns = () => Promise.resolve().then(() => api.get(`${T}/known-towns`)).then((r) => (Array.isArray(r) ? r : [])).catch(() => []);
/** Which company new invoices use (item 255). */
export const getIssuingCompany = () => Promise.resolve().then(() => api.get(`${T}/issuing-company`));
/** Item 249: the invoice series, and a warning when the customer's country has no active market. */
export const getInvoiceHelp = (customer_id, seller_entity_id) => Promise.resolve().then(() =>
  api.get(`${T}/invoices/help`, { params: { customer_id, ...(seller_entity_id ? { seller_entity_id } : {}) } }));
/** Items 365 to 367: a placeholder name, a missing HSN/SAC code or no billing email, before an invoice is issued or emailed. */
export const getIssueWarnings = (seller_entity_id, product_ids = []) => Promise.resolve().then(() => {
  const q = new URLSearchParams();
  if (seller_entity_id) q.set("seller_entity_id", seller_entity_id);
  product_ids.slice(0, 200).forEach((id) => q.append("product_id", id));
  return api.get(`/api/v1/billing/invoices/issue-warnings?${q}`);
}).then((r) => r?.items || []);
/** Item 251: the first invoice of each company that moved to automatic tax. */
export const getFirstInvoice = () => Promise.resolve().then(() => api.get(`${T}/first-invoice`));
export const confirmFirstPdf = (invoiceId) => api.post(`${T}/first-invoice/${invoiceId}/pdf-checked`, {});
/** Item 247. */
export const suggestTaxCodes = (product_ids) => api.post(`${T}/products/suggest-tax-codes`, { product_ids });
export const sendTaxCodes = (items) => api.post(`${T}/products/tax-codes`, { items });
/** Item 245: a check a person made at HMRC or ABN Lookup, with its screenshot. */
export function recordNumberCheck(registrationId, { checked_on, result, name, address, file }) {
  const form = new FormData();
  for (const [k, v] of Object.entries({ checked_on, result, name, address })) if (String(v || "").trim()) form.append(k, String(v).trim());
  form.append("file", file);
  return api.post(`${T}/registrations/${registrationId}/number-check`, form);
}
/** Item 341: what the app already knows about the number, for that form: { number, name, address, checker_url, … }. */
export const getExpectedCheck = (registrationId) => api.get(`${T}/registrations/${registrationId}/number-check/expected`);
/** Item 340: what each company still needs before its first invoice. Read only. */
export const getReadyToInvoice = () => api.get(`${T}/ready-to-invoice`);
/** Item 340: a person compared the start date with the certificate. An audit entry; the registration does not change. */
export const confirmRegistrationDate = (registrationId) => api.post(`${T}/registrations/${registrationId}/date-confirmed`, {});
/** Item 274: the country of the old address becomes the tax address's country, for the customers a person confirmed. */
export const applyOldCountry = (customer_ids) => api.post(`${T}/customers/use-old-country`, { customer_ids });
