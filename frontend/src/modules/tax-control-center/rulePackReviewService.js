import { api } from "../../service/api";

/** Part 1b (18 Dec): per-rule comments and fixture sign/reject on a draft rule pack. Platform plane only. */
const BASE = "/api/v1/super-admin/tax-registry/rule-packs";

export const getRuleComments = (packId) => api.get(`${BASE}/${packId}/review-comments`);
export const addRuleComment = (packId, body) => api.post(`${BASE}/${packId}/review-comments`, body);
export const getPackFixtures = (packId) => api.get(`${BASE}/${packId}/fixtures`);
/** body: { decision: "sign" | "reject", reason?, code?, recovery_code? } */
export const decideFixture = (packId, fixtureId, body) =>
  api.post(`${BASE}/${packId}/fixtures/${encodeURIComponent(fixtureId)}/decision`, body);
/** Sign the listed pending fixtures together. body: { fixture_ids, reason, code?, recovery_code? }. All or none. */
export const signAllFixtures = (packId, body) => api.post(`${BASE}/${packId}/fixtures/sign-all`, body);
/** The version's sign-off checklist from live data: { items, fixtures, regression_current, regression_problem }. */
export const getRulePackChecklist = (packId) => api.get(`${BASE}/${packId}/checklist`);
