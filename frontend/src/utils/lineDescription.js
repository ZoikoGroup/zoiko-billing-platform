/** Item 395: the text of a new document line for a product. Its Invoice description is written for customers; its Description is
 *  internal and is used only when there is no Invoice description. */
export const lineDescription = (product) => [product?.invoice_description, product?.description, product?.name].map((t) => String(t ?? "").trim()).find(Boolean) || "";
