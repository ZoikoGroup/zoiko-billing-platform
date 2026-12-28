# Manual-tax Australian documents, before and after (DRAFT)

For the Tax Lead (request C2, 28 Dec 2026). It shows what changes for an existing Australian company that types its own tax.
"Before" is `main` at `f7ee9a9f`; "after" is the `rugvedh` branch. The text is taken from the PDFs of the same synthetic
documents. `backend/tests/test_au_manual_documents.py` keeps the "after" text fixed.

## Who sees a change

| Company | Invoice | Quotation | Credit note |
|---|---|---|---|
| Valid ABN, charges GST | Changes | Changes | Changes |
| No valid ABN | Identical | Identical | Identical |
| Valid ABN, no GST charged | Identical | Identical | Identical |

**No amount changes on any document, and no company that types its own tax is stopped from issuing.** If a required item is
missing, the invoice page shows a warning. PDFs are produced when they are opened, so an invoice issued earlier also prints
in the new layout when it is downloaded again.

## Exactly what changes (valid ABN, charges GST)

**Invoice**
1. The title is "Tax Invoice" instead of "Invoice".
2. The seller's number reads "ABN 51 824 753 556" instead of "ABN: 51824753556".
3. A buyer's valid ABN is labelled "ABN" instead of "Tax ID".
4. The Code and HSN/SAC columns are gone. GST rate and Net amount columns are added; GST and Total stay.
5. A "Total excluding GST" row is added.
6. The closing sentence says "tax invoice".

**Quotation**
1. The seller's ABN is spaced, as above.
2. The buyer's ABN is now printed.
3. The HSN/SAC column is gone.
4. "Tax" becomes "GST", and "Total" becomes "Total incl. GST".

**Credit note**
1. The title is "Adjustment Note", with "Credit note CN-…" under it (C5). Only when GST is adjusted.
2. The ABN labels change as on the invoice.
3. "Against Invoice #(internal id)" becomes the original invoice's number and date.
4. The Unit Price and Tax columns become GST rate, Net amount and GST.
5. Subtotal, Discount, Tax and Total become "Total credited excluding GST", "GST credited" and "Total credited".
6. The company's name and address are added at the foot.

## Full text differences

Lines starting with `-` are before, `+` after. Lines that differ only in spacing are left out.

### Invoice

```diff
@@ -9,4 +9,4 @@
 Australia
-ABN: 51824753556
-Invoice
+ABN 51 824 753 556
+Tax Invoice
 NUK-GST-1
@@ -21,3 +21,3 @@
 customer@example.com
-Tax ID: 53004085616
+ABN 53 004 085 616
 Issue Date
@@ -30,7 +30,7 @@
 AUD 1,375.00
-Code
 Description
-HSN/SAC
 Qty
-Unit Price
+Unit price
+GST rate
+Net amount
 GST
@@ -40,4 +40,5 @@
 AUD 1,000.00
-AUD
-100.00
+10%
+AUD 1,000.00
+AUD 100.00
 AUD 1,100.00
@@ -45,2 +46,4 @@
 1.00
+AUD 250.00
+10%
 AUD 250.00
@@ -52,2 +55,4 @@
 Subtotal
+AUD 1,250.00
+Total excluding GST
 AUD 1,250.00
@@ -65,3 +70,3 @@
 1 George St, Sydney, 2000, Australia
-Thank you for your business. This is an automatically generated invoice from Kangaroo Apps Pty Ltd.
+Thank you for your business. This is an automatically generated tax invoice from Kangaroo Apps Pty Ltd.
 
```

### Quotation

```diff
@@ -9,3 +9,3 @@
 Australia
-ABN: 51824753556
+ABN 51 824 753 556
 Estimate
@@ -21,2 +21,3 @@
 customer@example.com
+ABN 53 004 085 616
 Issue Date
@@ -31,6 +32,5 @@
 Description
-HSN/SAC
 Qty
 Unit Price
-Tax
+GST
 Total
@@ -46,5 +46,5 @@
 AUD 1,000.00
-Tax
+GST
 AUD 100.00
-Total
+Total incl. GST
 AUD 1,100.00
```

### Credit note

```diff
@@ -4,4 +4,5 @@
 Australia
-ABN: 51824753556
-Credit Note CN-GST
+ABN 51 824 753 556
+Adjustment Note
+Credit note CN-GST
 Bill To:
@@ -11,3 +12,3 @@
 customer@example.com
-Tax ID: 53004085616
+ABN 53 004 085 616
 Issue Date
@@ -18,8 +19,11 @@
 Issued
-Against Invoice
-#<invoice id>
+Original invoice
+NUK-GST-1
+Original invoice date
+November 02, 2026
 Description
 Qty
-Unit Price
-Tax
+GST rate
+Net amount
+GST
 Total
@@ -27,12 +31,11 @@
 1
-100.00
-10.00
-110.00
-Subtotal
+10%
 AUD 100.00
-Discount
-AUD 0.00
-Tax
 AUD 10.00
-Total
+AUD 110.00
+Total credited excluding GST
+AUD 100.00
+GST credited
+AUD 10.00
+Total credited
 AUD 110.00
@@ -40,2 +43,5 @@
 Goodwill
+Kangaroo Apps Pty Ltd via Zoiko Billing
+Kangaroo Apps Pty Ltd
+1 George St, Sydney, 2000, Australia
 
```
