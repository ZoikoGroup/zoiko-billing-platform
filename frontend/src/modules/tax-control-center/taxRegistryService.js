import { api } from "../../service/api";

/**
 * Tax Control Center (ZB-TAX-ARCH-001 Phase 5a): the platform tax registry
 * API. Platform data only; every route needs a tax registry capability on
 * the backend (TAX_REVIEWER reads and drafts, TAX_PUBLISHER approves and
 * publishes). The backend enforces maker-checker and MFA step-up; the UI
 * only reflects them.
 *
 * Lists follow the B3 cursor contract: `{ items, next_cursor }`, 50 items
 * by default. Callers page with `cursor` until `next_cursor` is null.
 */

const BASE = "/api/v1/super-admin/tax-registry";

// ── Audit-evidence bundles (Phase 5c, gate 06) ──────────────────────────
/** kind: source_revision | rate | tax_code_set | rule_pack | market_availability; format: json | html. */
/** Item 166: who may decide companies' requests for a market version. Item 167: what a launch gate's evidence can point to. */
export const getTenantDeciders = (versionId) => api.get(`${BASE}/market-availability/${versionId}/tenant-deciders`);
export const getGateReferences = (country) => api.get(`${BASE}/market-availability/gate-references`, { params: country ? { country } : {} });
export const getEvidenceBundle = (kind, id, format = "json") =>
  api.get(`${BASE}/evidence-bundles/${kind}/${id}`, { params: { format } });

// ── Lists (B3: limit + cursor) ──────────────────────────────────────────
export const listApprovalsInbox = ({ kind, cursor } = {}) =>
  api.get(`${BASE}/approvals-inbox`, { params: { kind, cursor } });
/** Decided platform tax changes, newest first: outcome, decided_by_label, decided_at, reason, value. */
export const listApprovalsHistory = ({ kind, cursor } = {}) =>
  api.get(`${BASE}/approvals-history`, { params: { kind, cursor } });

export const listSourceRevisions = ({ cursor } = {}) =>
  api.get(`${BASE}/source-revisions`, { params: { cursor } });

// 28 Dec 2026, item 47: the lists leave withdrawn drafts out unless `includeWithdrawn` is set.
export const listStagedRates = ({ status, country, taxCode, includeWithdrawn, cursor } = {}) =>
  api.get(`${BASE}/staged-rates`, { params: { status, country: country || undefined, tax_code: taxCode || undefined,
                                              include_withdrawn: includeWithdrawn || undefined, cursor } });

/** Published versions of one rate key (component + tax code + scope), newest first: the Supersedes picker. */
export const listRateVersionsForKey = ({ componentId, taxCode, productScope }) =>
  api.get(`${BASE}/rate-versions/for-key`, { params: { component_id: componentId, tax_code: taxCode, product_scope: productScope || "GENERAL" } });

export const listMarketAvailability = ({ status, includeWithdrawn, cursor } = {}) =>
  api.get(`${BASE}/market-availability`, { params: { status, include_withdrawn: includeWithdrawn || undefined, cursor } });

export const listRulePacks = ({ includeWithdrawn, cursor } = {}) =>
  api.get(`${BASE}/rule-packs`, { params: { include_withdrawn: includeWithdrawn || undefined, cursor } });

export const getRulePackCatalogue = () => api.get(`${BASE}/rule-packs/catalogue`);

export const listJurisdictions = ({ cursor } = {}) =>
  api.get("/api/v1/tax/jurisdictions", { params: { cursor, limit: 200 } });

// Phase 5b (G-5a-1, G-5a-3): read-only pickers and tax-staff names.
export const listAuthorities = ({ cursor } = {}) => api.get(`${BASE}/authorities`, { params: { cursor, limit: 200 } });
export const listTaxTypes = ({ cursor } = {}) => api.get(`${BASE}/tax-types`, { params: { cursor, limit: 200 } });
export const listComponents = ({ cursor } = {}) => api.get(`${BASE}/components`, { params: { cursor, limit: 200 } });
export const listTaxPeople = ({ cursor } = {}) => api.get(`${BASE}/people`, { params: { cursor, limit: 200 } });

/** Every page of a B3 list (small reference lists only). */
export async function fetchAllPages(fetchPage, maxPages = 25) {
  const all = [];
  let cursor;
  for (let i = 0; i < maxPages; i += 1) {
    const data = await fetchPage({ cursor });
    all.push(...(data?.items || []));
    if (!data?.next_cursor) break;
    cursor = data.next_cursor;
  }
  return all;
}

// ── Source register (P2) ────────────────────────────────────────────────
export const registerSourceRevision = (body) => api.post(`${BASE}/source-revisions`, body);

export function attachSourceEvidence(revisionId, file, redistributionPermission) {
  const form = new FormData();
  form.append("file", file);
  form.append("redistribution_permission", redistributionPermission);
  return api.post(`${BASE}/source-revisions/${revisionId}/evidence`, form);
}

