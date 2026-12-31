/**
 * Calculation Engine for Billing Module
 * 
 * This utility mirrors the backend `CalculationService` to ensure
 * the frontend exactly matches the backend math logic for Subtotal,
 * Discount, Taxable Amount, Tax Amount, and Grand Total.
 * 
 * Rule of Thumb:
 * 1. Math is always done in the original currency first.
 * 2. Discounts subtract from the subtotal BEFORE taxes are calculated.
 * 3. Conversions happen strictly as a final multiplication step.
 */

export const CalculationEngine = {
  calculateLineItem: (
    quantity,
    unitPrice,
    discountPercentage = 0,
    discountAmountFixed = 0,
    taxPercentage = 0,
    exchangeRate = 1.0,
    isTaxInclusive = false
  ) => {
    const qty = parseFloat(quantity) || 0;
    const price = parseFloat(unitPrice) || 0;
    const discPct = parseFloat(discountPercentage) || 0;
    const discFixed = parseFloat(discountAmountFixed) || 0;
    const taxPct = parseFloat(taxPercentage) || 0;
    const rate = parseFloat(exchangeRate) || 1.0;

    // 1. Base Subtotal
    const originalSubtotal = qty * price;

    // 2. Discount
    const pctDiscountAmt = (originalSubtotal * discPct) / 100;
    let totalDiscountOriginal = pctDiscountAmt + discFixed;
    if (totalDiscountOriginal > originalSubtotal) {
      totalDiscountOriginal = originalSubtotal;
    }

    // 3. Taxable Base
    let taxableAmountOriginal = originalSubtotal - totalDiscountOriginal;

    // 4. Tax (exclusive vs inclusive)
    let taxAmountOriginal;
    let taxableAmountForTax = taxableAmountOriginal;
    if (isTaxInclusive && taxPct > 0) {
      // Tax-inclusive: price already includes tax, extract the base
      const divisor = 1 + taxPct / 100;
      taxableAmountForTax = taxableAmountOriginal / divisor;
      taxAmountOriginal = taxableAmountForTax * taxPct / 100;
      taxableAmountOriginal = taxableAmountForTax;
    } else {
      // Tax-exclusive: tax is added on top
      taxAmountOriginal = (taxableAmountOriginal * taxPct) / 100;
    }

    // 5. Line Total
    const lineTotalOriginal = taxableAmountOriginal + taxAmountOriginal;

    // Convert to target currency
    return {
      originalQuantity: qty,
      originalUnitPrice: price,
      originalSubtotal: originalSubtotal,
      originalDiscount: totalDiscountOriginal,
      originalTaxableAmount: taxableAmountOriginal,
      originalTaxAmount: taxAmountOriginal,
      originalLineTotal: lineTotalOriginal,
      
      convertedUnitPrice: price * rate,
      convertedSubtotal: originalSubtotal * rate,
      convertedDiscount: totalDiscountOriginal * rate,
      convertedTaxableAmount: taxableAmountOriginal * rate,
      convertedTaxAmount: taxAmountOriginal * rate,
      convertedLineTotal: lineTotalOriginal * rate,
      
      exchangeRateUsed: rate
    };
  },

  summarizeInvoice: (lineItemsData, invoiceDiscountPercentage = 0) => {
    let summary = {
      totalOriginalSubtotal: 0,
      totalOriginalDiscount: 0,
      totalOriginalTax: 0,
      totalOriginalGrand: 0,
      
      totalConvertedSubtotal: 0,
      totalConvertedDiscount: 0,
      totalConvertedTax: 0,
      totalConvertedGrand: 0
    };

    lineItemsData.forEach(item => {
      summary.totalOriginalSubtotal += item.originalSubtotal || 0;
      summary.totalOriginalDiscount += item.originalDiscount || 0;
      summary.totalOriginalTax += item.originalTaxAmount || 0;
      summary.totalOriginalGrand += item.originalLineTotal || 0;

      summary.totalConvertedSubtotal += item.convertedSubtotal || 0;
      summary.totalConvertedDiscount += item.convertedDiscount || 0;
      summary.totalConvertedTax += item.convertedTaxAmount || 0;
      summary.totalConvertedGrand += item.convertedLineTotal || 0;
    });

    // Apply invoice level discount on subtotal AFTER line discounts (matches backend)
    const subtotalAfterLineDiscounts = summary.totalConvertedSubtotal - summary.totalConvertedDiscount;
    const invDiscount = (subtotalAfterLineDiscounts * (parseFloat(invoiceDiscountPercentage) || 0)) / 100;
    const finalTotal = summary.totalConvertedGrand - invDiscount;

    return {
      ...summary,
      invoiceLevelDiscount: invDiscount,
      finalGrandTotal: finalTotal
    };
  },
  
  calculateInvoiceTotals: (items, discountPercentage = 0, shippingAmount = 0, roundOff = 0, options = {}) => {
    // UK Part B, B2: options.discountBeforeTax mirrors the tenant's billing.discount_before_tax flag (the billing
    // configuration response carries it). On, the document discount reduces each line before tax, as the server
    // calculates it. Off (default): exactly as before.
    if (options && options.discountBeforeTax) {
      const doc = summarizeDiscountBeforeTax(items, discountPercentage);
      const ship = parseFloat(shippingAmount) || 0;
      const rnd = parseFloat(roundOff) || 0;
      return {
        // Item 394: with prices that include tax, the subtotal is without it, so that subtotal - discount + tax = total.
        subtotal: items.some((i) => i.is_tax_inclusive) ? doc.total - doc.tax + doc.discount : doc.grossSubtotal,
        discount: doc.discount,
        tax: doc.tax,
        shipping: ship,
        roundOff: rnd,
        grandTotal: doc.total + ship + rnd,
      };
    }
    // unit_price is ALWAYS in invoice currency (already converted if needed).
    // Calculate directly without exchange rate multiplication.
    const calculatedItems = items.map(item => {
        const qty = parseFloat(item.quantity) || 0;
        const price = parseFloat(item.unit_price) || 0;
        const discPct = parseFloat(item.discount_percentage) || 0;
        const taxPct = parseFloat(item.tax_percentage) || 0;

        const subtotal = qty * price;
        const discountAmt = (subtotal * discPct) / 100;
        let taxable = subtotal - discountAmt;
        let lineTotal;
        let taxAmt;
        if (item.is_tax_inclusive && taxPct > 0) {
          const divisor = 1 + taxPct / 100;
          const taxableBase = taxable / divisor;
          const taxAmtIncl = taxableBase * taxPct / 100;
          lineTotal = taxable; // total stays the same, tax is extracted
          // Rounded per line like the server, and left out of the subtotal (item 394).
          taxAmt = Math.round((taxAmtIncl + Number.EPSILON) * 100) / 100;
          taxable = taxableBase;
        } else {
          taxAmt = (taxable * taxPct) / 100;
          lineTotal = taxable + taxAmt;
        }

        return {
          convertedSubtotal: subtotal,
          convertedDiscount: discountAmt,
          convertedTaxAmount: taxAmt,
          convertedLineTotal: lineTotal,
          includedTax: item.is_tax_inclusive ? taxAmt : 0,
        };
    });

    let totalConvertedSubtotal = 0;
    let totalConvertedDiscount = 0;
    let totalConvertedTax = 0;

    calculatedItems.forEach(item => {
      totalConvertedSubtotal += item.convertedSubtotal;
      totalConvertedDiscount += item.convertedDiscount;
      totalConvertedTax += item.convertedTaxAmount;
    });

    const includedTax = calculatedItems.reduce((sum, item) => sum + item.includedTax, 0);
    // The older document calculation takes the invoice discount from the prices as entered; the current one from the net.
    const discounted = totalConvertedSubtotal - totalConvertedDiscount - (options?.discountOnEntered ? 0 : includedTax);
    const invDiscount = (discounted * (parseFloat(discountPercentage) || 0)) / 100;
    const ship = parseFloat(shippingAmount) || 0;
    const rnd = parseFloat(roundOff) || 0;
    totalConvertedSubtotal -= includedTax;
    const grandTotal = totalConvertedSubtotal - totalConvertedDiscount - invDiscount + totalConvertedTax + ship + rnd;

    return {
      subtotal: totalConvertedSubtotal,
      discount: invDiscount + totalConvertedDiscount,
      tax: totalConvertedTax,
      shipping: ship,
      roundOff: rnd,
      grandTotal: grandTotal
    };
  }
};

