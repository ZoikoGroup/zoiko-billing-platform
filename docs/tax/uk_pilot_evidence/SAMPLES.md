# Sample documents

Made by `backend/tests/privacy/test_uk_pilot_samples.py` through the real endpoints. Everything in them is made up.
The PDFs are not in the repository; they are written to `docs/tax/uk_pilot_evidence/samples/`, which is git-ignored.

- Made: 2026-12-29 04:36 UTC
- Build (last commit when made): `183b782f27c7b53647dedc09e1fe3c3c56fae241`
- Environment: local, PostgreSQL, Python 3.11.9, Windows
- Test data: the `uk` fixture of `backend/tests/privacy/test_uk_vat_full_check.py`
- Rule pack code hash on every invoice below: `26f2276a61553d458fb902ef5647e0ddf4a06098c86bd7fe8ad4a95e3f7c1c9d`

A PDF holds its creation time, so making the samples again gives other hashes and the same text. A hash identifies
one file only: use it to check that a file somebody sends you is the one described here.

| File | What it is | Invoice | Tax calculation | SHA-256 |
|---|---|---|---|---|
| 01_uk_b2b_saas_invoice.pdf | UK business customer, SaaS (DIG-STD) | INV/2026/00001 | 1 | `881b05413b144f0ca6aa9b36dc4c3a2e3e5f145b38a2058736ebffa1aca96c27` |
| 02_uk_b2c_saas_invoice.pdf | Private person, SaaS (DIG-STD) | INV/2026/00002 | 2 | `5b1ce6e49dc8bb4f5570d58ecb2bbbcc3dd783ee13be2b44635926bfdfd8afc4` |
| 03_uk_b2b_services_invoice.pdf | UK business customer, setup fee (SVC-STD) | INV/2026/00003 | 3 | `611eb8a4f55f6917c83643b6e1f892750f84e5c366289722074a9f6e287088a8` |
| 04_uk_mixed_invoice.pdf | SaaS and setup fee on one invoice | INV/2026/00004 | 4 | `c8d4a6072bd9b269f10225c934d410a9fb0cc4800d88f3f03757b9bbcbfb39c1` |
| 05_full_credit_note.pdf | Full credit of sample 02 | INV/2026/00002 | 2 | `a6ebaee566007cefe393635bd1492ab4020f61534fa2180607d2d9b301e0ab3c` |
| 06_partial_credit_note.pdf | Half of sample 04 credited | INV/2026/00004 | 4 | `4e381653fc62f074db6bbcc8b801796440a421cfcfc3229f1920f01c6685a8df` |
| 07_paid_invoice.pdf | Sample 01 after payment in full | INV/2026/00001 | 1 | `1622163e4328493f29ab709f421fea4cc113054e6000a0ea79c093669304908c` |

There is no receipt PDF in the app. Proof of payment is the receipt email plus the invoice, which then shows PAID.

## Text of each document

Taken from the PDF. `GBP ` is shown as `£`.

### 01_uk_b2b_saas_invoice.pdf

UK business customer, SaaS (DIG-STD).

```text
Zoiko Test UK Ltd
via Zoiko Billing
AMOUNT DUE
£120.00
Payment is due by 28-01-2027
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
Invoice
INV/2026/00001
Currency
GBP
Bill To
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
leeds.buyer.ltd@example.com
VAT No. GB987654321
Issue Date
29-12-2026
Due Date
28-01-2027
Balance Due
£120.00
Description
 Qty
 Unit price
 VAT rate
 Net amount
 VAT
 Total
SaaS
SAAS
 1.00
 £100.00
 20%
 £100.00
 £20.00
 £120.00
Amount in words
One hundred and twenty pounds only
 Subtotal
 £100.00
 Total excluding VAT
 £100.00
 VAT
 £20.00
 Total
 £120.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test UK Ltd via Zoiko Billing
 Zoiko Test UK Ltd
 10 Example Street, London, EC1A 1AA, United Kingdom
 Thank you for your business. This is an automatically generated invoice from Zoiko Test UK Ltd.
```

### 02_uk_b2c_saas_invoice.pdf

Private person, SaaS (DIG-STD).

```text
Zoiko Test UK Ltd
via Zoiko Billing
AMOUNT DUE
£120.00
Payment is due by 28-01-2027
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
Invoice
INV/2026/00002
Currency
GBP
Bill To
Sam Sample
7 Sample Lane, Leeds, LS1 1AA
United Kingdom
sam.sample@example.com
Issue Date
29-12-2026
Due Date
28-01-2027
Balance Due
£120.00
Description
 Qty
 Unit price
 VAT rate
 Net amount
 VAT
 Total
SaaS
SAAS
 1.00
 £100.00
 20%
 £100.00
 £20.00
 £120.00
Amount in words
One hundred and twenty pounds only
 Subtotal
 £100.00
 Total excluding VAT
 £100.00
 VAT
 £20.00
 Total
 £120.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test UK Ltd via Zoiko Billing
 Zoiko Test UK Ltd
 10 Example Street, London, EC1A 1AA, United Kingdom
 Thank you for your business. This is an automatically generated invoice from Zoiko Test UK Ltd.
```

### 03_uk_b2b_services_invoice.pdf

UK business customer, setup fee (SVC-STD).