/** Items 148 and 150: both are audit entries; the source row itself never changes. */
export const retireSource = (id, reason) => api.post(`${BASE}/source-revisions/${id}/retire`, { reason });
export const compareSourceSha256 = (id, expected) => api.post(`${BASE}/source-revisions/${id}/compare-sha256`, { expected_sha256: expected });

// ── Rates and change review (P3) ────────────────────────────────────────
export const getStagedRate = (id) => api.get(`${BASE}/staged-rates/${id}`);
export const getStagedRateComparison = (id) => api.get(`${BASE}/staged-rates/${id}/comparison`);
export const stageRate = (body) => api.post(`${BASE}/staged-rates`, body);
export const amendStagedRate = (id, body) => api.patch(`${BASE}/staged-rates/${id}`, body);

/** action: adopt | validate | withdraw | submit | approve | reject | publish */
export function stagedRateAction(id, action, body = {}) {
  return api.post(`${BASE}/staged-rates/${id}/${action}`, body);
}

// ── Market availability (P6) ────────────────────────────────────────────
/** Item 223: action = approve | reject | publish; body = {ids, reason, code?}. Answers {items: [{id, label, result, message}]}. */
export const decideMarkets = (action, body) => api.post(`${BASE}/market-availability/batch/${action}`, body);
export const draftAvailability = (body) => api.post(`${BASE}/market-availability`, body);
export const amendAvailability = (id, body) => api.patch(`${BASE}/market-availability/${id}`, body);

/** What supports a transaction class in a market: { rule_packs, supply_category, has_published_code }. */
export const getClassSupport = ({ jurisdictionId, taxTypeId, transactionClass }) =>
  api.get(`${BASE}/market-availability/class-support`, { params: { jurisdiction_id: jurisdictionId, tax_type_id: taxTypeId,
                                                                 transaction_class: transactionClass } });

/** action: validate | withdraw | submit | approve | reject | publish */
export function availabilityAction(id, action, body = {}) {
  return api.post(`${BASE}/market-availability/${id}/${action}`, body);
}

/** Item 111: pause or resume every sale type of a country at once. */
export const listMarketPauses = () => api.get(`${BASE}/market-pause`);
export const requestMarketPause = (country, body) => api.post(`${BASE}/market-pause/${country}/request`, body);
export const decideMarketPause = (country, body) => api.post(`${BASE}/market-pause/${country}/decide`, body);

// ── Rule packs (P7) ─────────────────────────────────────────────────────
export const registerRulePack = (body) => api.post(`${BASE}/rule-packs`, body);
export const amendRulePack = (id, body) => api.patch(`${BASE}/rule-packs/${id}`, body);

/** action: validate | withdraw | submit | approve | reject | publish */
export function rulePackAction(id, action, body = {}) {
  return api.post(`${BASE}/rule-packs/${id}/${action}`, body);
}

// ── Phase 8 PR 2: scheduled activation ──
const SCHEDULE_PATHS = { rule_pack: "rule-packs", market_availability: "market-availability" };
export const cancelScheduledActivation = (kind, id, reason) =>
  api.post(`${BASE}/${SCHEDULE_PATHS[kind]}/${id}/cancel-schedule`, { reason });
export const decideActivationCancellation = (id, approve, body = {}) =>
  api.post(`${BASE}/activation-cancellations/${id}/${approve ? "approve" : "reject"}`, body);

// ── Phase 8 PR 5: source monitoring (platform data; detection only) ──
export const listSourceMonitors = () => api.get(`${BASE}/source-monitors`);
export const createSourceMonitor = (body) => api.post(`${BASE}/source-monitors`, body);
export const raiseMonitorTier = (id, risk_tier) => api.post(`${BASE}/source-monitors/${id}/raise-tier`, { risk_tier });
export const checkSourceNow = (id) => api.post(`${BASE}/source-monitors/${id}/check`);
export const proposeMonitorChange = (id, body) => api.post(`${BASE}/source-monitors/${id}/changes`, body);
export const decideMonitorChange = (id, approve, body = {}) =>
  api.post(`${BASE}/source-monitor-changes/${id}/${approve ? "approve" : "reject"}`, body);
export const listSourceReviews = ({ status } = {}) => api.get(`${BASE}/source-reviews`, { params: { status } });
export const closeSourceReview = (id, body) => api.post(`${BASE}/source-reviews/${id}/close`, body);
export const listReviewDues = () => api.get(`${BASE}/review-dues`);
export const markDueReviewed = (id, note) => api.post(`${BASE}/review-dues/${id}/reviewed`, { note });

// ── Phase 8 PR 4: retroactive analysis (aggregates only) ──
export const getRetroPreview = (kind, id) => api.get(`${BASE}/retro-previews/${kind}/${id}`);
export const runRetroPreview = (kind, id) => api.post(`${BASE}/retro-previews/${kind}/${id}`);
export const listRetroAnalyses = ({ cursor } = {}) => api.get(`${BASE}/retro-analyses`, { params: { cursor } });

