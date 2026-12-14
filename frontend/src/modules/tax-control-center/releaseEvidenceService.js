import { api } from "../../service/api";

const B = "/api/v1/super-admin/tax-certification";
// Release evidence (Part B): read-only; every export is audited on the server.
export const getGateEvidence = () => api.get(`${B}/gate-evidence`);
export const getReleaseEvidence = (scopeId) => api.get(`${B}/scopes/${encodeURIComponent(scopeId)}/release-evidence`);
