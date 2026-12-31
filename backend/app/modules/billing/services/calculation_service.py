from decimal import Decimal
from typing import Optional, Tuple, Dict, Any, List
from app.modules.billing.models import TaxRate
from app.modules.billing.utils.currency_utils import round_money, percentage_of

class CalculationService:
    @staticmethod
    def calculate_line_item(
        quantity: Decimal,
        unit_price: Decimal,
        discount_percentage: Decimal = Decimal('0'),
        discount_amount_fixed: Decimal = Decimal('0'),
        tax_percentage: Decimal = Decimal('0'),
        exchange_rate: Decimal = Decimal('1.0'),
        is_tax_inclusive: bool = False,
        price_semantics: str = 'unit',
        *,
        document_discount_percentage: Decimal = Decimal('0'),
    ) -> Dict[str, Decimal]:
        """
        Calculates a line item's totals exactly like a production ERP.
        Order of operations:
        1. Subtotal = Quantity * Unit Price
        2. Discount = (Subtotal * discount_percentage / 100) + discount_amount_fixed
        3. Taxable Amount = Subtotal - Discount
        4. Tax Amount = Taxable Amount * (tax_percentage / 100)
        5. Total = Taxable Amount + Tax Amount

        price_semantics:
          - 'unit'           (default): unit_price is per-unit, subtotal = qty * price
          - 'lump_sum'       : unit_price is the full line price regardless of qty
          - 'graduated_total': unit_price is the already-computed graduated total
                               for the line's quantity (never multiplied again)

        All calculations are done in the original currency, then converted if needed.

        document_discount_percentage (UK Part B, B2; only passed when the tenant's billing.discount_before_tax flag
        is on): the document-level discount, applied to the amount left after the line's own discount and BEFORE
        tax (VAT Notice 700 para 7.3.2(a)). With 0 (the default) every result is exactly as before. "discount"
        stays the line's own discount; "net_before_document_discount" is the net (VAT taken out for an inclusive
        line) after the line's own discount, so a caller can report the document discount.
        """
        quantity = Decimal(str(quantity))
        unit_price = Decimal(str(unit_price))
        discount_percentage = Decimal(str(discount_percentage))
        discount_amount_fixed = Decimal(str(discount_amount_fixed))
        tax_percentage = Decimal(str(tax_percentage))
        exchange_rate = Decimal(str(exchange_rate))

        # 1. Base Subtotal
        if price_semantics in ('lump_sum', 'graduated_total'):
            original_subtotal = unit_price
        else:
            original_subtotal = quantity * unit_price
        
        # 2. Discount
        # Cap the discount so it can never flip the line's sign — the cap must
        # itself be sign-aware, since ">" alone only caps correctly when
        # original_subtotal is >= 0. For a negative subtotal (a credit/adjustment
        # line), "0 > original_subtotal" is trivially true, so an uncapped ">"
        # check would wrongly treat a *zero* discount as exceeding the subtotal
        # and zero out the entire line.
        pct_discount_amt = percentage_of(original_subtotal, discount_percentage)
        total_discount_original = pct_discount_amt + discount_amount_fixed
        if original_subtotal >= 0:
            if total_discount_original > original_subtotal:
                total_discount_original = original_subtotal
        else:
            if total_discount_original < original_subtotal:
                total_discount_original = original_subtotal
            
        # 3. Taxable Base
        taxable_amount_original = original_subtotal - total_discount_original
        net_before_document_discount = taxable_amount_original

        # 3b. Document-level discount before tax (B2). Never more than what is left, never flips the sign.
        document_discount_percentage = Decimal(str(document_discount_percentage or 0))
        if document_discount_percentage:
            document_discount_percentage = min(max(document_discount_percentage, Decimal('0')), Decimal('100'))
            taxable_amount_original = taxable_amount_original - percentage_of(taxable_amount_original,
                                                                              document_discount_percentage)

        # 4. Tax (exclusive vs inclusive)
        if is_tax_inclusive and tax_percentage > 0:
            # Tax-inclusive: price already includes tax, extract the base
            # base = inclusive_amount / (1 + rate/100)
            # tax = inclusive_amount - base
            divisor = Decimal('1') + tax_percentage / Decimal('100')
            taxable_amount_original = taxable_amount_original / divisor
            net_before_document_discount = net_before_document_discount / divisor
            tax_amount_original = percentage_of(taxable_amount_original, tax_percentage)
        else:
            # Tax-exclusive: tax is added on top
            tax_amount_original = percentage_of(taxable_amount_original, tax_percentage)

        # 5. Line Total
        line_total_original = taxable_amount_original + tax_amount_original
        
        # Convert to target currency
        return {
            "original_quantity": quantity,
            "original_unit_price": unit_price,
            "original_subtotal": original_subtotal,
            "original_discount": total_discount_original,
            "original_taxable_amount": taxable_amount_original,
            "original_tax_amount": tax_amount_original,
            "original_line_total": line_total_original,
            "converted_unit_price": unit_price * exchange_rate,
            "converted_subtotal": original_subtotal * exchange_rate,
            "converted_discount": total_discount_original * exchange_rate,
            "converted_taxable_amount": taxable_amount_original * exchange_rate,
            "converted_tax_amount": tax_amount_original * exchange_rate,
            "converted_line_total": line_total_original * exchange_rate,
            "exchange_rate_used": exchange_rate,
            "is_tax_inclusive": is_tax_inclusive,
            "converted_net_before_document_discount": net_before_document_discount * exchange_rate,
        }

    @staticmethod
    def summarize_invoice(line_items_data: list) -> Dict[str, Decimal]:
        """
        Takes a list of line item calculation dictionaries and sums them up.
        """
        summary = {
            "total_original_subtotal": Decimal('0'),
            "total_original_discount": Decimal('0'),
            "total_original_tax": Decimal('0'),
            "total_original_grand": Decimal('0'),
            "total_converted_subtotal": Decimal('0'),
            "total_converted_discount": Decimal('0'),
            "total_converted_tax": Decimal('0'),
            "total_converted_grand": Decimal('0')
        }
        for item in line_items_data:
            summary["total_original_subtotal"] += item.get("original_subtotal", Decimal('0'))
            summary["total_original_discount"] += item.get("original_discount", Decimal('0'))
            summary["total_original_tax"] += item.get("original_tax_amount", Decimal('0'))
            summary["total_original_grand"] += item.get("original_line_total", Decimal('0'))
            
            summary["total_converted_subtotal"] += item.get("converted_subtotal", Decimal('0'))
            summary["total_converted_discount"] += item.get("converted_discount", Decimal('0'))
            summary["total_converted_tax"] += item.get("converted_tax_amount", Decimal('0'))
            summary["total_converted_grand"] += item.get("converted_line_total", Decimal('0'))

        return summary

    @staticmethod
    def summarize_document_totals(
        items: List[Dict[str, Any]],
        discount_percentage: Decimal = Decimal("0"),
        currency: Optional[str] = None,
        discount_before_tax: bool = False,
    ) -> Dict[str, Any]:
        """
        discount_before_tax (UK Part B, B2; the tenant's billing.discount_before_tax flag, default off): the
        document discount is applied to each line before tax, so VAT is charged on the discounted amount. Then
        the line tax/total include it (line discount_amount stays the line's own), document tax and total are the
        sums of the rounded lines, and the document discount is the difference of the rounded nets. Off: exactly
        as before.

        Single source of truth for "line items -> document totals" used by both
        invoices and quotations (contracts/subscriptions feed invoices through the
        same path). Order of operations: line items (subtotal/discount/tax per
        CalculationService.calculate_line_item) -> sum -> subtotal after line
        discounts -> document-level discount on top -> grand total.

        Returns rounded (round_money) subtotal/discount_amount/tax_amount/total_amount
        plus a per-item breakdown ("items", each with the item's original list index
        and its rounded total/discount/tax) so a caller can persist both the document
        header and its line items from one calculation.
        """
        line_items_data = []
        computed_items = []
        for i, item in enumerate(items):
            qty = Decimal(str(item.get("quantity", 1)))
            price = Decimal(str(item.get("unit_price", 0)))
            disc_pct = Decimal(str(item.get("discount_percentage", 0)))
            tax_pct = Decimal(str(item.get("tax_percentage", 0)))
            is_tax_inclusive = bool(item.get("is_tax_inclusive", False))
            rate = Decimal(str(item.get("exchange_rate", 1)))
            semantics = item.get("price_semantics", "unit")
            res = CalculationService.calculate_line_item(
                qty, price, disc_pct, tax_percentage=tax_pct, exchange_rate=rate,
                is_tax_inclusive=is_tax_inclusive, price_semantics=semantics,
                document_discount_percentage=discount_percentage if discount_before_tax else Decimal("0"),
            )
            line_items_data.append(res)
            computed_items.append({
                "index": i,
                "total_amount": round_money(res["converted_line_total"], currency),
                "discount_amount": round_money(res["converted_discount"], currency),
                "tax_amount": round_money(res["converted_tax_amount"], currency),
            })

        if discount_before_tax:
            return CalculationService._discount_before_tax_totals(line_items_data, computed_items, currency)

        summary = CalculationService.summarize_invoice(line_items_data)
        subtotal_before_discount = summary["total_converted_subtotal"]
        line_discount_total = summary["total_converted_discount"]
        tax_amount = summary["total_converted_tax"]
        grand_total = summary["total_converted_grand"]
        # Item 394: a price that includes tax has it taken out of the subtotal, so subtotal - discount + tax = total.
        included_tax = sum((r["converted_subtotal"] - r["converted_discount"] - r["converted_taxable_amount"]
                            for r in line_items_data if r["is_tax_inclusive"]), Decimal("0"))

        # Subtotal after line discounts, then apply the document-level discount on top.
        subtotal = subtotal_before_discount - line_discount_total
        doc_discount = percentage_of(subtotal, discount_percentage)
        total_amount = grand_total - doc_discount
        discount_amount = line_discount_total + doc_discount

        return {
            "subtotal": round_money(subtotal - included_tax, currency),
            "discount_amount": round_money(discount_amount, currency),
            "tax_amount": round_money(tax_amount, currency),
            "total_amount": round_money(total_amount, currency),
            "items": computed_items,
        }

    @staticmethod
    def _discount_before_tax_totals(line_items_data, computed_items, currency) -> Dict[str, Any]:
        """Document totals when the document discount was applied before tax (B2). The subtotal keeps its meaning
        (after line discounts, before the document discount, without the tax inside an inclusive price: item 394);
        everything else adds up the rounded lines."""
        zero = Decimal("0")
        subtotal = sum((round_money(r["converted_net_before_document_discount"], currency)
                        for r in line_items_data), zero)
        line_discounts = sum((c["discount_amount"] for c in computed_items), zero)
        document_discount = sum((round_money(r["converted_net_before_document_discount"], currency)
                                 - round_money(r["converted_taxable_amount"], currency) for r in line_items_data), zero)
        return {
            "subtotal": subtotal,
            "discount_amount": line_discounts + document_discount,
            "tax_amount": sum((c["tax_amount"] for c in computed_items), zero),
            "total_amount": sum((c["total_amount"] for c in computed_items), zero),
            "items": computed_items,
        }


