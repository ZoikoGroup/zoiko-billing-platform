import { api } from "../../service/api";

/** Item 300: every company's place in the seven steps of Set up a country, with who has the next one. Read-only. */
export const getCompaniesSetup = () => api.get("/api/v1/tax/country-setup/companies");
