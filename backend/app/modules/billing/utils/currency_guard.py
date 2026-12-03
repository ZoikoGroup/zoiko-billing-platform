"""R2-15: the "fully covered currencies" guard for NEW documents.

Money columns hold 3 decimals and the services round by the currency's own minor units (JPY 0, GBP 2, KWD 3),
but only the currencies whose every path is verified end to end in tests are open for NEW documents (quotes,
contracts, invoices, credit notes, debit notes, subscriptions). Any other currency whose minor units are not 2
(for example KRW, BHD, OMR, JOD, TND, CLP, CLF, UYW) is refused at creation with CURRENCY_NOT_SUPPORTED_YET.
Existing documents in those currencies stay readable: the guard only runs when a document is inserted.

Single allow-list: fully_covered_currencies(). A code the ISO table does not know is not judged here (the
existing currency validation handles it); a 2-decimal code is always open (nothing changed for it).

Verified end to end (tests/test_money_columns_r215.py + test_money_columns_r26.py): JPY (0 decimals) and KWD
(3 decimals), alongside the 2-decimal currencies. To open another currency, verify it the same way and add it
to VERIFIED_NON_STANDARD_CURRENCIES below (a reviewed code change).
"""
from typing import FrozenSet, Optional

from app.core.exceptions import ZoikoException
from app.modules.tax.currencies import ISO_4217_MINOR_UNITS

ERROR_CODE = "CURRENCY_NOT_SUPPORTED_YET"

# Currencies with 0 or 3 decimals that have been verified through every money path.
VERIFIED_NON_STANDARD_CURRENCIES: FrozenSet[str] = frozenset({"JPY", "KWD"})


def fully_covered_currencies() -> FrozenSet[str]:
    """Every currency open for new documents: all 2-decimal ISO currencies plus the verified 0/3-decimal ones."""
    two_decimal = {code for code, digits in ISO_4217_MINOR_UNITS.items() if digits == 2}
    return frozenset(two_decimal | set(VERIFIED_NON_STANDARD_CURRENCIES))


def is_currency_open_for_new_documents(currency: Optional[str]) -> bool:
    code = (currency or "").strip().upper()
    if not code or code not in ISO_4217_MINOR_UNITS:
        return True                       # no currency yet / unknown to ISO: other validation decides
    return code in fully_covered_currencies()


class CurrencyNotSupportedYet(ZoikoException):
    def __init__(self, currency: str, document_type: str):
        code = (currency or "").strip().upper()
        message = (
            f"New {document_type} in {code} are not available yet: {code} amounts are not fully supported "
            "across invoicing, payments and reports. Existing documents in this currency stay available. "
            "Please use another currency or contact support."
        )
        super().__init__(400, ERROR_CODE, message, extra={"currency": code, "document_type": document_type})


def assert_currency_supported(currency: Optional[str], document_type: str = "documents") -> None:
    if not is_currency_open_for_new_documents(currency):
        raise CurrencyNotSupportedYet(currency, document_type)


def register_currency_guard(*model_labels) -> None:
    """Backstop on insert, so a document built by any path (subscription renewal, late fee invoice, import,
    governed debit/credit note) is checked, not only the services that call assert_currency_supported first.
    `model_labels`: (Model, "plural label") pairs."""
    from sqlalchemy import event

    def make(label):
        def _before_insert(_mapper, _connection, target):
            assert_currency_supported(getattr(target, "currency", None), label)
        return _before_insert

    for model, label in model_labels:
        event.listen(model, "before_insert", make(label))
