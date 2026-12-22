"""
The ONE pricing step for invoice, quote and subscription lines and the
frontend's live preview (POST /pricing-plans/resolve).

Unit price (first that applies):
  1. an explicit pricing plan / tier chosen on the line   -> "pricing_plan"
  2. the customer's price list (BillingCustomer.price_list_id) -> "customer_price_list"
  3. the organization's default price list                 -> "default_price_list"
  4. Product.default_price                                 -> "catalog"
  A price list applies only when ACTIVE, in its date range, and it has an
  active item for the product whose [min_quantity, max_quantity] covers the
  line quantity.

Then, in order:
  1. Currency: when the document currency differs from the price's currency,
     a CurrencyPricing row (product, document currency) replaces the CATALOG
     price; anything else (a plan or price-list price in another currency) is
     converted with the cached exchange rates.
  2. Pricing rules: ACTIVE, in their date range, approved when they require
     approval, inside their usage limit and quantity bounds, and matching the
     line's product / category / customer / currency / country. Highest
     priority first; a non-stackable rule ends the chain. Supported types:
     percentage_discount, fixed_discount (per unit), customer_pricing (value =
     price when value_type is "fixed", else %), tier_pricing / volume_pricing
     / quantity_break (PricingRuleTier for the quantity: unit_price, or
     discount % / amount). Other types (buy_get, bundle, regional, loyalty)
     are not applied and are reported in "skipped_rules".
  3. Discounts: status ACTIVE (approved_at set when requires_approval), in
     date range, inside usage_limit and per_customer_limit, scoped to the
     product / customer / currency. Automatic discounts (auto_apply) apply by
     themselves; coupon discounts only when their code is passed. Pricing
     Setting "discount_stacking": "best" (default) -> the single largest
     discount wins; "stack" -> every stackable discount applies in turn (a
     non-stackable one only alone). max_discount_amount caps each discount.
     Usage is logged when the invoice is ISSUED, never for drafts.
  4. The line's manual discount % still applies on top (CalculationService);
     tax is unchanged (tax rates, services/line_tax.py).

Provenance for every line: price_source plus pricing_details (catalog price,
list / plan used, currency pricing, FX rate, rules and discounts with ids and
effect) so reports can explain every price.

Only DRAFT documents are priced. Issued invoices and accepted quotes keep
their prices; converting a quote copies its prices (keep_quoted_price).
"""

from __future__ import annotations
from app.core.time_utils import utc_now_naive

import logging
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from types import SimpleNamespace
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session
from app.modules.billing.utils.currency_utils import money_json, round_money

from app.modules.billing.models import (
    CurrencyPricing, Discount, DiscountStatus, PriceList, PriceListItem, PriceListStatus,
    PricingRule, PricingRuleTier, Product, ResolvedPriceType,
)

logger = logging.getLogger("zoiko_billing")

SOURCE_PLAN = "pricing_plan"
SOURCE_CUSTOMER_LIST = "customer_price_list"
SOURCE_DEFAULT_LIST = "default_price_list"
SOURCE_CATALOG = "catalog"

UNIT_PRICE_PLACES = Decimal("0.0001")


def _d(value: Any) -> Decimal:
    return Decimal(str(value if value is not None else 0))


@dataclass
class PricedLine:
    unit_price: Decimal            # final unit price after currency, rules and discounts
    base_price: Decimal            # Product.default_price (catalog)
    list_price: Decimal            # price from the precedence step, in the document currency
    price_source: str
    currency: Optional[str]
    pricing_plan_id: Optional[int] = None
    resolved_price_type: str = ResolvedPriceType.UNIT.value
    pricing_model: Optional[str] = None
    tier_info: Optional[dict] = None
    details: Dict[str, Any] = field(default_factory=dict)

    @property
    def discount_ids(self) -> List[int]:
        return [d["id"] for d in self.details.get("discounts", [])]


