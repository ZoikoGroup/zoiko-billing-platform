# Sample documents

Made by `backend/tests/privacy/test_au_pilot_samples.py` through the real endpoints. The companies, people and
sales are made up. The seller's ABN is made up; the buyer's is the worked example on the ABR's own page (AU-09).
The PDFs are not in the repository; they are written to `docs/tax/au_pilot_evidence/samples/`, which is git-ignored.

- Made: 2026-12-29 05:00 UTC
- Build (last commit when made): `2007e62c383b2d1cf27ac150d83c7ab2f0fde80a`
- Environment: local, PostgreSQL, Python 3.14.6, Windows
- Test data: the `au` fixture of `backend/tests/privacy/test_au_pilot_evidence.py`
- Rule pack code hash on every invoice below: `6268210730fa945de22c2f67ab77f5deb49c113ac538f26561bb22d13cecace8`

A PDF holds its creation time, so making the samples again gives other hashes and the same text. A hash identifies
one file only: use it to check that a file somebody sends you is the one described here.

| File | What it is | Invoice | Tax calculation | SHA-256 |
|---|---|---|---|---|
| 01_au_b2b_saas_tax_invoice.pdf | Business customer with an ABN, SaaS (DIG-STD) | INV/2026/00001 | 1 | `e389156c95cf541271fd4f2623e87da0e2aa7f2142cdf341577bb04f22ef2017` |
| 02_au_b2c_saas_tax_invoice.pdf | Private person, SaaS (DIG-STD) | INV/2026/00002 | 2 | `b243fdc99395e37cb15b007ed57b88b82984e075fe2d591fae2013385259ba8b` |
| 03_au_services_tax_invoice.pdf | Business customer, setup fee (SVC-STD) | INV/2026/00003 | 3 | `f43301696342a38bf21ed289024ce042eea9a762d8a9809e8490553961415518` |
| 04_au_mixed_tax_invoice.pdf | SaaS and setup fee on one invoice | INV/2026/00004 | 4 | `fff24cb371c1d9849fc0d97cdb0f9fb701ff08a3697d0a1c43619e9edd53faaf` |
| 05_full_adjustment_note_credit.pdf | Full credit of sample 02 | INV/2026/00002 | 2 | `67d90a345c34bb96e5e61ea9364a7a029c3a09db6dd73f2dae3e7295bfefc580` |
| 06_partial_adjustment_note_credit.pdf | Half of sample 04 credited | INV/2026/00004 | 4 | `55f6364e533498bde81b386115ec6694ac78cab8bffb84304797174bd3c13dc2` |
| 07_adjustment_note_debit.pdf | A$20.00 more on sample 03 | INV/2026/00003 | 3 | `64cd846309bdbee3c8ab776b537ee481a3c0e9693ca2c01b3cdff6fcf8c70cea` |
| 08_paid_tax_invoice.pdf | Sample 01 after payment in full | INV/2026/00001 | 1 | `53a1a82fd50891749d678a61e4c639a85eafb6b38e334d03219e584f3958bd50` |

## Text of each document

Taken from the PDF.

### 01_au_b2b_saas_tax_invoice.pdf

Business customer with an ABN, SaaS (DIG-STD).

```text
Zoiko Test Australia Pty Ltd
via Zoiko Billing
AMOUNT DUE
AUD 110.00
Payment is due by 28-01-2027
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
Tax Invoice
INV/2026/00001
PO Number
N/A
Currency
AUD
Bill To
Melbourne Buyer Pty Ltd
5 Sample Road, Melbourne 3000
Australia
melbourne.buyer.pty.ltd@example.com
ABN 51 824 753 556
Issue Date
29-12-2026
Due Date
28-01-2027
Payment Terms
N/A
Balance Due
AUD 110.00
Description
 Qty
 Unit price
 GST rate
 Net amount
 GST
 Total
SaaS
SAAS
 1.00
 AUD 100.00
 10%
 AUD 100.00
 AUD 10.00
 AUD 110.00
Amount in words
AUD One Hundred Ten Only
 Subtotal
 AUD 100.00
 Total excluding GST
 AUD 100.00
 GST
 AUD 10.00
 Total
 AUD 110.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test Australia Pty Ltd via Zoiko Billing
 Zoiko Test Australia Pty Ltd
 10 Example Street, Sydney, NSW, 2000, Australia
 Thank you for your business. This is an automatically generated tax invoice from Zoiko Test Australia Pty Ltd.
```

