"""
app/modules/tax/issuance_gate.py
--------------------------------
Governed issuance gate (ZB-TAX-ARCH-001 Phase 3a, §08.1 step 8, §09.2-9.3).

For a GOVERNED seller entity, every DRAFT -> SENT path (finalize, mark-sent,
email, super-admin resend) calls this gate instead of the legacy recalculation:

  prepare()  the latest committable quote for the invoice must exist, be
             unexpired, and still match the current context fingerprint AND
             document hash — otherwise it is marked EXPIRED / STALE (persisted)
             and issuance is refused. NOT_DETERMINED never issues (T01, T19).
             Provider quotes (is_remote) are then issued through the Phase 4
             outbox (provider_issuance.ProviderIssuanceService), never here.
  apply()    the invoice's tax amounts and totals are set from the quote; any
             client-sent tax percentage is overwritten.
  commit()   the quote becomes COMMITTED and is linked as
             invoices.tax_quote_id, in the caller's transaction together with
             the status change. A provider quote without a confirmed remote
             commit is refused here too: no invoice reaches SENT from a
             provider quote (estimate-only included) without one.
"""
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.billing.models import Invoice, InvoiceItem
from app.modules.tax.determination_service import TaxDeterminationService, _round, entity_regime
from app.modules.tax.enums import COMMITTABLE_QUOTE_STATUSES, EntityTaxRegime, RemoteCommitState, TaxQuoteStatus
from app.modules.tax.quote_models import TaxQuote

# D-UKD-10: what a person sees when an invoice is held, and what to do next. Keyed by the quote's issue codes.
NEXT_STEP = {
    "TAX_DATE_MISSING": "This invoice needs a tax date. Open the invoice, set the tax date (or click "
                        "\"Use the invoice date\"), save it and issue it again.",
    "PRODUCT_CLASSIFICATION_MISSING": "A product on this invoice has no approved tax code. Give it one in Tax governance > "
                                      "Set up a country > Products, and ask your Finance Approver to approve it.",
    "LINE_PRODUCT_MISSING": "Every line needs a product from your catalogue, so its tax code is known. Choose a product "
                            "for each line.",
    "BUYER_COUNTRY_MISSING": "The customer's tax address is not confirmed. Confirm it in Tax governance > Set up a "
                             "country > Customers.",
    "BUYER_STREET_ADDRESS_MISSING": "The customer's tax address is incomplete. Complete it in Tax governance > Set up a "
                                    "country > Customers.",
    "BUYER_SUBDIVISION_MISSING": "The customer's tax address needs its region or state. Complete it in Tax governance > "
                                 "Set up a country > Customers.",
    "PRICING_MODE_MIXED": "Some prices on this invoice include tax and others don't. Put them on separate invoices, or change "
                          "\"Price includes tax\" on the products so that all of them match.",
    "CUSTOMER_MISSING": "Choose a customer for this invoice.",
    "CURRENCY_MISSING": "Choose the invoice currency.",
    "SELLER_ENTITY_MISSING": "Choose the company that is selling.",
    "SELLER_COUNTRY_MISSING": "The selling company has no country. Set it in Tax governance > Legal entities.",
    "NO_ACTIVATION": "This company is not approved to charge tax on this kind of sale to this customer's country. "
                     "Check the customer's tax address, or ask for the sale type in Tax governance > Set up a country.",
}


def plain_next_steps(quote) -> str:
    """The quote's blocking issues in plain English, each with its next step (unknown codes keep their own text)."""
    out = []
    for issue in (getattr(quote, "issues", None) or []):
        if not isinstance(issue, dict):
            continue
        text = NEXT_STEP.get(issue.get("code")) or issue.get("message")
        if text and text not in out:
            out.append(text)
    return " ".join(out)


class TaxIssuanceBlocked(BadRequestException):
    """Issuance refused by the governed tax gate (400, with the reason)."""


