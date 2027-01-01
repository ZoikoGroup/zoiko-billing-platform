# Sample documents

Made by `backend/tests/privacy/test_uk_pilot_samples.py` through the real endpoints. Everything in them is made up.
The PDFs are not in the repository; they are written to `docs/tax/uk_pilot_evidence/samples/`, which is git-ignored.

- Made: 2027-01-01 10:26 UTC
- Build (last commit when made): `8634ebe007a223d9ba80e64ee265a057e255bf6c`
- Environment: local, PostgreSQL, Python 3.11.9, Windows
- Test data: the `uk` fixture of `backend/tests/privacy/test_uk_vat_full_check.py`
- Rule pack code hash on every invoice below: `26f2276a61553d458fb902ef5647e0ddf4a06098c86bd7fe8ad4a95e3f7c1c9d`

A PDF holds its creation time, so making the samples again gives other hashes and the same text. A hash identifies
one file only: use it to check that a file somebody sends you is the one described here.

| File | What it is | Invoice | Tax calculation | SHA-256 |
|---|---|---|---|---|
| 01_uk_b2b_saas_invoice.pdf | UK business customer, SaaS (DIG-STD) | INV/2027/00001 | 1 | `5cd16fadd4d56e5521b074b2a24b95150a6aead9b777a7bd26c382849878b39b` |
| 02_uk_b2c_saas_invoice.pdf | Private person, SaaS (DIG-STD) | INV/2027/00002 | 2 | `399e301f5f48ad225316cc42ffbf1152e2a68a002ab7fc0547af3dfe3d149e01` |
| 03_uk_b2b_services_invoice.pdf | UK business customer, setup fee (SVC-STD) | INV/2027/00003 | 3 | `3dfbace41ee1f30f50ed1242aefcfb8bdc86db7f553901642f6f4831b54ace1f` |
| 04_uk_mixed_invoice.pdf | SaaS and setup fee on one invoice | INV/2027/00004 | 4 | `74991f83a2c6e267f3c77de61bc3ac5430656dc06b542f8245743807a981f633` |
| 05_full_credit_note.pdf | Full credit of sample 02 | INV/2027/00002 | 2 | `0e7edbb473193aec248e7ea440381db00363c1d6084cd6854ed63483998c67e0` |
| 06_partial_credit_note.pdf | Half of sample 04 credited | INV/2027/00004 | 4 | `adc36b5a3bd9e254afdbc638570b65d1c3cf9d525857082fc97f9e731e939c0b` |
| 07_paid_invoice.pdf | Sample 01 after payment in full | INV/2027/00001 | 1 | `79f7aede174c80bbba627a482cdf125d3154d29fa3251b66b2c2facef6c4d93b` |

There is no receipt PDF in the app. Proof of payment is the receipt email plus the invoice, which then shows PAID.

## Text of each document

Taken from the PDF. `GBP ` is shown as `£`.

### 01_uk_b2b_saas_invoice.pdf

UK business customer, SaaS (DIG-STD).

```text
ZOIKO TEST UK LTD
UK
 VAT INVOICE
 INV/2027/00001
SUPPLIER
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No: GB123456789
INVOICE DETAILS
Invoice date
 1 Jan 2027
VAT tax point
 1 Jan 2027
Payment due
 31 Jan 2027
Currency
 GBP
BILL TO
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
VAT No: GB987654321
Account: CUST-00001
BALANCE DUE / GBP
£120.00
Pay by 31 January 2027
Description
 Qty
 Net/unit
 Gross/unit
 Rate
 Net
 VAT
 Gross
SaaS
 1
 £100.00
 £120.00
 20%
 £100.00
 £20.00
 £120.00
VAT SUMMARY
VAT rate
 Taxable net
 VAT charged
20%
 £100.00
 £20.00
INVOICE TOTALS
Subtotal excluding VAT
 £100.00
VAT at 20%
 £20.00
Total including VAT
 £120.00
Payments / credits allocated
 £0.00
Balance payable
 £120.00
PAYMENT & BILLING SUPPORT
Quote INV/2027/00001 when making payment.
Zoiko Test UK Ltd    Powered by Zoiko Billing
Page 1 of 1
```

### 02_uk_b2c_saas_invoice.pdf

Private person, SaaS (DIG-STD).

```text
ZOIKO TEST UK LTD
UK
 VAT INVOICE
 INV/2027/00002
SUPPLIER
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No: GB123456789
INVOICE DETAILS
Invoice date
 1 Jan 2027
VAT tax point
 1 Jan 2027
Payment due
 31 Jan 2027
Currency
 GBP
BILL TO
Sam Sample
7 Sample Lane, Leeds, LS1 1AA
United Kingdom
Account: CUST-00002
BALANCE DUE / GBP
£120.00
Pay by 31 January 2027
Description
 Qty
 Net/unit
 Gross/unit
 Rate
 Net
 VAT
 Gross
SaaS
 1
 £100.00
 £120.00
 20%
 £100.00
 £20.00
 £120.00
VAT SUMMARY
VAT rate
 Taxable net
 VAT charged
20%
 £100.00
 £20.00
INVOICE TOTALS
Subtotal excluding VAT
 £100.00
VAT at 20%
 £20.00
Total including VAT
 £120.00
Payments / credits allocated
 £0.00
Balance payable
 £120.00
PAYMENT & BILLING SUPPORT
Quote INV/2027/00002 when making payment.
Zoiko Test UK Ltd    Powered by Zoiko Billing
Page 1 of 1
```

### 03_uk_b2b_services_invoice.pdf

UK business customer, setup fee (SVC-STD).