### 02_au_b2c_saas_tax_invoice.pdf

Private person, SaaS (DIG-STD).

```text
Zoiko Test Australia Pty Ltd
via Zoiko Billing
AMOUNT DUE
AUD 110.00
Payment is due by 28-01-2027
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
Tax Invoice
INV/2026/00002
PO Number
N/A
Currency
AUD
Bill To
Sam Sample
5 Sample Road, Brisbane 4000
Australia
sam.sample@example.com
Issue Date
29-12-2026
Due Date
28-01-2027
Payment Terms
N/A
Balance Due
AUD 110.00
Description
 Qty
 Unit price
 GST rate
 Net amount
 GST
 Total
SaaS
SAAS
 1.00
 AUD 100.00
 10%
 AUD 100.00
 AUD 10.00
 AUD 110.00
Amount in words
AUD One Hundred Ten Only
 Subtotal
 AUD 100.00
 Total excluding GST
 AUD 100.00
 GST
 AUD 10.00
 Total
 AUD 110.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test Australia Pty Ltd via Zoiko Billing
 Zoiko Test Australia Pty Ltd
 10 Example Street, Sydney, NSW, 2000, Australia
 Thank you for your business. This is an automatically generated tax invoice from Zoiko Test Australia Pty Ltd.
```

### 03_au_services_tax_invoice.pdf

Business customer, setup fee (SVC-STD).

```text
Zoiko Test Australia Pty Ltd
via Zoiko Billing
AMOUNT DUE
AUD 55.00
Payment is due by 28-01-2027
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
Tax Invoice
INV/2026/00003
PO Number
N/A
Currency
AUD
Bill To
Melbourne Buyer Pty Ltd
5 Sample Road, Melbourne 3000
Australia
melbourne.buyer.pty.ltd@example.com
ABN 51 824 753 556
Issue Date
29-12-2026
Due Date
28-01-2027
Payment Terms
N/A
Balance Due
AUD 55.00
Description
 Qty
 Unit price
 GST rate
 Net amount
 GST
 Total
Setup fee
SETUP-FEE
 1.00
 AUD 50.00
 10%
 AUD 50.00
 AUD 5.00
 AUD 55.00
Amount in words
AUD Fifty Five Only
 Subtotal
 AUD 50.00
 Total excluding GST
 AUD 50.00
 GST
 AUD 5.00
 Total
 AUD 55.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test Australia Pty Ltd via Zoiko Billing
 Zoiko Test Australia Pty Ltd
 10 Example Street, Sydney, NSW, 2000, Australia
 Thank you for your business. This is an automatically generated tax invoice from Zoiko Test Australia Pty Ltd.
```

### 04_au_mixed_tax_invoice.pdf

SaaS and setup fee on one invoice.

```text
Zoiko Test Australia Pty Ltd
via Zoiko Billing
AMOUNT DUE
AUD 165.00
Payment is due by 28-01-2027
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
Tax Invoice
INV/2026/00004
PO Number
N/A
Currency
AUD
Bill To
Melbourne Buyer Pty Ltd
5 Sample Road, Melbourne 3000
Australia
melbourne.buyer.pty.ltd@example.com
ABN 51 824 753 556
Issue Date
29-12-2026
Due Date
28-01-2027
Payment Terms
N/A
Balance Due
AUD 165.00
Description
 Qty
 Unit price
 GST rate
 Net amount
 GST
 Total
SaaS
SAAS
 1.00
 AUD 100.00
 10%
 AUD 100.00
 AUD 10.00
 AUD 110.00
Setup fee
SETUP-FEE
 1.00
 AUD 50.00
 10%
 AUD 50.00
 AUD 5.00
 AUD 55.00
Amount in words
AUD One Hundred Sixty Five Only
 Subtotal
 AUD 150.00
 Total excluding GST
 AUD 150.00
 GST
 AUD 15.00
 Total
 AUD 165.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test Australia Pty Ltd via Zoiko Billing
 Zoiko Test Australia Pty Ltd
 10 Example Street, Sydney, NSW, 2000, Australia
 Thank you for your business. This is an automatically generated tax invoice from Zoiko Test Australia Pty Ltd.
```

### 05_full_adjustment_note_credit.pdf

