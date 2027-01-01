"""The VAT invoice design of 1 January 2027 (item 397): everything it says, worked out once.

`view()` gives the finished texts of one invoice. The PDF (`vat_invoice_pdf`), the email and the customer's page all print that
same view, so a number can never differ between them. Read-only: every amount comes from the stored invoice and its lines;
nothing here works out tax or changes a figure.

Who gets it: a UK seller with a VAT number, and an Australian GST seller (the same layout with "GST" words).
Which invoices: drafts, and invoices issued since this design exists. An issued invoice remembers its design and whether it was
issued by a test organization (`issued_details`, in the details saved at issue). One issued before keeps its old design.
"""
import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.modules.billing.services import issued_details
from app.modules.billing.services import uk_vat_document as facts
from app.modules.billing.utils.document_dates import current_date, date_style
from app.modules.billing.utils.money_display import current_prefs, display_number, money_display

ZERO = Decimal("0")
NOT_YET = "Not worked out yet"
NONE = "—"
#: Texts the system writes in an invoice's notes for the seller's own staff. Never shown to the customer.
_INTERNAL_NOTES = ("Auto-generated from subscription ", "Plan change proration for subscription ")
_COUNTRY = {"GB": "UK", "AU": "Australia"}
_NO_VAT_INVOICE = {"EXEMPT", "OUT_OF_SCOPE", "NON_TAXABLE_BY_RULE"}


def _dec(value: Any) -> Decimal:
    return Decimal(str(value)) if value is not None else ZERO


def _clean(value: Any) -> str:
    return str(value).strip() if value is not None else ""


# ── which design, and the test banner ────────────────────────────────────────────────────────────────────────────

def is_test_document_organization(db: Optional[Session], organization_id: Optional[int]) -> bool:
    """Sandbox, Demo and QA Automation organizations. Internal and Pilot ones are real companies that send real invoices."""
    from app.core.company_numbers import has_test_classification

    return has_test_classification(db, organization_id)


def _design(db: Optional[Session], invoice) -> Tuple[bool, bool]:
    """(this design, a test document)."""
    saved = issued_details.saved_marks(db, invoice)
    if saved is not None:
        return saved["design"] >= issued_details.VAT_INVOICE_DESIGN, saved["test_document"]
    status = _clean(getattr(getattr(invoice, "status", None), "value", getattr(invoice, "status", None))).lower()
    if status != "draft":
        return False, False                                            # issued before the details were saved
    return True, is_test_document_organization(db, getattr(invoice, "organization_id", None))


# ── texts ────────────────────────────────────────────────────────────────────────────────────────────────────────

def money(value: Any, currency: str, seller_country: Optional[str] = None) -> str:
    """"£1,234.50", "-£5.00"; "AED 20.00" for a currency without a sign everybody knows."""
    code = _clean(currency).upper()
    australian = seller_country == "AU"
    sign = {"GBP": "£", "EUR": "€", "USD": "US$" if australian else "$", "AUD": "$" if australian else "A$"}.get(code)
    amount = _dec(value)
    text = display_number(abs(amount), code)
    minus = "-" if amount < 0 and text.strip("0.,") else ""
    return f"{minus}{sign}{text}" if sign else f"{minus}{code} {text}".strip()


def _unit_money(value: Decimal, currency: str, country: Optional[str]) -> str:
    """A price per unit: in pence when it is a whole number of pence, else with as many decimals as it needs, six at most."""
    from app.modules.billing.utils.currency_utils import get_currency_decimal_digits

    digits = get_currency_decimal_digits(currency)
    exact = value.quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    if exact == exact.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP):
        return money(value, currency, country)
    whole, _, decimals = f"{exact:,.6f}".partition(".")
    sign = money(0, currency, country)
    return f"{sign[:sign.index('0')]}{whole}.{decimals.rstrip('0').ljust(digits, '0')}"


def _quantity(value: Any) -> str:
    return f"{_dec(value).normalize():f}"


