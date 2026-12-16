import { api } from "../../service/api";

// Zoiko's confirmation of a tenant's move from legacy to governed tax (17 Dec 2026). Redacted cards; the decision needs MFA.
export const listRegimeMigrationCards = () => api.get("/api/v1/super-admin/tenant-tax-approvals/regime-migrations");
export const decideRegimeMigration = (id, approve, body = {}) => api.post(`/api/v1/tax/regime-migrations/${id}/${approve ? "confirm" : "decline"}`, body);