```text
Zoiko Test UK Ltd
via Zoiko Billing
AMOUNT DUE
£60.00
Payment is due by 28-01-2027
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
Invoice
INV/2026/00003
Currency
GBP
Bill To
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
leeds.buyer.ltd@example.com
VAT No. GB987654321
Issue Date
29-12-2026
Due Date
28-01-2027
Balance Due
£60.00
Description
 Qty
 Unit price
 VAT rate
 Net amount
 VAT
 Total
Setup fee
SETUP-FEE
 1.00
 £50.00
 20%
 £50.00
 £10.00
 £60.00
Amount in words
Sixty pounds only
 Subtotal
 £50.00
 Total excluding VAT
 £50.00
 VAT
 £10.00
 Total
 £60.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test UK Ltd via Zoiko Billing
 Zoiko Test UK Ltd
 10 Example Street, London, EC1A 1AA, United Kingdom
 Thank you for your business. This is an automatically generated invoice from Zoiko Test UK Ltd.
```

### 04_uk_mixed_invoice.pdf

SaaS and setup fee on one invoice.

```text
Zoiko Test UK Ltd
via Zoiko Billing
AMOUNT DUE
£180.00
Payment is due by 28-01-2027
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
Invoice
INV/2026/00004
Currency
GBP
Bill To
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
leeds.buyer.ltd@example.com
VAT No. GB987654321
Issue Date
29-12-2026
Due Date
28-01-2027
Balance Due
£180.00
Description
 Qty
 Unit price
 VAT rate
 Net amount
 VAT
 Total
SaaS
SAAS
 1.00
 £100.00
 20%
 £100.00
 £20.00
 £120.00
Setup fee
SETUP-FEE
 1.00
 £50.00
 20%
 £50.00
 £10.00
 £60.00
Amount in words
One hundred and eighty pounds only
 Subtotal
 £150.00
 Total excluding VAT
 £150.00
 VAT
 £30.00
 Total
 £180.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test UK Ltd via Zoiko Billing
 Zoiko Test UK Ltd
 10 Example Street, London, EC1A 1AA, United Kingdom
 Thank you for your business. This is an automatically generated invoice from Zoiko Test UK Ltd.
```

### 05_full_credit_note.pdf

Full credit of sample 02.

```text
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
 Credit Note CN/2026/00001
Bill To:
Sam Sample
7 Sample Lane, Leeds, LS1 1AA
United Kingdom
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
VAT rate
Net amount
VAT
Total
SaaS
1
20%
£100.00
£20.00
£120.00
Total credited excluding VAT
£100.00
VAT credited
£20.00
Total credited
£120.00
Notes
Service cancelled
Zoiko Test UK Ltd via Zoiko Billing
Zoiko Test UK Ltd
10 Example Street, London, EC1A 1AA, United Kingdom
```

### 06_partial_credit_note.pdf

Half of sample 04 credited.

```text
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
 Credit Note CN/2026/00002
Bill To:
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
leeds.buyer.ltd@example.com
VAT No. GB987654321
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
VAT rate
Net amount
VAT
Total
SaaS
50% of 1
20%
£50.00
£10.00
£60.00
Setup fee
50% of 1
20%
£25.00
£5.00
£30.00
Total credited excluding VAT
£75.00
VAT credited
£15.00
Total credited
£90.00
Notes
Service cancelled
Zoiko Test UK Ltd via Zoiko Billing
Zoiko Test UK Ltd
10 Example Street, London, EC1A 1AA, United Kingdom
```

### 07_paid_invoice.pdf

Sample 01 after payment in full.

```text
PAID
Zoiko Test UK Ltd
via Zoiko Billing
AMOUNT DUE
£0.00
Payment is due by 28-01-2027
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
Invoice
INV/2026/00001
Currency
GBP
Bill To
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
leeds.buyer.ltd@example.com
VAT No. GB987654321
Issue Date
29-12-2026
Due Date
28-01-2027
Balance Due
£0.00
Description
 Qty
 Unit price
 VAT rate
 Net amount
 VAT
 Total
SaaS
SAAS
 1.00
 £100.00
 20%
 £100.00
 £20.00
 £120.00
Amount in words
One hundred and twenty pounds only
 Subtotal
 £100.00
 Total excluding VAT
 £100.00
 VAT
 £20.00
 Total
 £120.00
 Amount Paid
 £120.00
 Balance Due
 £0.00
Terms & Conditions
- Payment is due within the terms stated on this invoice.
- Please include the invoice number with all payments.
- Queries about this invoice should be directed to the sender's billing contact.
 Authorized Signatory
 Zoiko Test UK Ltd via Zoiko Billing
 Zoiko Test UK Ltd
 10 Example Street, London, EC1A 1AA, United Kingdom
 Thank you for your business. This is an automatically generated invoice from Zoiko Test UK Ltd.
```

### Payment receipt email for sample 07

Subject: Payment received by Zoiko Test UK Ltd

```text
Review the payment, refund, dispute, or reconciliation status. Zoiko Billing Payment Received Dear Leeds Buyer Ltd, We have received your payment to Zoiko Test UK Ltd. Here are the details: Payment Number PAY-00001 Payment Date 2026-12-29 Amount GBP 120.00 Thank you for your payment. If you have any questions regarding this transaction, please contact us. View receipt Zoiko Test UK Ltd — VAT no. GB123456789, 10 Example Street, London, EC1A 1AA, United Kingdom This is an automated billing message sent by Zoiko Test UK Ltd.
```