def split_description(text: Any) -> Tuple[str, str]:
    """The line's own stored text in two: the name, and what follows its first comma or dash. Commas inside brackets do not count."""
    text = re.sub(r"[ \t]+", " ", _clean(text))
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            if depth == 0 and text[i:].startswith("(subscription ") and i:
                return text[:i].strip(), _sentence(re.sub(r"^\((subscription [^)]*)\)", r"\1", text[i:]))
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif depth == 0 and i and (ch == "\n" or text[i:].startswith((", ", " — ", " – "))):
            return text[:i].strip(), _sentence(re.sub(r"^\s*[,—–]?\s*", "", text[i:]))
    return text, ""


def _sentence(text: str) -> str:
    text = text.strip()
    return text[:1].upper() + text[1:]


def period_text(start: date, end: date) -> str:
    """"1–31 Jan 2027", "15 Jan – 14 Feb 2027", "1 Dec 2026 – 30 Nov 2027"."""
    if start == end:
        return f"{end.day} {end:%b} {end.year}"
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day}–{end.day} {end:%b} {end.year}"
    first = f"{start.day} {start:%b}" + (f" {start.year}" if start.year != end.year else "")
    return f"{first} – {end.day} {end:%b} {end.year}"


def service_period(start: Optional[date], next_start: Optional[date]) -> Optional[dict]:
    """What a subscription's invoice line keeps about the time it bills (InvoiceItem.pricing_details["service_period"]). The last
    day is the day before the next period starts. None for a one-time charge."""
    if not start or not next_start or next_start <= start:
        return None
    return {"start": start.isoformat(), "end": (next_start - timedelta(days=1)).isoformat()}


def _line_period(item) -> Optional[str]:
    saved = (getattr(item, "pricing_details", None) or {}).get("service_period")
    try:
        return period_text(date.fromisoformat(saved["start"]), date.fromisoformat(saved["end"])) if saved else None
    except (KeyError, TypeError, ValueError):
        return None


def customer_notes(invoice) -> str:
    """The invoice's notes, unless the system wrote them for the seller's staff."""
    notes = _clean(getattr(invoice, "notes", None))
    return "" if notes.startswith(_INTERNAL_NOTES) else notes


# ── the view ─────────────────────────────────────────────────────────────────────────────────────────────────────

def view(db: Optional[Session], invoice, items, customer, org_config) -> Optional[Dict[str, Any]]:
    """The finished texts, or None when this invoice has another design (`_design`, `facts.invoice_facts`)."""
    from app.modules.billing.services.issuing_company import issuing_config

    chosen, test = _design(db, invoice)
    if not chosen:
        return None
    is_draft = issued_details.saved_marks(db, invoice) is None          # the email that issues a draft already holds its details
    config = issuing_config(db, invoice, org_config)
    uk = facts.invoice_facts(db, invoice, items, config)
    if uk is None:
        return None
    from app.modules.billing.services.pdf_service import _governed_draft_without_tax

    uk.vat_not_worked_out = _governed_draft_without_tax(db, invoice)
    with date_style(db, invoice, org_config), money_display(config):
        return _view(db, invoice, list(items), issued_details.customer(db, invoice, customer), config, uk, test, is_draft)


def _unit_prices(item, line, qty: Decimal, net: Decimal, gross: Decimal) -> Tuple[Decimal, Decimal]:
    """(net, gross) per unit after the line's own discount. The line's amounts decide: a price that does not lead to them (a price
    for the whole line, say) is replaced by the line's amount divided by its quantity."""
    if qty == 1:
        return net, gross
    price = _dec(item.unit_price) * (1 - _dec(item.discount_percentage) / 100)
    rate = 1 + _dec(item.tax_percentage) / 100
    unit_net, unit_gross = (price / rate, price) if item.is_tax_inclusive else (price, price * rate)
    near = Decimal("0.011") + Decimal("0.00005") * qty                   # the stored price has four decimals
    if abs(unit_net * qty - net) > near or abs(unit_gross * qty - gross) > near:
        return net / qty, gross / qty
    return unit_net, unit_gross