class TaxChangedReview(TaxIssuanceBlocked):
    """UK Part D, D2: the tax was worked out again at issue and the total is not the one the user last saw. The new
    result is saved; nothing is issued. Issuing again (now with the fresh result) confirms it."""

    def __init__(self, old_total, new_total, currency: str):
        from app.core.exceptions import ZoikoException

        message = (f"The tax was worked out again and the total changed from {currency} {old_total} to "
                   f"{currency} {new_total}. Check the new figures and issue again to confirm.")
        super().__init__(message)
        try:
            ZoikoException.__init__(self, status_code=400, error_code="TAX_CHANGED_REVIEW", message=message,
                                    extra={"old_total": str(old_total), "new_total": str(new_total),
                                           "currency": currency})
        except TypeError:                                  # older ZoikoException without `extra`
            ZoikoException.__init__(self, status_code=400, error_code="TAX_CHANGED_REVIEW", message=message)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: Optional[datetime]) -> Optional[datetime]:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def is_governed(db: Session, invoice: Invoice) -> bool:
    return entity_regime(db, invoice.organization_id, invoice.seller_entity_id) == EntityTaxRegime.GOVERNED


def org_has_governed_seller(db: Session, organization_id: int) -> bool:
    """True when any seller entity of the organization is GOVERNED (E02 / decision 6, 9 Dec)."""
    from app.modules.tax.models import SellerLegalEntity

    return db.query(SellerLegalEntity.id).filter(
        SellerLegalEntity.organization_id == organization_id,
        SellerLegalEntity.tax_regime == EntityTaxRegime.GOVERNED).first() is not None


def requires_seller_entity(db: Session, invoice: Invoice) -> bool:
    """A DRAFT with no seller entity must not issue through the legacy path once the organization is GOVERNED:
    the governed gate cannot run without a seller. Legacy-regime organizations are unchanged."""
    return invoice.seller_entity_id is None and org_has_governed_seller(db, invoice.organization_id)


