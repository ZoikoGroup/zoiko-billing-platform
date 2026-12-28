/** What the tax is called for the company that issues the document: "GST" for an Australian company, otherwise "VAT"
 *  (the word these screens have always used). Wording only: no tax is worked out here. */
export const taxWordFor = (sellerEntity) =>
  (String(sellerEntity?.country_code || "").toUpperCase() === "AU" ? "GST" : "VAT");
