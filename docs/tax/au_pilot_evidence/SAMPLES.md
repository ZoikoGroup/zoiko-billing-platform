# Sample documents

Made by `backend/tests/privacy/test_au_pilot_samples.py` through the real endpoints. The companies, people and
sales are made up. The seller's ABN is made up; the buyer's is the worked example on the ABR's own page (AU-09).
The PDFs are not in the repository; they are written to `docs/tax/au_pilot_evidence/samples/`, which is git-ignored.

- Made: 2026-12-29 06:14 UTC
- Build (last commit when made): `687833e388679fdd37aadea210f7e119f24914f3`
- Environment: local, PostgreSQL, Python 3.14.6, Windows
- Test data: the `au` fixture of `backend/tests/privacy/test_au_pilot_evidence.py`
- Rule pack code hash on every invoice below: `6268210730fa945de22c2f67ab77f5deb49c113ac538f26561bb22d13cecace8`

A PDF holds its creation time, so making the samples again gives other hashes and the same text. A hash identifies
one file only: use it to check that a file somebody sends you is the one described here.

| File | What it is | Invoice | Tax calculation | SHA-256 |
|---|---|---|---|---|
| 01_au_b2b_saas_tax_invoice.pdf | Business customer with an ABN, SaaS (DIG-STD) | INV/2026/00001 | 1 | `77b882a5d7c58b5dbab2156a9b34ff854b6cc37aa0bb2ef7d10b816dae66f12c` |
| 02_au_b2c_saas_tax_invoice.pdf | Private person, SaaS (DIG-STD) | INV/2026/00002 | 2 | `ed96a4a00dabdf8bda8aba8a7123b91b5528eaee2cbc37c4dec1c5cd2ced3238` |
| 03_au_services_tax_invoice.pdf | Business customer, setup fee (SVC-STD) | INV/2026/00003 | 3 | `b744d2bd43fa6042a185c95460667f3a9ac0a1d742c331d41a314531710bc159` |
| 04_au_mixed_tax_invoice.pdf | SaaS and setup fee on one invoice | INV/2026/00004 | 4 | `e0f0c8fd789dcd6b87910581804a43986fa494d6dfe5e4615c9f85cf5188283d` |
| 05_full_adjustment_note_credit.pdf | Full credit of sample 02 | INV/2026/00002 | 2 | `30b160a7981601e8aed8a0267f38749ba4a6293a6cd515762dae31b5bbefdc76` |
| 06_partial_adjustment_note_credit.pdf | Half of sample 04 credited | INV/2026/00004 | 4 | `19d176701d21407a6d0fe5ce0661462cd721bcb64cc9f692ac42582d21d9def9` |
| 07_adjustment_note_debit.pdf | A$20.00 more on sample 03 | INV/2026/00003 | 3 | `6d223c8ff5a911289cd7506ddd03a6aae486330f3b9c94e4c9ffaefc8b779dc5` |
| 08_paid_tax_invoice.pdf | Sample 01 after payment in full | INV/2026/00001 | 1 | `4667621921dc4c1dafee8f263fb89bcf754b04d75872759565ef3b00c6dcdc6c` |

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
One hundred and ten Australian dollars only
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
One hundred and ten Australian dollars only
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
Fifty-five Australian dollars only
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
One hundred and sixty-five Australian dollars only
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
Full credit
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
1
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
Partial credit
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
50% of 1
10%
AUD 50.00
AUD 5.00
AUD 55.00
Setup fee
50% of 1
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
One hundred and ten Australian dollars only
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
