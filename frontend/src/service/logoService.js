import { api } from "./api";
import { API_BASE_URL } from "../config/apiBase";

/** A logo as a file (item 312). `kind`: "company" (General) or "invoice" (Invoicing). The server checks and stores it. */
export const uploadLogo = (kind, file) => {
  const body = new FormData();
  body.append("file", file);
  return api.post(`/api/v1/logos/${kind}`, body);
};
/** The logo in use: { uploaded, url, width, height }. 200 with and without one. */
export const getLogo = (kind) => api.get(`/api/v1/logos/${kind}`);
export const removeLogo = (kind) => api.delete(`/api/v1/logos/${kind}`);

/** Could this be one of our logo addresses, whatever the domain? Then the server is asked (LogoField). */
export const looksLikeLogo = (url) => /\/api\/v1\/public\/logos\/[A-Za-z0-9_-]+/.test(url || "");

const hostOf = (url) => { try { return new URL(url).hostname; } catch { return ""; } };
const sibling = (host) => (host.startsWith("app.") ? `api.${host.slice(4)}` : host.startsWith("api.") ? `app.${host.slice(4)}` : host);

/** Is this address a picture uploaded here, and not a link somebody typed? Only on the app's or the API's own domain (item 330);
 *  the server decides the same way (backend app/core/logo_address.py). */
export const isUploadedLogo = (url, page = window.location.origin, apiBase = API_BASE_URL) => {
  const host = hostOf(url);
  const ours = [page, apiBase].map(hostOf).filter(Boolean);
  return ours.some((h) => h === host || sibling(h) === host) && /^\/api\/v1\/public\/logos\/[A-Za-z0-9_-]+$/.test(new URL(url).pathname);
};