class GovernedIssuanceGate:
    def __init__(self, db: Session, provider_issuance=None,
                 determination: Optional[TaxDeterminationService] = None, now=None):
        self.db = db
        self.now = now or _now
        self.determination = determination or TaxDeterminationService(db, now=self.now)
        self._provider_issuance = provider_issuance

    @staticmethod
    def is_remote(quote: TaxQuote) -> bool:
        return quote.remote_commit_state != RemoteCommitState.NOT_APPLICABLE

    def provider_issuance(self):
        if self._provider_issuance is None:
            from app.modules.tax.provider_issuance import ProviderIssuanceService

            self._provider_issuance = ProviderIssuanceService(self.db, now=self.now)
        return self._provider_issuance

    def _latest_quote(self, invoice: Invoice) -> Optional[TaxQuote]:
        return self.db.query(TaxQuote).filter(
            TaxQuote.organization_id == invoice.organization_id, TaxQuote.document_type == "invoice",
            TaxQuote.document_id == invoice.id,
        ).order_by(TaxQuote.created_at.desc(), TaxQuote.id.desc()).first()

    def _held(self, invoice: Invoice, quote: Optional[TaxQuote], code: str) -> str:
        """Item 270: "Held: GST can't be worked out yet because ... Nothing was sent to the customer." """
        from app.modules.tax.held_invoice import explain

        return explain(self.db, invoice.organization_id, invoice, quote, code)["message"]

    def _refuse(self, quote: Optional[TaxQuote], status: Optional[TaxQuoteStatus], reason: str):
        if quote is not None and status is not None:
            quote.status = status
            quote.stale_reason = reason
            self.db.commit()                      # the quote's new state survives the refused issuance
        raise TaxIssuanceBlocked(reason)

    def _rule_pack_current(self, quote: TaxQuote) -> bool:
        """Phase 8 PR 1: checked alongside the context fingerprint. The
        quote's pack version must still be the ACTIVE one, with the same
        approved hash, and that hash must be the code running now."""
        from app.modules.tax.engines import pack_in_range
        from app.modules.tax.enums import PlatformVersionStatus
        from app.modules.tax.policy_models import TaxRulePackVersion, code_version_of
        from app.modules.tax.rule_pack_integrity import running_hash

        row = self.db.get(TaxRulePackVersion, quote.rule_pack_version_id)
        if row is None or row.status != PlatformVersionStatus.ACTIVE or not pack_in_range(row, quote.tax_date):
            return False
        running = running_hash(row.code, code_version_of(row))
        return bool(quote.rule_pack_code_hash) and quote.rule_pack_code_hash == row.code_hash == running

    def _auto_quote(self, invoice: Invoice, actor_id: Optional[int]) -> None:
        """D2: before every issue, work the tax out again when the latest result is missing, stale or expired (never
        for provider tax). A new total that differs from the one on the draft stops the issue for review."""
        from app.modules.tax.auto_quote import CREATED, ensure_current_quote

        seen_total = invoice.total_amount
        result = ensure_current_quote(self.db, invoice.organization_id, actor_id, invoice.id, now=self.now)
        quote = result["quote"]
        if result["action"] != CREATED:
            return                       # nothing was changed: leave the caller's invoice object exactly as it is
        self.db.refresh(invoice)         # the new result was applied to the draft and committed
        if (result["action"] == CREATED and quote is not None and quote.status in COMMITTABLE_QUOTE_STATUSES
                and seen_total is not None and quote.total_amount != seen_total):
            raise TaxChangedReview(seen_total, quote.total_amount, quote.currency or invoice.currency or "")

    def prepare(self, invoice: Invoice, actor_id: Optional[int] = None, auto_quote: bool = True) -> TaxQuote:
        if auto_quote:
            self._auto_quote(invoice, actor_id)
        quote = self._latest_quote(invoice)
        if quote is None:
            self._refuse(None, None, self._held(invoice, None, "NO_TAX_QUOTE") + " Work it out on the invoice page first.")
        if quote.status not in COMMITTABLE_QUOTE_STATUSES:
            steps = plain_next_steps(quote)
            code = quote.refusal_code or ("QUOTE_EXPIRED" if quote.status == TaxQuoteStatus.EXPIRED else "QUOTE_STALE")
            self._refuse(None, None, self._held(invoice, quote, code) + (f" {steps}" if steps else ""))
        if quote.expires_at is not None and _aware(quote.expires_at) <= self.now():
            self._refuse(quote, TaxQuoteStatus.EXPIRED, "The tax quote has expired; request a new quote.")
        fingerprint, doc_hash = self.determination.current_fingerprints(invoice.organization_id, "invoice", invoice.id)
        if fingerprint != quote.context_fingerprint:
            self._refuse(quote, TaxQuoteStatus.STALE, "Tax facts changed since the quote (registrations, activations, "
                                                      "buyer evidence, classification or availability); re-quote.")
        if doc_hash != quote.document_hash:
            self._refuse(quote, TaxQuoteStatus.STALE, "The invoice lines, prices, discounts, currency or tax date "
                                                      "changed since the quote; re-quote.")
        if quote.rule_pack_version_id is not None and not self._rule_pack_current(quote):
            self._refuse(quote, TaxQuoteStatus.STALE, "The tax rule pack changed since the quote; re-quote.")
        from app.modules.tax import uk_tax_point_confirm

        changed = uk_tax_point_confirm.before_issue(self.db, invoice, quote)
        if changed:
            self._refuse(None, None, changed)
        from app.modules.tax import certification_enforcement as cert

        outcome = cert.check_quote(self.db, quote, "tax.issuance.prepare", commit_on_block=True)
        if outcome is not None and outcome.blocked:
            self._refuse(None, None, outcome.message)           # the quote is untouched: it resumes when the flag is restored
        if not self.is_remote(quote):
            quote.status = TaxQuoteStatus.VALIDATED
            quote.validated_at = self.now()
        return quote

    def apply(self, invoice: Invoice, quote: TaxQuote) -> None:
        """Set the invoice's tax figures from the quote (client tax ignored)."""
        items = {i.id: i for i in self.db.query(InvoiceItem).filter(InvoiceItem.invoice_id == invoice.id)}
        for line in quote.lines:
            item = items[line.document_line_id]
            item.tax_percentage = line.effective_rate
            item.tax_amount = line.tax_amount
            item.discount_amount = _round(line.line_discount_unrounded, quote.currency_decimals, quote.rounding_mode)
            item.total = line.line_total
        # The committed tax point and currency, never the moment of issue.
        invoice.tax_date = quote.tax_date
        invoice.currency = quote.currency
        invoice.subtotal = quote.subtotal
        invoice.discount_amount = quote.discount_amount
        invoice.tax_amount = quote.tax_amount
        invoice.total_amount = quote.total_amount
        invoice.balance_due = quote.total_amount - (invoice.paid_amount or 0)

    def commit(self, invoice: Invoice, quote: TaxQuote, actor_id: Optional[int]) -> None:
        if self.is_remote(quote) and quote.remote_commit_state != RemoteCommitState.COMMITTED:
            raise TaxIssuanceBlocked("This invoice's tax comes from a provider and the provider has not committed "
                                     "it; it cannot be issued.")
        quote.status = TaxQuoteStatus.COMMITTED
        quote.committed_at = self.now()
        quote.committed_by = actor_id
        invoice.tax_quote_id = quote.id
