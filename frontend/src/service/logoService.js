import { api } from "./api";

/** A logo as a file (item 312). `kind`: "company" (General) or "invoice" (Invoicing). The server checks and stores it. */
export const uploadLogo = (kind, file) => {
  const body = new FormData();
  body.append("file", file);
  return api.post(`/api/v1/logos/${kind}`, body);
};
export const removeLogo = (kind) => api.delete(`/api/v1/logos/${kind}`);

/** Is this address a picture uploaded here, and not a link somebody typed? */
export const isUploadedLogo = (url) => /\/api\/v1\/public\/logos\/[A-Za-z0-9_-]+/.test(url || "");