/**
 * UK Part B, B2 (VAT Notice 700 para 7.3.2(a)): document totals when the document-level discount is applied
 * BEFORE tax, mirroring the backend (CalculationService with discount_before_tax). For each line: net after the
 * line's own discount, reduced by the document discount, then tax on the reduced amount (an inclusive line has its
 * tax taken out). Line figures are rounded to cents and the document adds up the rounded lines.
 * Returns { grossSubtotal (qty x price, before any discount), subtotal (after line discounts, before the document
 * discount), lineDiscount, documentDiscount, discount, net, tax, total, lines }.
 */
export const summarizeDiscountBeforeTax = (items, discountPercentage = 0) => {
  const r2 = (v) => Math.round((v + Number.EPSILON) * 100) / 100;
  const d = Math.min(Math.max(parseFloat(discountPercentage) || 0, 0), 100);
  let grossSubtotal = 0, subtotal = 0, lineDiscount = 0, netBefore = 0, net = 0, tax = 0, total = 0;
  const lines = (items || []).map((item) => {
    const qty = parseFloat(item.quantity) || 0;
    const price = parseFloat(item.unit_price) || 0;
    const discPct = parseFloat(item.discount_percentage) || 0;
    const taxPct = parseFloat(item.tax_percentage) || 0;
    const gross = qty * price;
    let own = (gross * discPct) / 100;
    if (own > gross) own = gross;
    const afterOwn = gross - own;
    const reduced = afterOwn - (afterOwn * d) / 100;
    const inclusive = item.is_tax_inclusive && taxPct > 0;
    const divisor = inclusive ? 1 + taxPct / 100 : 1;
    const lineNetBefore = r2(afterOwn / divisor);
    const lineNet = r2(reduced / divisor);
    const lineTax = r2(((reduced / divisor) * taxPct) / 100);
    grossSubtotal += gross;
    subtotal += r2(afterOwn);
    lineDiscount += r2(own);
    netBefore += lineNetBefore;
    net += lineNet;
    tax += lineTax;
    total += lineNet + lineTax;
    return { net: lineNet, tax: lineTax, total: r2(lineNet + lineTax), discount: r2(own) };
  });
  const documentDiscount = r2(netBefore - net);
  return {
    grossSubtotal: r2(grossSubtotal), subtotal: r2(subtotal), lineDiscount: r2(lineDiscount),
    documentDiscount, discount: r2(lineDiscount + documentDiscount), net: r2(net), tax: r2(tax),
    total: r2(total), lines,
  };
};