// ── Phase 8 PR 3: emergency rollback ──
export const listRollbackCandidates = (kind, versionId) =>
  api.get(`${BASE}/rollbacks/candidates`, { params: { kind, version_id: versionId } });
export const proposeRollback = (body) => api.post(`${BASE}/rollbacks`, body);
export const decideRollback = (id, action, body = {}) => api.post(`${BASE}/rollbacks/${id}/${action}`, body);

/** The approve route for an inbox item of the given kind. */
export function approveInboxItem(kind, id, body) {
  if (kind === "activation_cancel") return decideActivationCancellation(id, true, body);
  if (kind === "rollback") return decideRollback(id, "approve", body);
  if (kind === "staged_rate") return stagedRateAction(id, "approve", body);
  if (kind === "market_availability") return availabilityAction(id, "approve", body);
  if (kind === "rule_pack") return rulePackAction(id, "approve", body);
  if (kind === "tax_code_set") return taxCodeSetAction(id, "approve", body);
  throw new Error(`Unknown approval kind: ${kind}`);
}

/** The reject route for an inbox item of the given kind. */
export function rejectInboxItem(kind, id, reason) {
  if (kind === "activation_cancel") return decideActivationCancellation(id, false, { reason });
  if (kind === "rollback") return decideRollback(id, "reject", { reason });
  const action = { staged_rate: stagedRateAction, market_availability: availabilityAction, rule_pack: rulePackAction, tax_code_set: taxCodeSetAction }[kind];
  if (!action) throw new Error(`Unknown approval kind: ${kind}`);
  return action(id, "reject", { reason });
}

// ── Phase 5c: P9 provider operations and P10 findings (aggregate only) ──
export const getProviderHealth = () => api.get(`${BASE}/provider-health`);
/** action: suspend (reason required) | resume; both need TAX_PUBLISHER and MFA step-up. */
export const providerHealthAction = (provider, action, body = {}) =>
  api.post(`${BASE}/provider-health/${encodeURIComponent(provider)}/${action}`, body);
export const getPlatformOvercollection = () => api.get(`${BASE}/reports/legacy-discount-overcollection`);
export const getPlatformDuplicates = () => api.get(`${BASE}/reports/duplicate-tax-rows`);

// ── Phase 5c PR 3: read-only P1 overview, P4 explorer, P5 catalogue ─────
const REF = "/api/v1/tax";            // reference reads: published data, any signed-in user
export const getReadiness = () => api.get(`${BASE}/readiness`);
export const listTaxCodeSets = ({ includeWithdrawn, cursor } = {}) =>
  api.get(`${BASE}/tax-code-sets`, { params: { include_withdrawn: includeWithdrawn || undefined, cursor } });
/** body: { code: "ZB-TC", notes }. The new version starts with the codes of the published one. */
export const draftTaxCodeSet = (body) => api.post(`${BASE}/tax-code-sets`, body);
/** Add a code, or replace the one with the same code: { code, name, supply_category, registry_product_scope, parent_code, description }. */
export const upsertTaxCode = (setId, body) => api.put(`${BASE}/tax-code-sets/${setId}/codes`, body);
export const removeTaxCode = (setId, code) => api.delete(`${BASE}/tax-code-sets/${setId}/codes/${encodeURIComponent(code)}`);
/** action: validate | submit | approve | reject | publish */
export function taxCodeSetAction(id, action, body = {}) {
  return api.post(`${BASE}/tax-code-sets/${id}/${action}`, body);
}
export const listCoverage = ({ cursor } = {}) => api.get(`${REF}/coverage`, { params: { cursor, limit: 200 } });
/** Published reference rates for one jurisdiction on a date: never an amount owed, never an implied 0%. */
export const lookupReferenceRates = ({ jurisdiction_id, as_of }) =>
  api.get(`${REF}/rates`, { params: { jurisdiction_id, as_of: as_of || undefined } });

// ── Phase 7 PR 1: shadow compare (platform) ─────────────────────────────
export const listShadowSelections = () => api.get(`${BASE}/shadow/selections`);
/** Tax lead (TAX_PUBLISHER) with MFA step-up: body carries code / recovery_code on retry. */
export const chooseShadowSelection = (body) => api.post(`${BASE}/shadow/selections`, body);
export const endShadowSelection = (id) => api.post(`${BASE}/shadow/selections/${id}/end`);
export const getShadowAggregate = () => api.get(`${BASE}/shadow/aggregate`);

// ── Phase 7 PR 2: historical regression (attached before approval) ──────
/** kind: rule_pack | rate */
export const getRegression = (kind, id) => api.get(`${BASE}/regression/${kind}/${id}`);
export const runRegression = (kind, id) => api.post(`${BASE}/regression/${kind}/${id}`);

// ── Phase 7 PR 3: daily anomaly checks (aggregate only) ─────────────────
export const listAnomalyRuns = () => api.get(`${BASE}/anomalies`, { params: { limit: 7 } });
