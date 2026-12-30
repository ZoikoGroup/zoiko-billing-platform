import { api } from "../../service/api";

/** Launching a country and its pilot with less typing (items 237 to 246). Reads and pre-fills; nothing here approves or publishes. */
const T = "/api/v1/super-admin/tax-registry";
const P = "/api/v1/super-admin/tax-certification/pilot";
const c = encodeURIComponent;
const upload = (url, file) => { const f = new FormData(); f.append("file", file); return api.post(url, f); };

export const getGateFill = (params) => api.get(`${T}/gate-fill`, { params });
export const getDraftAll = (country) => api.get(`${T}/draft-all/${c(country)}`);
export const draftAll = (country, transaction_classes) => api.post(`${T}/draft-all`, { country, transaction_classes });
export const listManifests = () => api.get(`${T}/source-manifests`);
export const getManifest = (id) => api.get(`${T}/source-manifests/${id}`);
export const uploadManifest = (file) => upload(`${T}/source-manifests`, file);
export const decideManifest = (id, confirm, reason) => api.post(`${T}/source-manifests/${id}/decide`, { confirm, ...(reason ? { reason } : {}) });
export const readGoldenFile = (packId, file) => upload(`${T}/rule-packs/${packId}/golden-file`, file);
export const getRateHints = (revisionId) => api.get(`${T}/source-revisions/${revisionId}/rate-hints`);
export const getCountryProgress = () => api.get(`${T}/country-progress`);
export const getDrills = (country) => api.get(`${T}/pause-drills/${c(country)}`);
export const startDrill = (country, body) => api.post(`${T}/pause-drills/${c(country)}`, body);
export const stepDrill = (id, step, body = {}) => api.post(`${T}/pause-drills/runs/${id}/${c(step)}`, body);
export const stopDrill = (id, reason) => api.post(`${T}/pause-drills/runs/${id}/stop`, { reason });
export const getGoNoGo = (country) => api.get(`${P}/${c(country)}/go-no-go`);
export const signGate = (country, gate, body) => api.post(`${P}/${c(country)}/go-no-go/${c(gate)}/sign`, body);
export const exportGoNoGo = (country, format) => api.get(`${P}/${c(country)}/go-no-go/export`, { params: { format }, responseType: "blob" });
