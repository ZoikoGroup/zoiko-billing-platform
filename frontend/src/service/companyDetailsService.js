import { api } from "./api";

// Item 382: details that differ between My Organization, Billing Settings and the company record, and the one save that settles them.
export const getCompanyDetails = () => api.get("/api/organizations/me/company-details");
export const chooseCompanyDetails = (body) => api.post("/api/organizations/me/company-details", body);

// The boxes of Billing Settings that hold the shared company details. Only an Organization Admin changes them (the server checks it too).
export const SHARED_SETTINGS = ["company_name", "billing_phone", "website", "address_line1", "address_line2", "city", "state", "postal_code", "country",
  "tax_number", "business_registration_number", "vat_number", "gst_number"];