Full credit of sample 02.

```text
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
 Adjustment Note
 Credit note CN/2026/00001
Bill To:
Sam Sample
5 Sample Road, Brisbane 4000
Australia
sam.sample@example.com
Issue Date
December 29, 2026
Type
Partial Credit
Status
Issued
Against invoice
INV/2026/00002 dated December 29, 2026
Description
Qty
GST rate
Net amount
GST
Total
SaaS
10%
AUD 100.00
AUD 10.00
AUD 110.00
Total credited excluding GST
AUD 100.00
GST credited
AUD 10.00
Total credited
AUD 110.00
Notes
Service cancelled
Zoiko Test Australia Pty Ltd via Zoiko Billing
Zoiko Test Australia Pty Ltd
10 Example Street, Sydney, NSW, 2000, Australia
```

### 06_partial_adjustment_note_credit.pdf

Half of sample 04 credited.

```text
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
 Adjustment Note
 Credit note CN/2026/00002
Bill To:
Melbourne Buyer Pty Ltd
5 Sample Road, Melbourne 3000
Australia
melbourne.buyer.pty.ltd@example.com
ABN 51 824 753 556
Issue Date
December 29, 2026
Type
Partial Credit
Status
Issued
Against invoice
INV/2026/00004 dated December 29, 2026
Description
Qty
GST rate
Net amount
GST
Total
SaaS
10%
AUD 50.00
AUD 5.00
AUD 55.00
Setup fee
10%
AUD 25.00
AUD 2.50
AUD 27.50
Total credited excluding GST
AUD 75.00
GST credited
AUD 7.50
Total credited
AUD 82.50
Notes
Service cancelled
Zoiko Test Australia Pty Ltd via Zoiko Billing
Zoiko Test Australia Pty Ltd
10 Example Street, Sydney, NSW, 2000, Australia
```

### 07_adjustment_note_debit.pdf

A$20.00 more on sample 03.

```text
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
 Adjustment Note
 Debit note DN/2026/00001
Bill To:
Melbourne Buyer Pty Ltd
5 Sample Road, Melbourne 3000
Australia
melbourne.buyer.pty.ltd@example.com
ABN 51 824 753 556
Issue Date
December 29, 2026
Status
Issued
Original invoice
INV/2026/00003
Original invoice date
December 29, 2026
Description
Qty
GST rate
Net amount
GST
Total
Setup fee
1
10%
AUD 20.00
AUD 2.00
AUD 22.00
Total added excluding GST
AUD 20.00
GST added
AUD 2.00
Total added
AUD 22.00
Notes
Extra usage billed
Zoiko Test Australia Pty Ltd via Zoiko Billing
Zoiko Test Australia Pty Ltd
10 Example Street, Sydney, NSW, 2000, Australia
```

### 08_paid_tax_invoice.pdf

Sample 01 after payment in full.

```text
PAID
Zoiko Test Australia Pty Ltd
via Zoiko Billing
AMOUNT DUE
AUD 0.00
Payment is due by 28-01-2027
Zoiko Test Australia Pty Ltd
10 Example Street
Sydney, NSW, 2000
Australia
ABN 80 000 000 001
Tax Invoice
INV/2026/00001
PO Number
N/A
Currency
AUD
Bill To
Melbourne Buyer Pty Ltd
5 Sample Road, Melbourne 3000
Australia
melbourne.buyer.pty.ltd@example.com
ABN 51 824 753 556
Issue Date
29-12-2026
Due Date
28-01-2027
Payment Terms
N/A
Balance Due
AUD 0.00
Description
 Qty
 Unit price
 GST rate
 Net amount
 GST
 Total
SaaS
SAAS
 1.00
 AUD 100.00
 10%
 AUD 100.00
 AUD 10.00
 AUD 110.00
Amount in words
AUD One Hundred Ten Only
 Subtotal
 AUD 100.00
 Total excluding GST
 AUD 100.00
 GST
 AUD 10.00
 Total
 AUD 110.00
 Amount Paid
 AUD 110.00
 Balance Due
 AUD 0.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test Australia Pty Ltd via Zoiko Billing
 Zoiko Test Australia Pty Ltd
 10 Example Street, Sydney, NSW, 2000, Australia
 Thank you for your business. This is an automatically generated tax invoice from Zoiko Test Australia Pty Ltd.
```
