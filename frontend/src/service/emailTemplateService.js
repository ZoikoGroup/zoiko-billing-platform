import { api } from "./api";

// Super Admin "Email templates" page (24 Dec 2026): every ZB-* email template and its on/off switch.
// GET is read-only for staff who can read email delivery; switching is Platform Administrators only, reason required,
// and refused for security templates (ZB-SEC-*).
export const listEmailTemplates = () => api.get("/api/super-admin/email-templates");

export const previewEmailTemplate = (templateId) =>
  api.get(`/api/super-admin/email-templates/${encodeURIComponent(templateId)}/preview`);

// factor: { code } or { recovery_code } from the step-up prompt (not needed while staff MFA is switched off on the server).
export const toggleEmailTemplate = (templateId, enabled, reason, factor = {}) =>
  api.post(`/api/super-admin/email-templates/${encodeURIComponent(templateId)}/toggle`, { enabled, reason, ...factor });

export const emailTemplateHref = (templateId) => `/super-admin/email-templates?template=${encodeURIComponent(templateId)}`;