/**
 * UK Part C, C3: a contract's document totals (lines plus the contract discount), as the server stores them in
 * contract.value and as the invoice generated from the contract will total. It mirrors the backend's document
 * calculation with the organization's rounding preferences (compute_document, which every organization created since
 * the preferences exist uses): each line rounded to cents, the document discount a percentage of the sum of the
 * rounded line nets, and the total the sum of the line totals less that discount. With options.discountBeforeTax
 * (the tenant's billing.discount_before_tax flag) the discount reduces each line before tax instead
 * (summarizeDiscountBeforeTax). VAT-inclusive lines have their VAT taken out, never added again.
 * Returns { grossSubtotal, subtotal (after line discounts, net of VAT), lineDiscount, documentDiscount, discount, net,
 * tax, total }.
 */
export const summarizeDocumentTotals = (items, discountPercentage = 0, options = {}) => {
  if (options && options.discountBeforeTax) {
    const d = summarizeDiscountBeforeTax(items, discountPercentage);
    return { grossSubtotal: d.grossSubtotal, subtotal: d.subtotal, lineDiscount: d.lineDiscount,
      documentDiscount: d.documentDiscount, discount: d.discount, net: d.net, tax: d.tax, total: d.total };
  }
  const r2 = (v) => Math.round((v + Number.EPSILON) * 100) / 100;
  const pct = Math.min(Math.max(parseFloat(discountPercentage) || 0, 0), 100);
  let grossSubtotal = 0, net = 0, lineDiscount = 0, tax = 0, lineTotals = 0;
  (items || []).forEach((item) => {
    const r = CalculationEngine.calculateLineItem(item.quantity, item.unit_price, item.discount_percentage || 0, 0,
      item.tax_percentage || 0, 1.0, Boolean(item.is_tax_inclusive));
    const lineNet = r2(r.originalTaxableAmount);
    const lineTax = r2(r.originalTaxAmount);
    grossSubtotal += r.originalSubtotal;
    lineDiscount += r2(r.originalDiscount);
    net += lineNet;
    tax += lineTax;
    lineTotals += lineNet + lineTax;
  });
  const documentDiscount = r2((r2(net) * pct) / 100);
  return {
    grossSubtotal: r2(grossSubtotal), subtotal: r2(net), lineDiscount: r2(lineDiscount), documentDiscount,
    discount: r2(lineDiscount + documentDiscount), net: r2(net - documentDiscount), tax: r2(tax),
    total: r2(lineTotals - documentDiscount),
  };
};

