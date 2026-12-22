import { api } from "./api";

/** P1-7 accounting export (Org Admin). Own organization only; the backend enforces it. */
const B = "/billing/accounting-export";
export const listExportTargets = () => api.get(`${B}/targets`);
export const getExportContext = () => api.get(`${B}/context`);
/** Who downloaded which export file and when (a download is not a ZoikoSuite run). */
export const listExportDownloads = () => api.get(`${B}/downloads`);
export const listExportBatches = (limit = 50) => api.get(`${B}/batches`, { params: { limit } });
export const runExport = (body) => api.post(`${B}/batches`, body);
/** Tenant JSON file download: the body is the document (audit-logged server side); nothing is written on the server. */
export const downloadExportJson = (body) => api.post(`${B}/download`, body);
/** Versioned CSV+JSON package (ZIP with a manifest). Returns the raw response: a blob, or JSON when the period is empty. */
export const downloadExportPackage = (body) => api.post(`${B}/v2/download`, body, { responseType: "blob" });
/** ZoikoSuite quarantine (read only) and the MFA redrive of an eligible item. Nothing is sent: the connection refuses. */
export const getZoikoSuiteQueue = () => api.get(`${B}/zoikosuite/queue`);
export const redriveZoikoSuiteException = (id, body) => api.post(`${B}/zoikosuite/exceptions/${id}/redrive`, body);
