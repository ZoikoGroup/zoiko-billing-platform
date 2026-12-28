"""
app/modules/tax/auto_quote.py
-----------------------------
UK Part D, D2: governed tax worked out automatically.

ensure_current_quote() is the one place that decides whether a draft invoice of a GOVERNED seller needs a new tax
quote. It is called after an invoice is saved, by the issuance gate before every issue, and after subscription,
contract and recurring drafts are created (only when they carry a tax date).

  not governed / not a draft  -> nothing happens (manual sellers are untouched)
  latest quote still fresh    -> returned, no second quote
  provider tax                -> never requested automatically (it can cost money): the Re-quote button stays
  no quote, stale or expired  -> TaxDeterminationService.create_quote, with an idempotency key built from the
                                 document hash and the context fingerprint, so two calls at once make ONE quote
  refused and nothing changed -> the refusal is returned again (no duplicate refusal per save)

Freshness is judged by TaxExceptionService.freshness, the same check the issuance gate uses. A refusal is kept with
its reasons; there is never a fallback to typed tax. When the new quote is valid its figures are copied onto the
draft (GovernedIssuanceGate.apply), so lists and the draft page show the governed result.
"""
import logging
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundException
from app.modules.billing.models import Invoice, InvoiceStatus
from app.modules.tax.enums import (
    COMMITTABLE_QUOTE_STATUSES, EntityTaxRegime, TaxOperatingMode, TenantApprovalStatus, TaxQuoteStatus,
)
from app.modules.tax.quote_models import TaxQuote

logger = logging.getLogger(__name__)

NOT_GOVERNED, NOT_DRAFT, FRESH, CREATED, REUSED, PROVIDER = (
    "not_governed", "not_draft", "fresh", "created", "reused", "provider")
_REFUSED_STATUSES = (TaxQuoteStatus.NEEDS_EVIDENCE, TaxQuoteStatus.UNSUPPORTED, TaxQuoteStatus.PROVIDER_UNAVAILABLE,
                     TaxQuoteStatus.REVIEW_REQUIRED)


def _invoice(db: Session, organization_id: int, invoice_id: int) -> Invoice:
    inv = db.query(Invoice).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id).first()
    if inv is None:
        raise NotFoundException("Invoice", invoice_id)
    return inv


def uses_provider(db: Session, organization_id: int, seller_entity_id: Optional[int]) -> bool:
    """True when any approved activation of this seller works through an outside tax provider. Conservative on
    purpose: a provider call can cost money, so it is never made without a person asking."""
    from app.modules.tax.models import EntityTaxActivation

    return db.query(EntityTaxActivation.id).filter(
        EntityTaxActivation.organization_id == organization_id,
        EntityTaxActivation.seller_entity_id == seller_entity_id,
        EntityTaxActivation.status == TenantApprovalStatus.APPROVED,
        EntityTaxActivation.mode == TaxOperatingMode.PROVIDER_APPROVED,
    ).first() is not None


def _latest(db: Session, organization_id: int, invoice_id: int) -> Optional[TaxQuote]:
    return (db.query(TaxQuote)
            .filter(TaxQuote.organization_id == organization_id, TaxQuote.document_type == "invoice",
                    TaxQuote.document_id == invoice_id)
            .order_by(TaxQuote.created_at.desc(), TaxQuote.id.desc()).first())


def _apply_to_draft(db: Session, organization_id: int, invoice_id: int, quote: TaxQuote, determination) -> bool:
    """Copy a valid quote's figures onto the draft, under the invoice lock, only while the draft still matches it."""
    from app.modules.tax.issuance_gate import GovernedIssuanceGate

    row = (db.query(Invoice.status).filter(Invoice.id == invoice_id, Invoice.organization_id == organization_id)
           .with_for_update().first())
    if row is None or row[0] != InvoiceStatus.DRAFT:
        db.rollback()
        return False
    fingerprint, doc_hash = determination.current_fingerprints(organization_id, "invoice", invoice_id)
    if fingerprint != quote.context_fingerprint or doc_hash != quote.document_hash:
        db.rollback()                                       # edited meanwhile: the next save quotes again
        return False
    inv = _invoice(db, organization_id, invoice_id)
    GovernedIssuanceGate(db, determination=determination).apply(inv, quote)
    db.commit()
    return True