def _banner(seller, test: bool, is_draft: bool) -> Optional[str]:
    """Test documents, and a UK draft (spec v2.0: a document that is not a VAT invoice says so). Australia: test documents only."""
    kind = "TEST" if test else "DRAFT" if is_draft and seller.is_gb else None
    return f"{kind} — NOT A VALID {'TAX' if seller.is_au else 'VAT'} INVOICE" if kind else None


def _view(db, invoice, items, customer, config, uk, test: bool, is_draft: bool = False) -> Dict[str, Any]:
    seller, terms = uk.seller, uk.seller.terms
    word, country = terms.tax, seller.country_code
    currency = _clean(getattr(invoice, "currency", None)) or _clean(getattr(config, "base_currency", None)) or "GBP"
    cash = lambda v: money(v, currency, country)  # noqa: E731
    held = uk.vat_not_worked_out
    # A UK draft prints no number: one is reserved for it, but it is not an invoice yet.
    unnumbered = is_draft and seller.is_gb
    number = "Draft" if unnumbered else _clean(invoice.invoice_number) or f"#{invoice.id}"
    total, tax, round_off = _dec(invoice.total_amount), _dec(invoice.tax_amount), _dec(getattr(invoice, "round_off", None))
    shipping = _dec(getattr(invoice, "shipping_amount", None))

    periods = [_line_period(i) for i in items]
    one_period = periods[0] if periods and periods[0] and len(set(periods)) == 1 else None
    lines, groups = [], {}
    lines_net = lines_tax = ZERO
    for item, period in zip(items, periods):
        line, qty = uk.lines[item.id], _dec(item.quantity)
        gross, inclusive = _dec(item.total), bool(getattr(item, "is_tax_inclusive", False))
        line_tax = _dec(item.tax_amount)
        unit_net, unit_gross = _unit_prices(item, line, qty, line.net, gross)
        title, detail = split_description(item.description)
        notes = []
        if _dec(item.discount_percentage):
            notes.append(f"{_unit_money(_dec(item.unit_price), currency, country)} less {facts.rate_text(item.discount_percentage)} "
                         f"discount ({cash(-_dec(item.discount_amount))})")
        if period and not one_period:
            notes.append(f"Service period: {period}")
        row = {"title": title, "detail": detail, "notes": notes, "qty": _quantity(qty),
               "net_unit": _unit_money(unit_net, currency, country), "gross_unit": _unit_money(unit_gross, currency, country),
               "rate": line.rate_label, "net": cash(line.net), "tax": cash(line_tax), "gross": cash(gross)}
        if held:                                                       # an unknown tax is never printed as 0%
            row.update(rate="Not worked out", tax=NONE)
            row.update(dict.fromkeys(("net_unit", "net") if inclusive else ("gross_unit", "gross"), NONE))
        lines.append(row)
        lines_net, lines_tax = lines_net + line.net, lines_tax + line_tax
        key = (-_dec(item.tax_percentage), line.rate_label)
        have = groups.get(key, (ZERO, ZERO))
        groups[key] = (have[0] + line.net, have[1] + line_tax)
    later_discount = lines_net + shipping - uk.total_excluding_vat      # taken off after tax; before tax it is inside the lines
    pennies = tax - lines_tax
    if groups and pennies and abs(pennies) <= Decimal("0.01") * len(items):
        # Tax rounded once for the whole invoice: the largest rate carries the difference, so the summary equals the totals.
        largest = max(groups, key=lambda k: groups[k][1])
        groups[largest] = (groups[largest][0] - pennies, groups[largest][1] + pennies)
        lines_net, later_discount = lines_net - pennies, later_discount - pennies

    # ── tax by rate, and the totals ──
    all_inclusive = bool(items) and all(bool(getattr(i, "is_tax_inclusive", False)) for i in items)
    summary = [[label, cash(net), cash(amount)] for (_, label), (net, amount) in sorted(groups.items())]
    rates = [(label, amount) for (negative_rate, label), (_, amount) in sorted(groups.items()) if negative_rate]
    if sum((a for _, a in rates), ZERO) != tax:
        rates = []                                                     # the lines do not say how this tax is made up
    totals: List[Dict[str, str]] = []

    def add(label: str, value: str, kind: str = "") -> None:
        totals.append({"label": label, "value": value, "kind": kind})

    if held:
        add(word, NOT_YET)
        add(f"Total {'including' if all_inclusive else 'before'} {word}", cash(total), "total")
        summary = [[NOT_YET, NONE, NONE]]
    else:
        if later_discount or shipping:
            add(f"Lines excluding {word}", cash(lines_net))
        if later_discount:
            pct = _dec(getattr(invoice, "discount_percentage", None))
            add(f"Discount ({facts.rate_text(pct)})" if pct else "Discount", cash(-later_discount))
        if shipping:
            add("Shipping", cash(shipping))
        add(f"Subtotal excluding {word}", cash(uk.total_excluding_vat))
        for label, amount in rates:
            add(f"{word} at {label}", cash(amount))
        if not rates:
            add(word, cash(tax))
        if round_off:
            add("Round off", cash(round_off))
        add(f"Total including {word}", cash(total), "total")
    balance = total if getattr(invoice, "balance_due", None) is None else _dec(invoice.balance_due)
    add("Payments / credits allocated", cash(total - balance))

    statements = []
    if all_inclusive:
        statements.append(f"Prices include {word} where applicable.")
    if _dec(getattr(invoice, "discount_percentage", None)) and not later_discount and not held:
        statements.append(f"The invoice discount of {facts.rate_text(invoice.discount_percentage)} is already taken off every line.")
    if uk.no_vat_total is not None and not held:
        statements.append(f"No {word} is charged on {'the lines at 0%' if tax else 'this invoice'}.")

    # ── the words around the figures ──
    from app.config import settings
    from app.modules.tax.enums import EntityTaxRegime

    governed = uk.governed or getattr(seller.entity, "tax_regime", None) == EntityTaxRegime.GOVERNED
    outcomes = {line.outcome for line in uk.lines.values()}
    taxable = not held and not (outcomes and outcomes <= _NO_VAT_INVOICE)
    if seller.is_au:
        title = terms.invoice_title if taxable and tax else "Invoice"
    else:
        title = "VAT Invoice" if governed and taxable else "Invoice"
    due = getattr(invoice, "due_date", None)
    details = [["Invoice date", _short(invoice.issue_date)]]
    if seller.is_gb and is_draft and not getattr(invoice, "tax_date", None):
        details.append(["VAT tax point", "Not set yet"])               # a person enters it: the invoice date never stands in for it
    elif seller.is_gb and (settings.UK_ALWAYS_SHOW_TAX_POINT == "on" or facts.tax_point(invoice) is not None):
        details.append(["VAT tax point", _short(getattr(invoice, "tax_date", None) or invoice.issue_date)])
    details.append(["Payment due", _short(due) or "On receipt"])
    payment_terms = _clean(getattr(invoice, "payment_terms", None)).replace("_", " ")
    if payment_terms:
        details.append(["Payment terms", payment_terms[:1].upper() + payment_terms[1:]])
    if _clean(getattr(invoice, "po_number", None)):
        details.append(["Your reference", _clean(invoice.po_number)])
    details.append(["Currency", currency])
    if balance <= 0 < total:
        pay_by = "Paid in full"
    else:
        pay_by = f"Pay by {current_date(due)}" if due else "Payment due on receipt"

    support = ", ".join(filter(None, [
        _clean(getattr(config, "support_email", None)) or _clean(getattr(config, "billing_email", None)),
        _clean(getattr(config, "billing_phone", None))]))
    legal = seller.legal_name or facts.heading_name(seller)
    terms_text = getattr(config, "invoice_terms_and_conditions", None) or getattr(config, "invoice_terms", None)
    return {
        "design": issued_details.VAT_INVOICE_DESIGN, "country": country, "tax_word": word,
        "title": title.upper(), "number": number, "currency": currency,
        "test_banner": _banner(seller, test, is_draft),
        "brand": _brand(seller), "brand_country": _COUNTRY.get(country, ""),
        "supplier": {"name": legal, "lines": _supplier_lines(db, invoice, seller, config, support)},
        "details": details,
        "bill_to": {"name": _clean(getattr(customer, "company_name", None)) or _clean(getattr(customer, "display_name", None)),
                    "lines": _customer_lines(db, invoice, customer, terms)},
        "balance": {"label": f"BALANCE DUE / {currency}", "amount": cash(balance), "note": pay_by},
        "service_period": one_period,
        "columns": ["Description", "Qty", "Net/unit", "Gross/unit", "Rate", "Net", word, "Gross"],
        "lines": lines, "statements": statements,
        "summary": {"title": f"{word} SUMMARY", "columns": [f"{word} rate", "Taxable net", f"{word} charged"], "rows": summary},
        "totals": totals, "balance_payable": cash(balance),
        "payment": {"quote": "" if unnumbered else f"Quote {number} when making payment.",
                    "instructions": [t.strip() for t in _clean(terms_text).splitlines() if t.strip()],
                    "support": f"Questions about this invoice: {support}" if support else ""},
        "notes": customer_notes(invoice),
        "footer": legal,
    }