class PricingEngine:
    def __init__(self, db: Session):
        self.db = db

    # ── settings ────────────────────────────────────────────────────────
    def _pricing_settings(self, organization_id: int) -> SimpleNamespace:
        """Only the pricing settings column (no row -> defaults), so pricing a
        line never depends on the rest of the configuration table."""
        from app.modules.billing.models import BillingConfiguration

        row = self.db.query(BillingConfiguration.pricing_extra_settings).filter(
            BillingConfiguration.organization_id == organization_id,
        ).first()
        return SimpleNamespace(pricing_extra_settings=row[0] if row else None)

    def discount_stacking(self, organization_id: int) -> str:
        mode = (self._pricing_settings(organization_id).pricing_extra_settings or {}).get("discount_stacking")
        return "stack" if mode == "stack" else "best"

    def _price_places(self, organization_id: int) -> Decimal:
        """Unit-price precision: Pricing Settings -> Price Precision, else the engine's 4 places."""
        from app.modules.billing.services import org_settings

        digits = org_settings.price_precision(self._pricing_settings(organization_id))
        return UNIT_PRICE_PLACES if digits is None else Decimal(1).scaleb(-digits)

    # ── main entry ──────────────────────────────────────────────────────
    def price_line(
        self,
        organization_id: int,
        product_id: int,
        quantity: Any = 1,
        currency: Optional[str] = None,
        customer_id: Optional[int] = None,
        pricing_plan_id: Optional[int] = None,
        on: Optional[date] = None,
        discount_codes: Optional[List[str]] = None,
        for_subscription: bool = False,
    ) -> PricedLine:
        from app.modules.billing.services.price_resolver import PriceResolver

        on = on or date.today()
        qty = _d(quantity or 1)
        resolver = PriceResolver(self.db)
        product = resolver._load_product(organization_id, product_id)
        catalog = _d(product.default_price)
        customer = self._customer(organization_id, customer_id)
        details: Dict[str, Any] = {"catalog_price": float(catalog), "quantity": float(qty)}

        # 1. unit price by precedence
        plan_res = None
        if pricing_plan_id is not None:
            plan_res = resolver.resolve(organization_id, product_id, pricing_plan_id=pricing_plan_id, quantity=qty)
            price, price_currency, source = _d(plan_res.resolved_price), plan_res.currency, SOURCE_PLAN
            details["pricing_plan_id"] = plan_res.pricing_plan_id
        else:
            price, price_currency, source = catalog, product.currency, SOURCE_CATALOG
            hit = None
            if customer is not None and getattr(customer, "price_list_id", None):
                hit = self._price_list_item(organization_id, customer.price_list_id, product_id, qty, on)
                if hit:
                    source = SOURCE_CUSTOMER_LIST
            if hit is None:
                default_list = self._default_price_list(organization_id, on)
                if default_list is not None:
                    hit = self._price_list_item(organization_id, default_list.id, product_id, qty, on)
                    if hit:
                        source = SOURCE_DEFAULT_LIST
            if hit is not None:
                item, plist = hit
                price = _d(item.unit_price)
                price_currency = item.currency or plist.currency
                details["price_list"] = {"id": plist.id, "code": plist.code, "item_id": item.id}

        currency = (currency or price_currency or product.currency or "").upper() or None
        price_currency = (price_currency or currency or "").upper() or None

        # Graduated / lump-sum plan prices are line totals: rules and
        # discounts apply only to per-unit prices.
        price_type = plan_res.resolved_price_type if plan_res else ResolvedPriceType.UNIT.value
        per_unit = price_type == ResolvedPriceType.UNIT.value

        # 2. currency pricing, else FX conversion
        if currency and price_currency and currency != price_currency:
            cp = self._currency_pricing(organization_id, product_id, currency)
            if cp is not None and source == SOURCE_CATALOG:
                price = _d(cp.price)
                details["currency_pricing_id"] = cp.id
            else:
                rate = self._fx(organization_id, price_currency, currency)
                missing = rate is None
                if missing:
                    # No rate: the number stays in price_currency, and the form
                    # must convert it or ask for a price.
                    logger.warning("No exchange rate %s -> %s for org %s", price_currency, currency, organization_id)
                    rate = Decimal("1")
                price = price * rate
                details["fx"] = {"from": price_currency, "to": currency, "rate": float(rate)}
                if missing:
                    details["fx"]["missing"] = True
        list_price = price
        details["list_price"] = float(list_price)

        # 3. pricing rules
        rules_applied: List[Dict[str, Any]] = []
        skipped: List[Dict[str, Any]] = []
        if per_unit:
            for rule in self._rules(organization_id, product, customer, currency, qty, on):
                new_price, effect = self._apply_rule(rule, price, qty)
                if effect is None:
                    skipped.append({"id": rule.id, "code": rule.code, "type": _val(rule.rule_type)})
                    continue
                rules_applied.append({"id": rule.id, "code": rule.code, "type": _val(rule.rule_type),
                                      "effect": effect, "before": float(price), "after": float(new_price)})
                price = new_price
                if not rule.stackable:
                    break
        details["rules"] = rules_applied
        if skipped:
            details["skipped_rules"] = skipped

        # 4. discounts
        applied_discounts: List[Dict[str, Any]] = []
        if per_unit and price > 0:
            candidates = self._discounts(organization_id, product, customer, currency, qty * price, on,
                                         discount_codes, for_subscription)
            price, applied_discounts = self._apply_discounts(organization_id, candidates, price, qty)
        details["discounts"] = applied_discounts
        details["discount_stacking"] = self.discount_stacking(organization_id) if applied_discounts else None

        places = self._price_places(organization_id)
        unit = max(price, Decimal("0")).quantize(places)
        if not per_unit and currency:
            # A lump-sum or graduated price is the LINE TOTAL (after any currency conversion): minor units, half up.
            from app.modules.billing.utils.currency_utils import round_money
            unit = round_money(max(price, Decimal("0")), currency)
        details["unit_price"] = float(unit)
        details["price_source"] = source
        return PricedLine(
            unit_price=unit, base_price=catalog, list_price=list_price.quantize(places),
            price_source=source, currency=currency,
            pricing_plan_id=plan_res.pricing_plan_id if plan_res else None,
            resolved_price_type=price_type,
            pricing_model=plan_res.pricing_model if plan_res else None,
            tier_info=plan_res.tier_info if plan_res else None,
            details=details,
        )

    def applicable_plans(self, organization_id: int, product_id: int, quantity: Any = 1,
                         currency: Optional[str] = None, customer_id: Optional[int] = None,
                         on: Optional[date] = None) -> List[Dict[str, Any]]:
        """Every active pricing plan of the product (flat, tiered, volume and
        graduated) priced for this quantity, cheapest line total first -- the
        invoice wizard preselects the first and lets the user pick."""
        from app.modules.billing.models import PricingPlan

        on = on or date.today()
        plans = self.db.query(PricingPlan).filter(
            PricingPlan.organization_id == organization_id, PricingPlan.product_id == product_id,
            PricingPlan.is_active == True,  # noqa: E712
            PricingPlan.effective_from <= on,
        ).all()
        qty = _d(quantity or 1)
        out = []
        for plan in plans:
            if plan.effective_to and plan.effective_to < on:
                continue
            try:
                priced = self.price_line(organization_id, product_id, qty, currency, customer_id,
                                         pricing_plan_id=plan.id, on=on)
            except Exception as exc:  # noqa: BLE001 - a broken plan is just not offered
                logger.info("Plan %s not applicable: %s", plan.id, exc)
                continue
            total = priced.unit_price if priced.resolved_price_type != ResolvedPriceType.UNIT.value \
                else priced.unit_price * qty
            out.append({
                "pricing_plan_id": plan.id, "name": plan.name, "pricing_model": _val(plan.pricing_model),
                "unit_price": float(priced.unit_price), "line_total": float(total),
                "resolved_price_type": priced.resolved_price_type, "tier_info": priced.tier_info,
            })
        return sorted(out, key=lambda p: p["line_total"])

    def apply_to_line_data(self, organization_id: int, data: Dict[str, Any], currency: Optional[str],
                           customer_id: Optional[int], discount_codes: Optional[List[str]] = None,
                           for_subscription: bool = False) -> PricedLine:
        """Price a document line payload in place (unit_price + provenance)."""
        priced = self.price_line(
            organization_id, data["product_id"], data.get("quantity", 1), currency, customer_id,
            pricing_plan_id=data.get("pricing_plan_id"), discount_codes=discount_codes,
            for_subscription=for_subscription,
        )
        data["unit_price"] = priced.unit_price
        data["base_price"] = priced.base_price
        data["resolved_price"] = priced.unit_price
        data["pricing_plan_id"] = priced.pricing_plan_id
        data["price_source"] = priced.price_source
        data["resolved_price_type"] = priced.resolved_price_type
        data["pricing_details"] = priced.details
        return priced

    # ── what was actually applied (pricing dashboard / reports) ─────────
    def applied_summary(self, organization_id: int, date_from: Optional[date] = None,
                        date_to: Optional[date] = None) -> Dict[str, Any]:
        """From ISSUED invoices (billed: not draft / cancelled, by issue
        date), in base currency: revenue by price source, discounts given
        (engine discounts + manual line discounts) and pricing-rule usage."""
        from app.modules.billing.models import Invoice, InvoiceItem
        from app.modules.billing.services.metrics import billed_invoice_clause, build_currency_rates

        from app.modules.billing.services.settings_service import BillingConfigurationService
        rates = build_currency_rates(self.db, organization_id)
        q = (self.db.query(InvoiceItem, Invoice.currency)
             .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
             .filter(Invoice.organization_id == organization_id, Invoice.is_active == True,  # noqa: E712
                     billed_invoice_clause()))
        if date_from:
            q = q.filter(Invoice.issue_date >= date_from)
        if date_to:
            q = q.filter(Invoice.issue_date <= date_to)
        by_source: Dict[str, Dict[str, Any]] = {}
        rules: Dict[Any, Dict[str, Any]] = {}
        discounts: Dict[Any, Dict[str, Any]] = {}
        manual_discount = Decimal("0")
        for item, currency in q.all():
            rate = _d(rates.get((currency or "").upper(), 1.0))
            qty = _d(item.quantity)
            source = _val(item.price_source) or "manual"
            bucket = by_source.setdefault(source, {"price_source": source, "lines": 0, "revenue": Decimal("0")})
            bucket["lines"] += 1
            bucket["revenue"] += _d(item.total) * rate
            manual_discount += _d(item.discount_amount) * rate
            info = item.pricing_details or {}
            for r in info.get("rules", []):
                row = rules.setdefault(r["id"], {"id": r["id"], "code": r.get("code"), "type": r.get("type"),
                                                 "lines": 0, "price_reduction": Decimal("0")})
                row["lines"] += 1
                row["price_reduction"] += (_d(r.get("before")) - _d(r.get("after"))) * qty * rate
            for d in info.get("discounts", []):
                row = discounts.setdefault(d["id"], {"id": d["id"], "code": d.get("code"), "name": d.get("name"),
                                                     "lines": 0, "amount": Decimal("0")})
                row["lines"] += 1
                row["amount"] += _d(d.get("amount_per_unit")) * qty * rate

        base = BillingConfigurationService(self.db).get_default_currency(organization_id)

        def money(v):
            # R2-15: Decimal quantized to the base currency's minor units (JPY 0, GBP 2, KWD 3), then a number
            return money_json(Decimal(v), base)

        engine_discount = sum((row["amount"] for row in discounts.values()), Decimal("0"))
        return {
            "revenue_by_price_source": sorted(
                ({**b, "revenue": money(b["revenue"])} for b in by_source.values()), key=lambda b: -b["revenue"]),
            "discount_given": money(engine_discount + manual_discount),
            "engine_discount": money(engine_discount),
            "manual_line_discount": money(manual_discount),
            "discounts": sorted(({**r, "amount": money(r["amount"])} for r in discounts.values()),
                                key=lambda r: -r["amount"]),
            "rule_usage": sorted(({**r, "price_reduction": money(r["price_reduction"])} for r in rules.values()),
                                 key=lambda r: -r["lines"]),
        }

    # ── discount usage, logged when an invoice is issued ────────────────
    def log_discount_usage_for_invoice(self, invoice) -> int:
        """One DiscountUsage per (discount, invoice); idempotent. Increments
        Discount.usage_count and marks a discount EXHAUSTED at its limit."""
        from app.modules.billing.models import DiscountUsage, InvoiceItem

        items = self.db.query(InvoiceItem).filter(
            InvoiceItem.invoice_id == invoice.id, InvoiceItem.organization_id == invoice.organization_id,
        ).all()
        amounts: Dict[int, Decimal] = {}
        order_amount = Decimal("0")
        for item in items:
            info = getattr(item, "pricing_details", None) or {}
            qty = _d(item.quantity)
            order_amount += _d(item.unit_price) * qty
            for d in info.get("discounts", []):
                amounts[d["id"]] = amounts.get(d["id"], Decimal("0")) + _d(d.get("amount_per_unit")) * qty
        logged = 0
        for discount_id, amount in amounts.items():
            exists = self.db.query(DiscountUsage.id).filter(
                DiscountUsage.discount_id == discount_id, DiscountUsage.invoice_id == invoice.id,
            ).first()
            if exists:
                continue
            self.db.add(DiscountUsage(
                organization_id=invoice.organization_id, discount_id=discount_id, customer_id=invoice.customer_id,
                invoice_id=invoice.id, order_amount=round_money(order_amount, invoice.currency),
                discount_amount=round_money(amount, invoice.currency),
            ))
            discount = self.db.get(Discount, discount_id)
            if discount is not None:
                discount.usage_count = (discount.usage_count or 0) + 1
                if discount.usage_limit and discount.usage_count >= discount.usage_limit:
                    discount.status = DiscountStatus.EXHAUSTED
            logged += 1
        if logged:
            self.db.commit()
        return logged

    # ── helpers ─────────────────────────────────────────────────────────
    def _customer(self, organization_id: int, customer_id: Optional[int]):
        if not customer_id:
            return None
        from app.modules.billing.models import BillingCustomer

        return self.db.query(BillingCustomer).filter(
            BillingCustomer.id == customer_id, BillingCustomer.organization_id == organization_id,
        ).first()

    def _default_price_list(self, organization_id: int, on: date) -> Optional[PriceList]:
        rows = self.db.query(PriceList).filter(
            PriceList.organization_id == organization_id, PriceList.is_default == True,  # noqa: E712
            PriceList.is_active == True, PriceList.deleted_at.is_(None),  # noqa: E712
        ).all()
        for plist in rows:
            if self._list_live(plist, on):
                return plist
        return None

    @staticmethod
    def _list_live(plist: PriceList, on: date) -> bool:
        return (plist.status == PriceListStatus.ACTIVE and plist.is_active and plist.deleted_at is None
                and plist.effective_from <= on and (plist.effective_to is None or plist.effective_to >= on))

    def _price_list_item(self, organization_id: int, price_list_id: int, product_id: int, qty: Decimal, on: date):
        plist = self.db.query(PriceList).filter(
            PriceList.id == price_list_id, PriceList.organization_id == organization_id,
        ).first()
        if plist is None or not self._list_live(plist, on):
            return None
        items = self.db.query(PriceListItem).filter(
            PriceListItem.price_list_id == plist.id, PriceListItem.product_id == product_id,
            PriceListItem.is_active == True,  # noqa: E712
        ).order_by(PriceListItem.min_quantity.desc()).all()
        for item in items:  # the highest quantity break the line reaches
            if qty >= _d(item.min_quantity or 1) and (item.max_quantity is None or qty <= _d(item.max_quantity)):
                return item, plist
        return None

    def _currency_pricing(self, organization_id: int, product_id: int, currency: str) -> Optional[CurrencyPricing]:
        return self.db.query(CurrencyPricing).filter(
            CurrencyPricing.organization_id == organization_id, CurrencyPricing.product_id == product_id,
            CurrencyPricing.currency == currency, CurrencyPricing.is_active == True,  # noqa: E712
            CurrencyPricing.deleted_at.is_(None),
        ).first()

    def _fx(self, organization_id: int, from_currency: str, to_currency: str) -> Optional[Decimal]:
        """Cached rates only (never a live API call). None when the pair has no
        rate. The exchange_rate_usd / _inr ... fields are not used: they are
        seeded with placeholder values, not fetched rates."""
        from app.modules.billing.services.exchange_rate_service import ExchangeRateService

        config = ExchangeRateService(self.db).repo.get_currency_view(organization_id)
        if config is None:
            return None
        cached = config.exchange_rates if isinstance(config.exchange_rates, dict) else {}
        try:
            # Unrounded, so 2490 / 83 is exactly 30 and not 29.9995.
            from_rate, to_rate = _d(cached.get(from_currency)), _d(cached.get(to_currency))
            if from_rate > 0 and to_rate > 0:
                return to_rate / from_rate
        except InvalidOperation:
            pass
        return None

    def _rules(self, organization_id: int, product: Product, customer, currency: Optional[str],
               qty: Decimal, on: date) -> List[PricingRule]:
        from app.modules.billing.repositories.catalog import PricingRuleRepository

        rules = PricingRuleRepository(self.db).get_applicable_rules(
            organization_id, product_id=product.id, customer_id=getattr(customer, "id", None),
            date=on,
        )
        country = (getattr(customer, "billing_country", None) or "").strip().lower()
        out = []
        for r in rules:
            if r.deleted_at is not None:
                continue
            if r.product_id and r.product_id != product.id:
                continue
            if r.customer_id and r.customer_id != getattr(customer, "id", None):
                continue
            if r.product_category_id and r.product_category_id != product.category_id:
                continue
            if r.customer_group or r.region:
                continue  # customers carry no group / region yet
            if r.country and r.country.strip().lower() != country:
                continue
            if r.currency and currency and r.currency.upper() != currency:
                continue
            if r.requires_approval and not r.approved_at:
                continue
            if r.usage_limit and (r.usage_count or 0) >= r.usage_limit:
                continue
            if r.min_quantity and qty < r.min_quantity:
                continue
            if r.max_quantity and qty > r.max_quantity:
                continue
            out.append(r)
        return out  # already highest priority first

    def _apply_rule(self, rule: PricingRule, price: Decimal, qty: Decimal):
        kind = _val(rule.rule_type)
        value = _d(rule.value)
        fixed = (rule.value_type or "percentage").lower() in ("fixed", "amount", "fixed_amount")
        if kind in ("percentage_discount", "date_based_pricing", "organization_pricing"):
            if fixed:
                return price - value, f"-{value} per unit"
            return price * (Decimal("100") - value) / Decimal("100"), f"-{value}%"
        if kind == "fixed_discount":
            return price - value, f"-{value} per unit"
        if kind == "customer_pricing":
            if fixed:
                return value, f"price {value}"
            return price * (Decimal("100") - value) / Decimal("100"), f"-{value}%"
        if kind in ("tier_pricing", "volume_pricing", "quantity_break"):
            tiers = self.db.query(PricingRuleTier).filter(PricingRuleTier.pricing_rule_id == rule.id) \
                .order_by(PricingRuleTier.from_quantity).all()
            tier = None
            for t in tiers:
                if qty >= t.from_quantity and (t.to_quantity is None or qty <= t.to_quantity):
                    tier = t
            if tier is None:
                if tiers:
                    return price, None
                # No tier rows: the rule's own value applies within its quantity bounds.
                if fixed:
                    return price - value, f"-{value} per unit"
                return price * (Decimal("100") - value) / Decimal("100"), f"-{value}%"
            if tier.unit_price is not None:
                return _d(tier.unit_price), f"tier {tier.from_quantity}+ price {tier.unit_price}"
            if tier.discount_percentage is not None:
                pct = _d(tier.discount_percentage)
                return price * (Decimal("100") - pct) / Decimal("100"), f"tier {tier.from_quantity}+ -{pct}%"
            if tier.discount_amount is not None:
                return price - _d(tier.discount_amount), f"tier {tier.from_quantity}+ -{tier.discount_amount}"
            return price, None
        return price, None  # buy_get, bundle, regional, loyalty: not applied

    def _discounts(self, organization_id: int, product: Product, customer, currency: Optional[str],
                   line_amount: Decimal, on: date, codes: Optional[List[str]], for_subscription: bool) -> List[Discount]:
        from app.modules.billing.repositories.catalog import DiscountRepository

        found = DiscountRepository(self.db).list_valid_for_order(
            organization_id, order_amount=line_amount, customer_id=getattr(customer, "id", None),
            product_ids=[product.id], category_ids=[product.category_id] if product.category_id else None,
        )
        wanted = {c.strip().upper() for c in (codes or []) if c and c.strip()}
        now = datetime.combine(on, datetime.max.time()) if on != date.today() else utc_now_naive()
        out = []
        for d in found:
            if d.deleted_at is not None or d.status != DiscountStatus.ACTIVE:
                continue
            if d.valid_from and d.valid_from > now:
                continue
            if d.requires_approval and not d.approved_at:
                continue
            if d.usage_limit and (d.usage_count or 0) >= d.usage_limit:
                continue
            if not (d.auto_apply or (d.code and d.code.upper() in wanted)):
                continue  # a coupon applies only with its code
            if d.currency and currency and d.currency.upper() != currency:
                continue
            excluded = {str(x) for x in (d.excluded_product_ids or [])}
            if str(product.id) in excluded:
                continue
            if for_subscription and not d.applies_to_subscription:
                continue
            if d.first_order_only and customer is not None and self._has_prior_invoice(organization_id, customer.id):
                continue
            out.append(d)
        return out

    def _has_prior_invoice(self, organization_id: int, customer_id: int) -> bool:
        from app.modules.billing.models import Invoice, InvoiceStatus

        return self.db.query(Invoice.id).filter(
            Invoice.organization_id == organization_id, Invoice.customer_id == customer_id,
            Invoice.status.notin_([InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED]),
        ).first() is not None

    def _apply_discounts(self, organization_id: int, candidates: List[Discount], price: Decimal, qty: Decimal):
        def per_unit_amount(d: Discount, on_price: Decimal) -> Decimal:
            value = _d(d.discount_value)
            amount = value if (d.value_type or "percentage").lower() in ("fixed", "amount", "fixed_amount") \
                else on_price * value / Decimal("100")
            if d.max_discount_amount is not None and qty > 0:
                amount = min(amount, _d(d.max_discount_amount) / qty)  # cap is per line
            return max(min(amount, on_price), Decimal("0"))

        if not candidates:
            return price, []
        applied: List[Dict[str, Any]] = []
        if self.discount_stacking(organization_id) == "best":
            best = max(candidates, key=lambda d: per_unit_amount(d, price))
            amount = per_unit_amount(best, price)
            applied.append(_discount_entry(best, amount))
            return price - amount, applied
        stackable = [d for d in candidates if d.stackable]
        lone = [d for d in candidates if not d.stackable]
        # Stack every stackable discount; a non-stackable one only applies
        # alone, when it beats the whole stack.
        stacked_price = price
        stack_entries = []
        for d in stackable:
            amount = per_unit_amount(d, stacked_price)
            stack_entries.append(_discount_entry(d, amount))
            stacked_price -= amount
        best_lone = max(lone, key=lambda d: per_unit_amount(d, price)) if lone else None
        if best_lone is not None and price - per_unit_amount(best_lone, price) < stacked_price:
            amount = per_unit_amount(best_lone, price)
            return price - amount, [_discount_entry(best_lone, amount)]
        return stacked_price, stack_entries


def _discount_entry(d: Discount, amount: Decimal) -> Dict[str, Any]:
    return {"id": d.id, "code": d.code, "name": d.name, "amount_per_unit": float(amount.quantize(UNIT_PRICE_PLACES))}


def _val(v):
    return getattr(v, "value", v)