# ── Org rounding preferences (Payments tab: rounding method/precision; Tax tab:
# tax rounding per line / per invoice). Used only when the org's document
# preferences apply (services/document_prefs.py); otherwise the legacy
# functions above are used unchanged. ─────────────────────────────────────────

from decimal import (  # noqa: E402
    ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, ROUND_UP,
)

_ROUNDING_MODES = {
    "up": ROUND_UP, "down": ROUND_DOWN, "half_up": ROUND_HALF_UP,
    "half_down": ROUND_HALF_DOWN, "half_even": ROUND_HALF_EVEN,
    # "none" cannot leave an amount unrounded (every stored amount has the
    # currency's minor units), so it behaves as half_up.
    "none": ROUND_HALF_UP,
}


def rounding_digits(currency: Optional[str], prefs) -> int:
    """Decimals amounts are stored with: Rounding Precision, but never more
    than the currency has (JPY -> 0 whatever the precision says). 2-decimal
    currencies behave exactly as before."""
    from app.modules.billing.utils.currency_utils import get_currency_decimal_digits

    own = get_currency_decimal_digits(currency) if currency else 2
    precision = getattr(prefs, "rounding_precision", None)
    if precision is None:
        return own
    precision = int(precision)
    if own > 2 and precision >= 2:
        # R2-6: the setting's default is 2 and, before 3-decimal columns, a 3-decimal currency could only store 2.
        # A 3-decimal currency keeps its own minor units unless the setting is deliberately coarser (0 or 1),
        # the same rule the document display already follows (money_display.display_digits).
        return own
    return max(0, min(precision, own))


