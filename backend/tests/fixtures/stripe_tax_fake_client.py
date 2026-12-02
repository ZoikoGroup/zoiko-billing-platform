"""
A fake Stripe Tax client for the comparator (P2-6). No network. It answers in Stripe's shape: minor units, a tax
per line reference and a breakdown of percentage_decimal. `rate` is what it will charge; `fail` makes it
unavailable. It records what it was asked so tests can check the amounts were sent in minor units.
"""
from decimal import ROUND_HALF_UP, Decimal
from typing import List

from app.modules.tax.stripe_tax_comparator import ComparatorUnavailable, StripeTaxCalculation, StripeTaxClient


class FakeStripeTaxClient(StripeTaxClient):
    def __init__(self, rate: str = "20", fail: bool = False, line_delta_minor: int = 0, extra_rates: List[str] = ()):
        self.rate = Decimal(rate)
        self.fail = fail
        self.line_delta_minor = line_delta_minor
        self.extra_rates = list(extra_rates)
        self.calls: list = []

    def calculate(self, *, currency, line_items, customer_address) -> StripeTaxCalculation:
        self.calls.append({"currency": currency, "line_items": [dict(i) for i in line_items], "address": dict(customer_address)})
        if self.fail:
            raise ComparatorUnavailable("simulated outage")
        per_line = {}
        for item in line_items:
            tax = (Decimal(item["amount"]) * self.rate / Decimal(100)).to_integral_value(rounding=ROUND_HALF_UP)
            per_line[item["reference"]] = int(tax) + self.line_delta_minor
        rates = ([self.rate] if self.rate else []) + [Decimal(r) for r in self.extra_rates]
        return StripeTaxCalculation(tax_amount_minor=sum(per_line.values()), line_tax_minor=per_line, rates_percent=rates)