def _short(value: Any) -> str:
    """"31 Dec 2026", or the organization's own Date Format."""
    if not value or not hasattr(value, "strftime"):
        return _clean(value)
    own = current_prefs().get("date_pattern")
    return value.strftime(own) if own and current_date(value) == value.strftime(own) else f"{value.day} {value:%b} {value.year}"


def _brand(seller) -> str:
    """The name the company trades under; its legal name when it has no other (item 366: "NA" is not a name). The organization's own
    company on manual tax keeps its name in Billing Settings."""
    from app.modules.billing.services.issuing_company import _name, _organization_name, _replaces_settings
    from app.modules.tax.company_name import real

    if not _replaces_settings(seller.entity):
        typed = real(seller.trading_name) or (_organization_name(seller.entity) if seller.entity is not None else "")
        if typed:
            return typed
    own = _name(seller.entity, getattr(seller.entity, "display_name", None)) if seller.entity is not None else ""
    return own or seller.trading_name or seller.legal_name


def _supplier_lines(db, invoice, seller, config, support: str) -> List[str]:
    from app.modules.billing.services import document_identifiers as ids

    lines = list(seller.address_lines)
    lines.append(f"{'VAT No:' if seller.is_gb else 'ABN'} {seller.vat_number}")
    company = _clean(getattr(seller.entity, "registration_number", None)) or _clean(seller.company_registration)
    if company and facts.normalise_vat(company) == facts.normalise_vat(seller.vat_number):
        company = ""
    if company:
        lines.append(f"Company No: {company}")
    organization_id = getattr(invoice, "organization_id", None)
    more = ids.seller_tax_lines(db, organization_id, invoice, [seller.vat_number, company])
    lines += facts.without_number(facts.without_number(more, seller.vat_number), company or "-")
    if support:
        lines.append(f"Billing support: {support}")
    return lines


def _customer_lines(db, invoice, customer, terms) -> List[str]:
    address = _clean(getattr(customer, "billing_address", None))
    lines = [part.strip() for part in address.splitlines() if part.strip()]
    country = _clean(getattr(customer, "billing_country", None))
    country = facts._country_name(country.upper()) if len(country) == 2 else country
    if country and country.lower() not in address.lower():
        lines.append(country)
    for line in facts.buyer_lines(db, getattr(invoice, "organization_id", None), customer, terms):
        lines.append(re.sub(r"^(VAT No)\. ", r"\1: ", line))
    account = _clean(getattr(customer, "customer_code", None))
    if account:
        lines.append(f"Account: {account}")
    return lines
