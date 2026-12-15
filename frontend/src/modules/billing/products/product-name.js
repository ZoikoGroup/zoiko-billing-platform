// Product name rules, shared by the create/edit form. Mirrors the backend
// (schemas.py PRODUCT_NAME_RE): starts with a letter or digit (any script),
// then letters, digits, spaces and - _ . , & ( ) / + ' # : %.
// Anything else (@, <, >, {, }, |, $, *, ...) is rejected with a message
// naming the offending characters, as the user types.
export const PRODUCT_NAME_MAX = 255;
export const PRODUCT_NAME_ALLOWED_HINT = "letters, numbers, spaces and - _ . , & ( ) / + ' # : %";

const ALLOWED_CHAR = /[\p{L}\p{M}\p{N}\s\-_.,&()/+'#:%]/u;
const FIRST_CHAR = /^[\p{L}\p{N}]/u;

export function productNameError(name) {
  const value = String(name ?? "").trim();
  if (!value) return "Product name is required";
  if (value.length > PRODUCT_NAME_MAX) return `Product name must be ${PRODUCT_NAME_MAX} characters or fewer`;
  const bad = [...new Set([...value].filter((ch) => !ALLOWED_CHAR.test(ch)))];
  if (bad.length) {
    return `Product name can't contain ${bad.map((c) => `"${c}"`).join(", ")}. Use ${PRODUCT_NAME_ALLOWED_HINT}.`;
  }
  if (!FIRST_CHAR.test(value)) return "Product name must start with a letter or number";
  return null;
}
