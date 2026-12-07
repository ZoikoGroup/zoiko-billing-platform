"""Statutory FX fence (Doc 02 §13; gap map P0).

The commercial rate service (billing/services/exchange_rate_service.py:
open.er-api with a hardcoded fallback) may price a line, but it must never
decide a tax amount. Doc 02 §13 names that source as never acceptable for tax.

Today the governed engine is safe by construction:
  * native packs refuse a document not priced in their own currency
    (rule_packs/domestic.py), so tax is never converted;
  * a provider answer in another currency goes to review
    (determination_service._check_provider_line).

These tests keep it that way until a real statutory FX policy exists:
  1. no module under app/modules/tax imports or names the commercial service;
  2. a governed quote never calls it, even for a line priced in a foreign
     currency, and a document outside the pack's currency stays undetermined.
"""
import ast
import pathlib
from decimal import Decimal

import pytest

from app.modules.billing.services.exchange_rate_service import ExchangeRateService
from app.modules.tax.enums import TaxQuoteStatus
from app.modules.tax.rule_packs import UkVatDomesticServices
from tests.test_tax_phase3b_packs import build_world, draft, govern, publish_pack, quote

TAX_PACKAGE = pathlib.Path(__file__).resolve().parents[1] / "app" / "modules" / "tax"

FORBIDDEN_MODULES = ("exchange_rate_service",)
FORBIDDEN_NAMES = ("ExchangeRateService",)
FORBIDDEN_STRINGS = ("open.er-api", "exchangerate-api", "er-api.com")


def _violations(path: pathlib.Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if any(m in alias.name for m in FORBIDDEN_MODULES):
                    found.append(f"line {node.lineno}: import {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if any(m in module for m in FORBIDDEN_MODULES):
                found.append(f"line {node.lineno}: from {module} import ...")
            for alias in node.names:
                if alias.name in FORBIDDEN_NAMES:
                    found.append(f"line {node.lineno}: imports {alias.name}")
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if name in FORBIDDEN_NAMES:
                found.append(f"line {node.lineno}: uses {name}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            lowered = node.value.lower()
            if any(s in lowered for s in FORBIDDEN_STRINGS):
                found.append(f"line {node.lineno}: names a commercial FX source")
    return found


def test_tax_package_never_reaches_the_commercial_fx_service():
    files = sorted(TAX_PACKAGE.rglob("*.py"))
    assert files, f"no tax modules found under {TAX_PACKAGE}"
    problems = {str(p.relative_to(TAX_PACKAGE)): v for p in files if (v := _violations(p))}
    assert not problems, (
        "Tax code must not use the commercial FX service (Doc 02 §13). "
        "Add a statutory FX policy instead. Offending code: " + repr(problems)
    )


def test_fence_detects_a_violation(tmp_path):
    """The scanner itself works: each forbidden form is reported."""
    bad = tmp_path / "bad.py"
    bad.write_text(
        "from app.modules.billing.services.exchange_rate_service import ExchangeRateService\n"
        "import app.modules.billing.services.exchange_rate_service as fx\n"
        "URL = 'https://open.er-api.com/v6/latest'\n",
        encoding="utf-8",
    )
    found = _violations(bad)
    assert any("from app.modules.billing.services.exchange_rate_service" in f for f in found)
    assert any(f.startswith("line 2: import") for f in found)
    assert any("commercial FX source" in f for f in found)


@pytest.fixture()
def fx_forbidden(monkeypatch):
    """Every public method of the commercial FX service fails the test if called."""
    calls = []

    def _forbid(name):
        def _raise(*args, **kwargs):
            calls.append(name)
            raise AssertionError(f"ExchangeRateService.{name} called during tax determination")
        return _raise

    for name in dir(ExchangeRateService):
        if not name.startswith("_") and callable(getattr(ExchangeRateService, name)):
            monkeypatch.setattr(ExchangeRateService, name, _forbid(name))
    return calls


@pytest.fixture()
def uk(db_session):
    w = build_world(db_session, org_code="FXF")
    publish_pack(w, UkVatDomesticServices.code)
    govern(w, w["uk"])
    return w


def test_governed_quote_uses_the_stored_line_rate_and_never_the_fx_service(uk, fx_forbidden):
    """A GBP invoice line priced from USD 100 at a stored 0.80 is taxed on GBP 80.00.
    The rate is the one the line already carries; no FX lookup happens."""
    w = uk
    inv = draft(w, [(w["svc"], "80.00", 1)])
    line = inv.items[0]
    line.original_currency = "USD"
    line.original_amount = Decimal("100.00")
    line.exchange_rate = Decimal("0.80")
    w["db"].commit()

    q = quote(w, inv)

    assert q.status == TaxQuoteStatus.QUOTED, (q.refusal_code, q.refusal_reason)
    assert (q.subtotal, q.tax_amount) == (Decimal("80.00"), Decimal("16.00"))
    assert fx_forbidden == []


def test_foreign_document_currency_stays_undetermined_without_an_fx_lookup(uk, fx_forbidden):
    """A EUR invoice from a UK seller needs a statutory GBP conversion, which
    does not exist yet: the quote refuses rather than converting."""
    w = uk
    q = quote(w, draft(w, [(w["svc"], 100, 1)], currency="EUR"))

    assert q.status in (TaxQuoteStatus.NEEDS_EVIDENCE, TaxQuoteStatus.UNSUPPORTED)
    assert q.tax_amount is None and q.refusal_code == "OUTSIDE_PACK_COVERAGE"
    assert fx_forbidden == []
