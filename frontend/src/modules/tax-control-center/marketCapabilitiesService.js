import { api } from "../../service/api";

// Market capability registry (Task 13): every country x capability with its state. Read-only.
export const getMarketCapabilities = (country) =>
  api.get(`/api/v1/super-admin/tax-certification/market-capabilities${country ? `?country=${encodeURIComponent(country)}` : ""}`);