def ensure_current_quote(db: Session, organization_id: int, actor_id: Optional[int], invoice_id: int,
                         *, now=None) -> dict:
    """{"action", "quote", "freshness"}. See the module docstring for the table of outcomes."""
    from app.modules.tax.determination_service import TaxDeterminationService, _sha, entity_regime
    from app.modules.tax.exception_service import FRESH as FRESH_STATUS, TaxExceptionService

    inv = _invoice(db, organization_id, invoice_id)
    if entity_regime(db, organization_id, inv.seller_entity_id) != EntityTaxRegime.GOVERNED:
        return {"action": NOT_GOVERNED, "quote": None, "freshness": None}
    if inv.status != InvoiceStatus.DRAFT:
        return {"action": NOT_DRAFT, "quote": None, "freshness": None}

    exceptions = TaxExceptionService(db, now=now)
    latest = _latest(db, organization_id, invoice_id)
    freshness = exceptions.freshness(inv, latest)
    if freshness["status"] == FRESH_STATUS:
        return {"action": FRESH, "quote": latest, "freshness": freshness}
    if uses_provider(db, organization_id, inv.seller_entity_id):
        return {"action": PROVIDER, "quote": latest, "freshness": freshness}

    determination = exceptions.determination
    fingerprint, doc_hash = determination.current_fingerprints(organization_id, "invoice", invoice_id)
    request_hash = _sha({"fingerprint": fingerprint, "document_hash": doc_hash})
    if latest is not None and latest.status in _REFUSED_STATUSES and latest.request_hash == request_hash:
        # Refused, and nothing it depends on has changed since: the same answer, no duplicate refusal.
        return {"action": REUSED, "quote": latest, "freshness": freshness}

    # One key per (invoice, latest quote seen, request): two calls at the same moment share it, so the unique index
    # lets only one quote through; after an expiry the latest quote differs and a new key is used.
    key = f"auto:{invoice_id}:{latest.id if latest is not None else 0}:{request_hash[:40]}"
    try:
        quote = determination.create_quote(organization_id, actor_id, "invoice", invoice_id, idempotency_key=key)
    except IntegrityError:
        db.rollback()
        quote = db.query(TaxQuote).filter(TaxQuote.organization_id == organization_id,
                                          TaxQuote.idempotency_key == key).first()
        if quote is None:
            raise
    if quote.status in COMMITTABLE_QUOTE_STATUSES:
        _apply_to_draft(db, organization_id, invoice_id, quote, determination)
    db.refresh(quote)
    return {"action": CREATED, "quote": quote, "freshness": exceptions.freshness(_invoice(db, organization_id, invoice_id), quote)}


def auto_quote_new_draft(db: Session, organization_id: int, invoice_id: Optional[int],
                         actor_id: Optional[int] = None) -> None:
    """After a subscription, contract or recurring draft is created: quote it only when it has a tax date (the
    subscription tax point is not chosen automatically). Best effort: a failure never undoes the draft."""
    if not invoice_id:
        return
    try:
        inv = db.query(Invoice.tax_date).filter(Invoice.id == invoice_id,
                                                Invoice.organization_id == organization_id).first()
        if inv is None or inv[0] is None:
            return
        ensure_current_quote(db, organization_id, actor_id, invoice_id)
    except Exception:                                       # noqa: BLE001 - never block billing
        db.rollback()
        logger.warning("D2: automatic tax quote failed for invoice %s", invoice_id, exc_info=True)


# ── Quotations (D-UKD-15) ───────────────────────────────────────────────────
# A quotation of a GOVERNED seller gets its VAT the same way a draft invoice does: worked out after each save, from
# each product's approved tax code and the customer's confirmed tax address, never from a typed rate. Unknown tax
# stays NOT_DETERMINED (the quotation shows "Not worked out yet", never 0%). A quotation's tax quote is never
# committed: the invoice made from it is worked out again and commits its own.

def _quotation(db: Session, organization_id: int, quotation_id: int):
    from app.modules.billing.models import Quotation

    q = db.query(Quotation).filter(Quotation.id == quotation_id, Quotation.organization_id == organization_id).first()
    if q is None:
        raise NotFoundException("Quotation", quotation_id)
    return q


def latest_quotation_quote(db: Session, organization_id: int, quotation_id: int) -> Optional[TaxQuote]:
    return (db.query(TaxQuote)
            .filter(TaxQuote.organization_id == organization_id, TaxQuote.document_type == "quote",
                    TaxQuote.document_id == quotation_id)
            .order_by(TaxQuote.created_at.desc(), TaxQuote.id.desc()).first())


def apply_to_quotation(db: Session, quotation, quote: TaxQuote) -> None:
    """Set the quotation's tax figures from a valid quote (typed rates ignored)."""
    from app.modules.billing.models import QuotationItem

    items = {i.id: i for i in db.query(QuotationItem).filter(QuotationItem.quotation_id == quotation.id,
                                                              QuotationItem.organization_id == quotation.organization_id)}
    for line in quote.lines:
        item = items.get(line.document_line_id)
        if item is None:
            continue
        item.tax_percentage = line.effective_rate
        item.tax_amount = line.tax_amount
        item.total_amount = line.line_total
    quotation.subtotal = quote.subtotal
    quotation.discount_amount = quote.discount_amount
    quotation.tax_amount = quote.tax_amount
    quotation.total_amount = quote.total_amount


