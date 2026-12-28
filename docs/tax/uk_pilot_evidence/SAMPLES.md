# Sample documents

Made by `backend/tests/privacy/test_uk_pilot_samples.py` through the real endpoints. Everything in them is made up.
The PDFs are not in the repository; they are written to `docs/tax/uk_pilot_evidence/samples/`, which is git-ignored.

- Made: 2026-12-28 13:08 UTC
- Build (last commit when made): `a5f160c1b1c7771bcd75ed94a39f077596cab548`
- Environment: local, PostgreSQL, Python 3.11.9, Windows
- Test data: the `uk` fixture of `backend/tests/privacy/test_uk_vat_full_check.py`
- Rule pack code hash on every invoice below: `26f2276a61553d458fb902ef5647e0ddf4a06098c86bd7fe8ad4a95e3f7c1c9d`

A PDF holds its creation time, so making the samples again gives other hashes and the same text. A hash identifies
one file only: use it to check that a file somebody sends you is the one described here.

| File | What it is | Invoice | Tax calculation | SHA-256 |
|---|---|---|---|---|
| 01_uk_b2b_saas_invoice.pdf | UK business customer, SaaS (DIG-STD) | INV/2026/00001 | 1 | `642c217e8c221a7b8bebe56b4c9745b3c22277e3c7680dcf3806ba6197b57960` |
| 02_uk_b2c_saas_invoice.pdf | Private person, SaaS (DIG-STD) | INV/2026/00002 | 2 | `bdfe25e0bf6026102845f065086880f085ee1cbae7e9944c50e98027cbaa360d` |
| 03_uk_b2b_services_invoice.pdf | UK business customer, setup fee (SVC-STD) | INV/2026/00003 | 3 | `57ffbe997ebc48cece7aada61f9c5d01925a2d8679eda2e017e767c513415343` |
| 04_uk_mixed_invoice.pdf | SaaS and setup fee on one invoice | INV/2026/00004 | 4 | `e827a95927acbbb9eed5d90793715ce86a9178d7c861ba54a57864f44f2eeafa` |
| 05_full_credit_note.pdf | Full credit of sample 02 | INV/2026/00002 | 2 | `588e11eda37fc8a0c69084036a14329a139ba771486585836914d95b5c7d0eab` |
| 06_partial_credit_note.pdf | Half of sample 04 credited | INV/2026/00004 | 4 | `9145150071ef2ec5165ba28bab2fc78cabaa7f97c7c5faab6e4df0329adb0751` |
| 07_paid_invoice.pdf | Sample 01 after payment in full | INV/2026/00001 | 1 | `bdc64e4244a7fbc28eb0ecb8d990b883306cce67c73976536b2ce63e1abdb393` |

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
Payment is due by 27-01-2027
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
28-12-2026
Due Date
27-01-2027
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
£One Hundred Twenty Only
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
Payment is due by 27-01-2027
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
28-12-2026
Due Date
27-01-2027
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
£One Hundred Twenty Only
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
Payment is due by 27-01-2027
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
28-12-2026
Due Date
27-01-2027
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
£Sixty Only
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
Payment is due by 27-01-2027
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
28-12-2026
Due Date
27-01-2027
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
£One Hundred Eighty Only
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
December 28, 2026
Type
Partial Credit
Status
Issued
Against invoice
INV/2026/00002 dated December 28, 2026
Description
Qty
VAT rate
Net amount
VAT
Total
SaaS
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
December 28, 2026
Type
Partial Credit
Status
Issued
Against invoice
INV/2026/00004 dated December 28, 2026
Description
Qty
VAT rate
Net amount
VAT
Total
SaaS
20%
£50.00
£10.00
£60.00
Setup fee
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
Payment is due by 27-01-2027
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
28-12-2026
Due Date
27-01-2027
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
£One Hundred Twenty Only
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
Review the payment, refund, dispute, or reconciliation status. Zoiko Billing Payment Received Dear Leeds Buyer Ltd, We have received your payment to Zoiko Test UK Ltd. Here are the details: Payment Number PAY-00001 Payment Date 2026-12-28 Amount GBP 120.00 Payment Method Thank you for your payment. If you have any questions regarding this transaction, please contact us. View receipt Zoiko Test UK Ltd — VAT no. GB123456789, 10 Example Street, London, EC1A 1AA, United Kingdom This is an automated billing message sent by Zoiko Test UK Ltd.
```