def round_amount(value, currency: Optional[str], prefs) -> Decimal:
    digits = rounding_digits(currency, prefs)
    mode = _ROUNDING_MODES.get(getattr(prefs, "rounding_method", "half_up"), ROUND_HALF_UP)
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-digits), rounding=mode)


def compute_document(items, discount_percentage, currency: Optional[str], prefs,
                     discount_before_tax: bool = False) -> Dict[str, Any]:
    """Line and document amounts under the org's rounding preferences.

    discount_before_tax (UK Part B, B2, flag default off): the document discount reduces each line before tax;
    line taxable/tax/total are after both discounts, the document total is the sum of the line totals, and the
    document discount is the subtotal less the sum of the line nets. Off: exactly as before.

    Every line is rounded with the org's rounding method/precision. Tax
    rounding:
      per_line     each line's tax is rounded, the document tax is their sum.
      per_invoice  the document tax is the sum of the UNROUNDED line taxes
                   rounded once; lines are rounded individually and the
                   difference (the "1-cent rule": at most a few minor units)
                   is put on the line with the largest tax, so line taxes
                   always add up to the document tax.
    Line totals = rounded taxable amount + line tax, and the document total is
    the sum of the line totals less any document-level discount, so the totals
    always reconcile with the lines.
    """
    raws = []
    for item in items:
        raws.append(CalculationService.calculate_line_item(
            Decimal(str(item.get("quantity", 1))), Decimal(str(item.get("unit_price", 0))),
            Decimal(str(item.get("discount_percentage", 0))), tax_percentage=Decimal(str(item.get("tax_percentage", 0))),
            exchange_rate=Decimal(str(item.get("exchange_rate", 1))),
            is_tax_inclusive=bool(item.get("is_tax_inclusive", False)),
            price_semantics=item.get("price_semantics", "unit"),
            document_discount_percentage=Decimal(str(discount_percentage or 0)) if discount_before_tax else Decimal("0"),
        ))
    rnd = lambda v: round_amount(v, currency, prefs)  # noqa: E731
    taxable = [rnd(r["converted_taxable_amount"]) for r in raws]
    tax = [rnd(r["converted_tax_amount"]) for r in raws]
    discount = [rnd(r["converted_discount"]) for r in raws]

    if getattr(prefs, "tax_rounding", "per_line") == "per_invoice" and raws:
        doc_tax = rnd(sum((r["converted_tax_amount"] for r in raws), Decimal("0")))
        residual = doc_tax - sum(tax, Decimal("0"))
        if residual != 0:
            biggest = max(range(len(raws)), key=lambda i: raws[i]["converted_tax_amount"])
            tax[biggest] += residual
    doc_tax = sum(tax, Decimal("0"))
    line_totals = [t + x for t, x in zip(taxable, tax)]

    # Net amount after line discounts: for tax-inclusive lines the tax is
    # taken OUT of the entered price (net = gross / (1 + rate)), so
    # subtotal + tax - document discount = total on every document.
    if discount_before_tax:
        subtotal = sum((rnd(r["converted_net_before_document_discount"]) for r in raws), Decimal("0"))
        doc_discount = subtotal - sum(taxable, Decimal("0"))
        return {
            "lines": [{"taxable": a, "tax_amount": b, "discount_amount": d, "total": c}
                      for a, b, d, c in zip(taxable, tax, discount, line_totals)],
            "subtotal": subtotal,
            "discount_amount": sum(discount, Decimal("0")) + doc_discount,
            "tax_amount": doc_tax,
            "total_amount": sum(line_totals, Decimal("0")),
        }
    subtotal = sum(taxable, Decimal("0"))
    doc_discount = rnd(percentage_of(subtotal, Decimal(str(discount_percentage or 0))))
    return {
        "lines": [{"taxable": a, "tax_amount": b, "discount_amount": d, "total": c}
                  for a, b, d, c in zip(taxable, tax, discount, line_totals)],
        "subtotal": subtotal,
        "discount_amount": sum(discount, Decimal("0")) + doc_discount,
        "tax_amount": doc_tax,
        "total_amount": sum(line_totals, Decimal("0")) - doc_discount,
    }


def discount_before_tax_enabled(organization_id) -> bool:
    """UK Part B, B2: the tenant's billing.discount_before_tax rollout flag (default off)."""
    from app.core import rollout

    return rollout.is_on("billing.discount_before_tax", organization_id, False)