def _apply_to_draft_quotation(db: Session, organization_id: int, quotation_id: int, quote: TaxQuote,
                              determination) -> bool:
    from app.modules.billing.models import Quotation, QuoteStatus

    row = (db.query(Quotation.status).filter(Quotation.id == quotation_id, Quotation.organization_id == organization_id)
           .with_for_update().first())
    if row is None or row[0] != QuoteStatus.DRAFT:
        db.rollback()
        return False
    fingerprint, doc_hash = determination.current_fingerprints(organization_id, "quote", quotation_id)
    if fingerprint != quote.context_fingerprint or doc_hash != quote.document_hash:
        db.rollback()
        return False
    apply_to_quotation(db, _quotation(db, organization_id, quotation_id), quote)
    db.commit()
    return True


def ensure_quotation_quote(db: Session, organization_id: int, actor_id: Optional[int], quotation_id: int,
                           *, now=None) -> dict:
    """{"action", "quote", "freshness"}, as ensure_current_quote, for a quotation. A sent or later quotation is never
    worked out again (its figures were fixed when it was sent); its latest result is returned for display."""
    from app.modules.billing.models import QuoteStatus
    from app.modules.tax.determination_service import _sha, entity_regime
    from app.modules.tax.exception_service import FRESH as FRESH_STATUS, TaxExceptionService

    q = _quotation(db, organization_id, quotation_id)
    if entity_regime(db, organization_id, q.seller_entity_id) != EntityTaxRegime.GOVERNED:
        return {"action": NOT_GOVERNED, "quote": None, "freshness": None}
    latest = latest_quotation_quote(db, organization_id, quotation_id)
    if q.status != QuoteStatus.DRAFT:
        return {"action": NOT_DRAFT, "quote": latest, "freshness": None}

    exceptions = TaxExceptionService(db, now=now)
    freshness = exceptions.freshness(q, latest, document_type="quote")
    if freshness["status"] == FRESH_STATUS:
        return {"action": FRESH, "quote": latest, "freshness": freshness}
    if uses_provider(db, organization_id, q.seller_entity_id):
        return {"action": PROVIDER, "quote": latest, "freshness": freshness}

    determination = exceptions.determination
    fingerprint, doc_hash = determination.current_fingerprints(organization_id, "quote", quotation_id)
    request_hash = _sha({"fingerprint": fingerprint, "document_hash": doc_hash})
    if latest is not None and latest.status in _REFUSED_STATUSES and latest.request_hash == request_hash:
        return {"action": REUSED, "quote": latest, "freshness": freshness}

    key = f"autoq:{quotation_id}:{latest.id if latest is not None else 0}:{request_hash[:40]}"
    try:
        quote = determination.create_quote(organization_id, actor_id, "quote", quotation_id, idempotency_key=key)
    except IntegrityError:
        db.rollback()
        quote = db.query(TaxQuote).filter(TaxQuote.organization_id == organization_id,
                                          TaxQuote.idempotency_key == key).first()
        if quote is None:
            raise
    if quote.status in COMMITTABLE_QUOTE_STATUSES:
        _apply_to_draft_quotation(db, organization_id, quotation_id, quote, determination)
    db.refresh(quote)
    return {"action": CREATED, "quote": quote,
            "freshness": exceptions.freshness(_quotation(db, organization_id, quotation_id), quote,
                                              document_type="quote")}


def tax_word(db: Session, entity_id: Optional[int]) -> str:
    """The tax's name in messages and on screens: GST for an Australian seller, else VAT."""
    from app.modules.tax.models import SellerLegalEntity

    entity = db.get(SellerLegalEntity, entity_id) if entity_id else None
    return "GST" if entity is not None and (entity.country_code or "").upper() == "AU" else "VAT"


def quotation_vat_held(db: Session, organization_id: int, actor_id: Optional[int], quotation_id: int) -> Optional[str]:
    """Before a governed quotation is sent: None when its VAT is worked out, else a plain reason with the next steps.
    A manual-tax seller always gets None (unchanged)."""
    from app.modules.tax.issuance_gate import plain_next_steps

    result = ensure_quotation_quote(db, organization_id, actor_id, quotation_id)
    action, quote = result["action"], result["quote"]
    if action == NOT_GOVERNED:
        return None
    if action in (FRESH, CREATED) and quote is not None and quote.status in COMMITTABLE_QUOTE_STATUSES:
        return None
    word = tax_word(db, _quotation(db, organization_id, quotation_id).seller_entity_id)
    if action == PROVIDER:
        return f"This quotation's {word} comes from a tax provider: work it out with Re-quote before sending."
    reason = (quote.refusal_reason if quote is not None else None) or f"{word} has not been worked out yet."
    steps = plain_next_steps(quote).replace("this invoice", "this quotation") if quote is not None else ""
    return f"This quotation can't be sent until its {word} is worked out. " + reason + ((" Next: " + steps) if steps else "")
