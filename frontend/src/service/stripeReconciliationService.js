import { api } from "./api";

/** R2-5 Stripe onboarding status and payout reconciliation (Org Admin). Own organization only; the backend enforces it. */
const B = "/billing/stripe/connect";
/** Fresh Stripe account fetch (never the return URL). */
export const getOnboardingStatus = () => api.post(`${B}/account-link/status`);
export const startAccountLink = (body) => api.post(`${B}/account-link`, body);
export const completeAccountLinkReturn = (linkState) => api.post(`${B}/account-link/return`, { link_state: linkState });
export const listReconciliationMismatches = () => api.get(`${B}/reconciliation/mismatches`);
/** The screen's one read: an honest state, the payouts table (expected vs actual) and last-checked time. `from`/`to` are ISO dates. */
export const getReconciliationOverview = (params = {}) => api.get(`${B}/reconciliation/overview`, { params });
