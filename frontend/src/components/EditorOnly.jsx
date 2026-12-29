import { defaultCapabilities } from "../hooks/useCapabilities";
import { getStoredUser } from "../api/client";

/** May this person create or change billing records? The same "billing_document.write" rule the server answers with
 *  (GET /api/v1/me/capabilities). It only decides what is shown: the server checks every request itself. */
export const mayEditBilling = (role = getStoredUser()?.role) => defaultCapabilities(role)["billing_document.write"];

/** Buttons for people who may change billing records. A Finance Approver or auditor reads the page without them, instead of
 *  pressing a button the server refuses (item 120). */
export default function EditorOnly({ children }) {
  return mayEditBilling() ? children : null;
}