// ─────────────────────────────────────────────────────────────────────────────
// Convenience helpers used by the invoice wizard UI.
// These delegate to CalculationEngine — NO logic is duplicated here.
// ─────────────────────────────────────────────────────────────────────────────

/**
 * Returns the subtotal (quantity × converted unit price) for a line-item object.
 * unit_price is always in invoice currency (already converted).
 * @param {object} item - A lineItems array element from the wizard state.
 */
export const calcItemTotal = (item) => {
  const qty = parseFloat(item.quantity) || 0;
  const price = parseFloat(item.unit_price) || 0;
  return qty * price;
};

/**
 * Returns the discount amount (converted) for a line-item object.
 * @param {object} item - A lineItems array element from the wizard state.
 */
export const calcItemDiscount = (item) => {
  const qty = parseFloat(item.quantity) || 0;
  const price = parseFloat(item.unit_price) || 0;
  const discPct = parseFloat(item.discount_percentage) || 0;
  const subtotal = qty * price;
  return (subtotal * discPct) / 100;
};

/**
 * Returns the net amount (subtotal − discount + tax, converted) for a line-item.
 * This is what appears as the "Amount" column in the invoice wizard.
 *
 * Must mirror CalculationEngine.calculateInvoiceTotals()'s per-item math
 * exactly — including the is_tax_inclusive branch — otherwise this column
 * disagrees with its own contribution to the wizard's grand-total footer
 * for any tax-inclusive line item.
 * @param {object} item - A lineItems array element from the wizard state.
 */
export const calcItemNet = (item) => {
  const qty = parseFloat(item.quantity) || 0;
  const price = parseFloat(item.unit_price) || 0;
  const discPct = parseFloat(item.discount_percentage) || 0;
  const taxPct = parseFloat(item.tax_percentage) || 0;
  const subtotal = qty * price;
  const discountAmt = (subtotal * discPct) / 100;
  const taxable = subtotal - discountAmt;
  if (item.is_tax_inclusive && taxPct > 0) {
    // Tax-inclusive: the line's total is the taxable amount itself — tax is
    // extracted from it, not added on top.
    return taxable;
  }
  const taxAmt = (taxable * taxPct) / 100;
  return taxable + taxAmt;
};