```text
ZOIKO TEST UK LTD
UK
 VAT INVOICE
 INV/2027/00003
SUPPLIER
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No: GB123456789
INVOICE DETAILS
Invoice date
 1 Jan 2027
VAT tax point
 1 Jan 2027
Payment due
 31 Jan 2027
Currency
 GBP
BILL TO
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
VAT No: GB987654321
Account: CUST-00001
BALANCE DUE / GBP
£60.00
Pay by 31 January 2027
Description
 Qty
 Net/unit
 Gross/unit
 Rate
 Net
 VAT
 Gross
Setup fee
 1
 £50.00
 £60.00
 20%
 £50.00
 £10.00
 £60.00
VAT SUMMARY
VAT rate
 Taxable net
 VAT charged
20%
 £50.00
 £10.00
INVOICE TOTALS
Subtotal excluding VAT
 £50.00
VAT at 20%
 £10.00
Total including VAT
 £60.00
Payments / credits allocated
 £0.00
Balance payable
 £60.00
PAYMENT & BILLING SUPPORT
Quote INV/2027/00003 when making payment.
Zoiko Test UK Ltd    Powered by Zoiko Billing
Page 1 of 1
```

### 04_uk_mixed_invoice.pdf

SaaS and setup fee on one invoice.

```text
ZOIKO TEST UK LTD
UK
 VAT INVOICE
 INV/2027/00004
SUPPLIER
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No: GB123456789
INVOICE DETAILS
Invoice date
 1 Jan 2027
VAT tax point
 1 Jan 2027
Payment due
 31 Jan 2027
Currency
 GBP
BILL TO
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
VAT No: GB987654321
Account: CUST-00001
BALANCE DUE / GBP
£180.00
Pay by 31 January 2027
Description
 Qty
 Net/unit
 Gross/unit
 Rate
 Net
 VAT
 Gross
SaaS
 1
 £100.00
 £120.00
 20%
 £100.00
 £20.00
 £120.00
Setup fee
 1
 £50.00
 £60.00
 20%
 £50.00
 £10.00
 £60.00
VAT SUMMARY
VAT rate
 Taxable net
 VAT charged
20%
 £150.00
 £30.00
INVOICE TOTALS
Subtotal excluding VAT
 £150.00
VAT at 20%
 £30.00
Total including VAT
 £180.00
Payments / credits allocated
 £0.00
Balance payable
 £180.00
PAYMENT & BILLING SUPPORT
Quote INV/2027/00004 when making payment.
Zoiko Test UK Ltd    Powered by Zoiko Billing
Page 1 of 1
```

### 05_full_credit_note.pdf

Full credit of sample 02.

```text
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
 Credit Note CN/2027/00001
Bill To:
Sam Sample
7 Sample Lane, Leeds, LS1 1AA
United Kingdom
sam.sample@example.com
Issue Date
1 January 2027
Type
Full credit
Status
Issued
Against invoice
INV/2027/00002 dated 1 January 2027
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
Zoiko Test UK Ltd
10 Example Street, London, EC1A 1AA, United Kingdom
VAT No. GB123456789
```

### 06_partial_credit_note.pdf

Half of sample 04 credited.

```text
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No. GB123456789
 Credit Note CN/2027/00002
Bill To:
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
leeds.buyer.ltd@example.com
VAT No. GB987654321
Issue Date
1 January 2027
Type
Partial credit
Status
Issued
Against invoice
INV/2027/00004 dated 1 January 2027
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
Zoiko Test UK Ltd
10 Example Street, London, EC1A 1AA, United Kingdom
VAT No. GB123456789
```

### 07_paid_invoice.pdf

Sample 01 after payment in full.

```text
PAID
ZOIKO TEST UK LTD
UK
 VAT INVOICE
 INV/2027/00001
SUPPLIER
Zoiko Test UK Ltd
10 Example Street
London, EC1A 1AA
United Kingdom
VAT No: GB123456789
INVOICE DETAILS
Invoice date
 1 Jan 2027
VAT tax point
 1 Jan 2027
Payment due
 31 Jan 2027
Currency
 GBP
BILL TO
Leeds Buyer Ltd
5 Sample Road, Leeds, LS1 1AA
United Kingdom
VAT No: GB987654321
Account: CUST-00001
BALANCE DUE / GBP
£0.00
Paid in full
Description
 Qty
 Net/unit
 Gross/unit
 Rate
 Net
 VAT
 Gross
SaaS
 1
 £100.00
 £120.00
 20%
 £100.00
 £20.00
 £120.00
VAT SUMMARY
VAT rate
 Taxable net
 VAT charged
20%
 £100.00
 £20.00
INVOICE TOTALS
Subtotal excluding VAT
 £100.00
VAT at 20%
 £20.00
Total including VAT
 £120.00
Payments / credits allocated
 £120.00
Balance payable
 £0.00
PAYMENT & BILLING SUPPORT
Quote INV/2027/00001 when making payment.
Zoiko Test UK Ltd    Powered by Zoiko Billing
Page 1 of 1
```

### Payment receipt email for sample 07

Subject: Payment received by Zoiko Test UK Ltd

```text
Review the payment, refund, dispute, or reconciliation status. Zoiko Test UK Ltd Payment Received Dear Leeds Buyer Ltd, We have received your payment to Zoiko Test UK Ltd. Here are the details: Payment Number PAY-00001 Payment Date 01-01-2027 Amount GBP 120.00 Thank you for your payment. If you have any questions regarding this transaction, please contact us. View receipt Zoiko Test UK Ltd — VAT no. GB123456789, 10 Example Street, London, EC1A 1AA, United Kingdom This is an automated billing message sent by Zoiko Test UK Ltd. Sent via Zoiko Billing
```
