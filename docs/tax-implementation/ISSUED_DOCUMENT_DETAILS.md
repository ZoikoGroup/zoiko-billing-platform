# Details kept with issued documents (item 358)

When an invoice, credit note or debit note is issued, the seller's details, the customer's details and the logo are saved with it, in the same transaction. If they can't be saved, the document is not issued. Its PDF, its emails and the public invoice page always use the saved details. Drafts, and documents issued before this change, read today's details.

## What is saved

| Table | Holds |
|---|---|
| `document_issuer_snapshots` | One row per document. Seller: names, address, tax and registration numbers, email, phone, website, tax label, footer, terms, layout and date settings, and whether an Australian company was registered for GST. Customer: name, addresses, email, phone, tax numbers. Both encrypted. |
| `document_logo_files` | Each logo picture once per organization. |

Still today's on purpose: the address an email is sent to, where a reply goes, and how to pay.

A logo that is only a link is fetched when the document is issued, for at most 5 seconds. A dead link never stops an invoice: the document prints without a logo, and stays that way.

## Kept, and private

- The database refuses every change and delete in both tables, also during an erasure request.
- An organization with a row in either table can't be deleted. It can be deactivated.
- The list of these tables is `backend/app/modules/billing/issued_document_retention.json`. Entries are only added; CI fails if one is removed.
- No end date is set. How long issued documents must be kept is for the Tax Lead to decide.
- **Encryption key:** saved details are never rewritten, so after a change of `TAX_IDENTIFIER_ENCRYPTION_KEY` the old key must stay in `TAX_IDENTIFIER_ENCRYPTION_KEY_PREVIOUS`. Without it the documents can't be opened. They never fall back to today's details.

## Undoing it

1. Set `ISSUED_DOCUMENTS_READ_LIVE=true` and restart. Documents read today's details again; details are still saved.
2. A downgrade drops both tables. It refuses while they hold any document. After a backup: `alembic -x drop_issued_snapshots=yes downgrade a1c5e9d3b7f2`.

## India: to agree before it is switched on

Details are saved for Indian companies too, but their documents still read today's. To switch it on, `Issued.reads_live` in `backend/app/modules/billing/services/issued_details.py` has to go. To agree first:

1. `in_gst_document.py` gets the company from `uk_vat_document._entity`, so it would receive the saved company: legal name, address, State and GSTIN of the day of issue.
2. The buyer's GSTIN already comes from the tax result; the buyer's name and address would come from the saved customer.
3. `test_india_documents.py` takes the VAT number off its borrowed UK company after issuing. That has to happen before issuing instead; until then `tests/privacy/conftest.py` lets that file read today's details.
4. The HSN/SAC and product codes in the item table are read from the product each time, also for an issued invoice (item 365). Agree whether they should be saved with the invoice as well.

## Names that are not names (item 366)

"NA", "N/A", "Test", "Company", "Your company" or fewer than 3 characters count as missing: the organization's name is used, and saved with the document. A document issued before this keeps the name it was saved with.
