"""
app/modules/billing/services/stripe_account_link_service.py
----------------------------------------------------------
P1-8. (1) Connect onboarding through Stripe Account Links (specs/05: server-created account, short-lived
hosted link, return URL is never proof) and (2) payout and fee reconciliation against Billing payments.

Account Links
  * the link attempt is one-time: only an HMAC of the return nonce is stored; it is bound to the
    organization, the user, the seller legal entity (must belong to the organization), the environment and
    the Stripe account, and is consumed with an atomic UPDATE. A mismatch does not burn it.
  * on return the CURRENT account is fetched from Stripe and the connection status derived from its real
    requirements and capabilities; the return itself verifies nothing.
  * an expired/used link is simply replaced by starting again.

Reconciliation
  * per Stripe payout of the tenant's own connected account: balance transactions against Billing payments
    (gross, fee, currency) and payout total against the sum of its transactions. Counts and amounts only;
    every difference is flagged, nothing is adjusted, nothing moves money.
"""
from app.core.time_utils import utc_now_naive
import hashlib
import hmac
import secrets
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy.orm import Session

from app.config import settings

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.security import signing_secret
from app.modules.billing.models import (
    Dispute, IntegrationConnectionStatus, IntegrationEnvironment, Payment, PaymentStatus, Refund,
    StripeConnectedAccount,
)
from app.modules.billing.services.stripe_account_client import StripeAccountClient
from app.modules.billing.services.stripe_connect_service import (
    StripeConnectService, _derive_status, _resolve_environment,
)
from app.modules.billing.stripe_reconciliation_models import StripeAccountLink, StripePayoutRecon

LINK_TTL_SECONDS = 600
# Stripe's own zero-decimal list (PSP rules may differ from ISO, e.g. MGA); other currencies follow ISO 4217.
_ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(nonce: str) -> str:
    return hmac.new(signing_secret().encode(), b"acctlink|" + nonce.encode(), hashlib.sha256).hexdigest()


def _major(minor, currency: str) -> Decimal:
    from app.modules.billing.utils.currency_utils import get_currency_decimal_digits

    d = Decimal(int(minor or 0))
    if currency.upper() in _ZERO_DECIMAL:
        return d
    return d.scaleb(-get_currency_decimal_digits(currency))


def _valid_url(url: str) -> bool:
    u = urlparse(url or "")
    return bool(u.netloc) and (u.scheme == "https" or (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1")))


class StripeAccountLinkService:
    def __init__(self, db: Session, client: Optional[StripeAccountClient] = None):
        self.db = db
        self._client = client

    @property
    def client(self) -> StripeAccountClient:
        if self._client is None:
            from app.modules.billing.services.stripe_account_client import StripeLibAccountClient
            self._client = StripeLibAccountClient()
        return self._client

    # ── onboarding ─────────────────────────────────────────────────────────

    def start(self, organization_id: int, user_id: int, seller_entity_id: int, return_url: str, refresh_url: str,
              env: Optional[IntegrationEnvironment] = None) -> Dict:
        from app.modules.tax.models import SellerLegalEntity

        if not _valid_url(return_url) or not _valid_url(refresh_url):
            raise BadRequestException("Return and refresh URLs must be https (or localhost).")
        seller = (self.db.query(SellerLegalEntity).filter(SellerLegalEntity.id == seller_entity_id,
                                                          SellerLegalEntity.organization_id == organization_id).first())
        if seller is None:
            raise NotFoundException("SellerLegalEntity", seller_entity_id)
        env = env or _resolve_environment()
        row = (self.db.query(StripeConnectedAccount).filter(StripeConnectedAccount.organization_id == organization_id,
                                                            StripeConnectedAccount.environment == env).first())
        if row is not None and row.status == IntegrationConnectionStatus.ACTIVE:
            raise BadRequestException("This organization already has an active Stripe connection.")
        if row is None:
            acct = self.client.create_account(getattr(seller, "country_code", None), {"zoiko_org": str(organization_id)})
            row = StripeConnectedAccount(
                organization_id=organization_id, environment=env, connected_account_id=acct["id"],
                country=acct.get("country") or getattr(seller, "country_code", None),
                status=IntegrationConnectionStatus.PENDING_ONBOARDING, created_by=user_id)
            self.db.add(row)
            self.db.flush()
        nonce = secrets.token_urlsafe(32)
        parts = urlparse(return_url)
        ret = urlunparse(parts._replace(query=urlencode(parse_qsl(parts.query) + [("link_state", nonce)])))
        link = self.client.create_account_link(row.connected_account_id, ret, refresh_url)
        self.db.add(StripeAccountLink(
            organization_id=organization_id, user_id=user_id, seller_entity_id=seller_entity_id, environment=env.value,
            connected_account_id=row.connected_account_id, state_hash=_hash(nonce), created_at=_now(),
            expires_at=_now() + timedelta(seconds=LINK_TTL_SECONDS)))
        self.db.commit()
        return {"url": link["url"], "expires_in": LINK_TTL_SECONDS, "connected_account_id": row.connected_account_id}

    def complete_return(self, organization_id: int, user_id: int, link_state: str,
                        env: Optional[IntegrationEnvironment] = None) -> Dict:
        fail = BadRequestException("Invalid, expired, or already-used onboarding link. Start onboarding again.")
        env = env or _resolve_environment()
        if not link_state:
            raise fail
        att = self.db.query(StripeAccountLink).filter(StripeAccountLink.state_hash == _hash(link_state)).first()
        if att is None:
            raise fail
        exp = att.expires_at if att.expires_at.tzinfo else att.expires_at.replace(tzinfo=timezone.utc)
        if (att.organization_id != int(organization_id) or att.user_id != int(user_id) or att.environment != env.value
                or exp < _now() or att.consumed_at is not None):
            raise fail
        claimed = (self.db.query(StripeAccountLink)
                   .filter(StripeAccountLink.id == att.id, StripeAccountLink.consumed_at.is_(None))
                   .update({"consumed_at": _now()}, synchronize_session=False))
        self.db.commit()
        if claimed != 1:
            raise fail
        row = (self.db.query(StripeConnectedAccount).filter(
            StripeConnectedAccount.organization_id == organization_id,
            StripeConnectedAccount.connected_account_id == att.connected_account_id).first())
        if row is None:
            raise fail
        acct = self.client.retrieve_account(att.connected_account_id)
        if acct.get("id") != att.connected_account_id:
            raise fail
        StripeConnectService(self.db)._sync_account_fields(row, acct, _derive_status(acct), utc_now_naive())
        self.db.commit()
        return {"status": row.status.value if hasattr(row.status, "value") else str(row.status),
                "charges_enabled": row.charges_enabled, "payouts_enabled": row.payouts_enabled,
                "details_submitted": row.details_submitted, "requirements_currently_due": row.requirements_currently_due or [],
                "seller_entity_id": att.seller_entity_id}

    # ── payout and fee reconciliation ──────────────────────────────────

    def reconcile_payouts(self, organization_id: int, created_gte: Optional[int] = None,
                          created_lte: Optional[int] = None, env: Optional[IntegrationEnvironment] = None) -> Dict:
        env = env or _resolve_environment()
        acct = (self.db.query(StripeConnectedAccount).filter(StripeConnectedAccount.organization_id == organization_id,
                                                             StripeConnectedAccount.environment == env).first())
        if acct is None:
            raise NotFoundException("StripeConnectedAccount", organization_id)
        account_id = acct.connected_account_id
        out = []
        for po in self.client.list_payouts(account_id, created_gte, created_lte):
            out.append(self._reconcile_one(organization_id, account_id, po))
        sources = set().union(*[getattr(r, "_sources", set()) for r in out]) if out else set()
        unsettled = self.unsettled_payments(organization_id, sources, created_gte, created_lte)
        self.db.commit()
        result = self.summary(organization_id, rows=out)
        result["unsettled_payments"] = unsettled        # None when not assessed (no start of range given)
        return result

    def _match_refund(self, org: int, t: Dict, amt: Decimal, tcur: str, seen: set, mism: List[dict]) -> None:
        """A refund balance transaction must be a Billing refund of THIS organization, for the same amount and currency."""
        src = f"refund:{t.get('source')}"
        if src in seen:
            mism.append({"code": "DUPLICATE_SOURCE", "balance_transaction_id": t.get("id")})
            return
        seen.add(src)
        ref = self.db.query(Refund).filter(Refund.organization_id == org,
                                           Refund.gateway_refund_id == t.get("source")).first()
        if ref is None:
            mism.append({"code": "REFUND_NOT_FOUND", "balance_transaction_id": t.get("id")})
        elif (ref.currency or "").upper() != tcur or Decimal(str(ref.amount)) != abs(amt):
            mism.append({"code": "REFUND_AMOUNT_MISMATCH", "balance_transaction_id": t.get("id"), "refund_id": ref.id,
                         "billing_amount": str(ref.amount), "stripe_amount": str(abs(amt))})

    def _match_dispute(self, org: int, t: Dict, mism: List[dict]) -> None:
        """A dispute adjustment must be a dispute already recorded for THIS organization (from the webhook)."""
        found = self.db.query(Dispute.id).filter(Dispute.organization_id == org,
                                                 Dispute.gateway_dispute_id == t.get("source")).first()
        if found is None:
            mism.append({"code": "DISPUTE_NOT_FOUND", "balance_transaction_id": t.get("id")})

    def unsettled_payments(self, organization_id: int, settled_sources: set, created_gte: Optional[int],
                           created_lte: Optional[int]) -> Optional[List[dict]]:
        """Settlement timing: cleared card payments, inside the checked range and older than the grace period, that
        appear in none of the listed payouts. Flag only; nothing is changed. Not assessed without a range start,
        because without it there is no complete list of payouts to compare against."""
        if created_gte is None:
            return None
        cutoff = _now() - timedelta(days=int(settings.STRIPE_SETTLEMENT_GRACE_DAYS))
        lo = datetime.fromtimestamp(created_gte, tz=timezone.utc)
        hi = datetime.fromtimestamp(created_lte, tz=timezone.utc) if created_lte else cutoff
        q = self.db.query(Payment).filter(
            Payment.organization_id == organization_id, Payment.status == PaymentStatus.CLEARED,
            (Payment.gateway_charge_id.isnot(None)) | (Payment.stripe_payment_intent_id.isnot(None)),
            Payment.created_at >= lo, Payment.created_at <= min(hi, cutoff))
        out = []
        for p in q.order_by(Payment.id):
            if p.gateway_charge_id in settled_sources or p.stripe_payment_intent_id in settled_sources:
                continue
            created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=timezone.utc)
            out.append({"code": "UNSETTLED_PAYMENT", "payment_id": p.id, "payment_number": p.payment_number,
                        "age_days": (_now() - created).days})
        return out

    def _reconcile_one(self, org: int, account_id: str, po: Dict) -> StripePayoutRecon:
        cur = (po.get("currency") or "").upper()
        txns = [t for t in self.client.list_balance_transactions(account_id, po["id"]) if t.get("type") != "payout"]
        mism: List[dict] = []
        gross = fee = net = Decimal("0")
        matched = 0
        seen = set()
        for t in txns:
            tcur = (t.get("currency") or "").upper()
            amt, f, n = _major(t.get("amount"), tcur), _major(t.get("fee"), tcur), _major(t.get("net"), tcur)
            if tcur != cur:
                mism.append({"code": "CURRENCY_MISMATCH", "balance_transaction_id": t.get("id")})
                continue
            gross += amt
            fee += f
            net += n
            ttype = t.get("type")
            if ttype in ("refund", "payment_refund"):
                self._match_refund(org, t, amt, tcur, seen, mism)
                continue
            if ttype == "dispute" or (ttype == "adjustment" and str(t.get("source") or "").startswith("dp_")):
                self._match_dispute(org, t, mism)
                continue
            if ttype not in ("charge", "payment"):
                continue                       # fees, application fees and other types count in the totals only
            src = t.get("source")
            if src in seen:
                mism.append({"code": "DUPLICATE_SOURCE", "balance_transaction_id": t.get("id")})
                continue
            seen.add(src)
            pay = (self.db.query(Payment).filter(Payment.organization_id == org,
                                                 (Payment.gateway_charge_id == src) | (Payment.stripe_payment_intent_id == src))
                   .first())
            if pay is None:
                mism.append({"code": "PAYMENT_NOT_FOUND", "balance_transaction_id": t.get("id")})
                continue
            matched += 1
            if (pay.currency or "").upper() != tcur or Decimal(str(pay.amount)) != amt:
                mism.append({"code": "AMOUNT_MISMATCH", "balance_transaction_id": t.get("id"), "payment_id": pay.id,
                             "billing_amount": str(pay.amount), "stripe_amount": str(amt)})
            if Decimal(str(pay.gateway_fee or 0)) > 0 and Decimal(str(pay.gateway_fee)) != f:
                mism.append({"code": "FEE_MISMATCH", "balance_transaction_id": t.get("id"), "payment_id": pay.id,
                             "billing_fee": str(pay.gateway_fee), "stripe_fee": str(f)})
        payout_amount = _major(po.get("amount"), cur)
        if payout_amount != net:
            mism.append({"code": "PAYOUT_TOTAL_MISMATCH"})
        if po.get("status") in ("failed", "canceled"):
            mism.append({"code": "PAYOUT_" + po["status"].upper()})
        row = (self.db.query(StripePayoutRecon).filter_by(organization_id=org, connected_account_id=account_id,
                                                          payout_id=po["id"]).first())
        if row is None:
            row = StripePayoutRecon(organization_id=org, connected_account_id=account_id, payout_id=po["id"])
            self.db.add(row)
        arrival = po.get("arrival_date")
        row.currency, row.payout_amount, row.payout_status = cur, payout_amount, po.get("status")
        row.arrival_date = datetime.fromtimestamp(arrival, tz=timezone.utc) if arrival else None
        row.txn_count, row.gross_amount, row.fee_amount, row.net_amount = len(txns), gross, fee, net
        row.matched_payments = matched
        row._sources = seen                          # not stored: lets reconcile_payouts check settlement timing
        row.state = "MISMATCH" if mism else "MATCHED"
        row.mismatches = mism
        row.reconciled_at = _now()
        return row

    # ── payout webhooks (R2-5) ─────────────────────────────────────────

    def apply_payout_event(self, event_account: Optional[str], payout: Dict, failed: bool,
                           env: Optional[IntegrationEnvironment] = None) -> Dict:
        """payout.paid / payout.failed from the webhook inbox. The tenant comes from the connected account
        row (never from the event body); a payout of an untracked account is ignored. Re-applying the same
        payout state changes nothing (upsert on organization + account + payout id)."""
        env = env or _resolve_environment()
        pid = payout.get("id")
        if not event_account or not pid:
            return {"action": "ignored", "reason": "no connected account or payout id"}
        acct = (self.db.query(StripeConnectedAccount).filter(StripeConnectedAccount.connected_account_id == event_account,
                                                             StripeConnectedAccount.environment == env).first())
        if acct is None:
            return {"action": "ignored", "reason": "no matching local connection"}
        org = acct.organization_id
        if not failed:
            row = self._reconcile_one(org, event_account, {**payout, "status": payout.get("status") or "paid"})
            self.db.commit()
            return {"action": "payout_reconciled", "payout_id": pid, "state": row.state}
        # failed: flag for review without a Stripe call; amounts of an earlier reconciliation are kept
        cur = (payout.get("currency") or "").upper()
        row = (self.db.query(StripePayoutRecon).filter_by(organization_id=org, connected_account_id=event_account,
                                                          payout_id=pid).first())
        if row is None:
            row = StripePayoutRecon(organization_id=org, connected_account_id=event_account, payout_id=pid,
                                    currency=cur, payout_amount=_major(payout.get("amount"), cur), txn_count=0,
                                    gross_amount=0, fee_amount=0, net_amount=0, matched_payments=0,
                                    state="MISMATCH", mismatches=[], reconciled_at=_now())
            self.db.add(row)
        codes = [m.get("code") for m in (row.mismatches or [])]
        if row.payout_status == "failed" and "PAYOUT_FAILED" in codes:
            return {"action": "already_recorded", "payout_id": pid}
        row.payout_status = "failed"
        row.state = "MISMATCH"
        row.mismatches = [m for m in (row.mismatches or []) if m.get("code") != "PAYOUT_FAILED"] + [
            {"code": "PAYOUT_FAILED", "failure_code": payout.get("failure_code")}]
        row.reconciled_at = _now()
        self.db.commit()
        return {"action": "payout_flagged_for_review", "payout_id": pid}

    # ── onboarding status (fresh from Stripe) ──────────────────────────

    def onboarding_status(self, organization_id: int, env: Optional[IntegrationEnvironment] = None) -> Dict:
        """Requirements status for the settings screen. Always a fresh account fetch (never the return URL);
        the local row is synced from it. No row = not connected, and no Stripe call is made."""
        env = env or _resolve_environment()
        empty = {"missing": [], "past_due": [], "eventually_due": [], "pending_verification": [], "disabled_reason": None}
        row = (self.db.query(StripeConnectedAccount).filter(StripeConnectedAccount.organization_id == organization_id,
                                                            StripeConnectedAccount.environment == env).first())
        if row is None:
            return {"state": "NOT_CONNECTED", "connected_account_id": None, **empty}
        if row.status == IntegrationConnectionStatus.DISCONNECTED:
            return {"state": "DISCONNECTED", "connected_account_id": row.connected_account_id, **empty,
                    "disabled_reason": row.disabled_reason}
        acct = self.client.retrieve_account(row.connected_account_id)
        if acct.get("id") != row.connected_account_id:
            raise BadRequestException("Stripe returned a different account. Nothing was changed.")
        derived = _derive_status(acct)
        StripeConnectService(self.db)._sync_account_fields(row, acct, derived, utc_now_naive())
        self.db.commit()
        reqs = acct.get("requirements") or {}
        state = {IntegrationConnectionStatus.ACTIVE: "COMPLETE",
                 IntegrationConnectionStatus.ACTION_REQUIRED: "ACTION_REQUIRED",
                 IntegrationConnectionStatus.ONBOARDING_INCOMPLETE: "ONBOARDING_INCOMPLETE"}.get(derived, "RESTRICTED")
        return {"state": state, "connected_account_id": row.connected_account_id,
                "charges_enabled": bool(acct.get("charges_enabled")), "payouts_enabled": bool(acct.get("payouts_enabled")),
                "details_submitted": bool(acct.get("details_submitted")),
                "missing": list(reqs.get("currently_due") or []), "past_due": list(reqs.get("past_due") or []),
                "eventually_due": list(reqs.get("eventually_due") or []),
                "pending_verification": list(reqs.get("pending_verification") or []),
                "disabled_reason": reqs.get("disabled_reason")}

    # ── mismatches only ────────────────────────────────────────────────

    def mismatches(self, organization_id: int, limit: int = 200) -> Dict:
        """Payouts in MISMATCH, organization scoped, ids/amounts/codes only. An item that names a Billing
        payment carries the invoices that payment was allocated to (same organization)."""
        rows = (self.db.query(StripePayoutRecon).filter(StripePayoutRecon.organization_id == organization_id,
                                                        StripePayoutRecon.state == "MISMATCH")
                .order_by(StripePayoutRecon.id.desc()).limit(limit).all())
        items = self._mismatch_items(organization_id, rows)
        return {"count": len(items), "items": items}

    def _mismatch_items(self, organization_id: int, rows: list) -> List[dict]:
        from app.modules.billing.models import Invoice, PaymentAllocation

        pay_ids = {m.get("payment_id") for r in rows for m in (r.mismatches or []) if m.get("payment_id")}
        inv_by_pay: Dict[int, list] = defaultdict(list)
        if pay_ids:
            q = (self.db.query(PaymentAllocation.payment_id, Invoice.id, Invoice.invoice_number)
                 .join(Invoice, Invoice.id == PaymentAllocation.invoice_id)
                 .filter(PaymentAllocation.organization_id == organization_id, Invoice.organization_id == organization_id,
                         PaymentAllocation.payment_id.in_(pay_ids)))
            for pid, iid, num in q.all():
                inv_by_pay[pid].append({"invoice_id": iid, "invoice_number": num})
        items = []
        for r in rows:
            ms = []
            for m in (r.mismatches or []):
                item = dict(m)
                item["invoices"] = inv_by_pay.get(m.get("payment_id"), []) if m.get("payment_id") else []
                ms.append(item)
            items.append({"payout_id": r.payout_id, "currency": r.currency, "payout_amount": str(r.payout_amount),
                          "status": r.payout_status, "net": str(r.net_amount), "fees": str(r.fee_amount),
                          "reconciled_at": r.reconciled_at.isoformat() if r.reconciled_at else None, "mismatches": ms})
        return items

    # ── the reconciliation screen (read-only, no Stripe call) ──────────────

    def overview(self, organization_id: int, date_from: Optional[datetime] = None, date_to: Optional[datetime] = None,
                 limit: int = 200, env: Optional[IntegrationEnvironment] = None) -> Dict:
        """What the Payout reconciliation screen shows, from rows already stored. It never says "no mismatches" when
        nothing was checked: `state` is NOT_CONNECTED, NO_PAYOUTS (connected, and no card payment yet that could be paid
        out), NOT_RUN (payments exist, reconciliation has not stored a payout), ALL_MATCH or MISMATCHES.
        The date filter applies to the payout's arrival date (reconciliation time when Stripe gave none)."""
        from sqlalchemy import func

        from app.modules.billing.models import Payment

        env = env or _resolve_environment()
        acct = (self.db.query(StripeConnectedAccount).filter(StripeConnectedAccount.organization_id == organization_id,
                                                             StripeConnectedAccount.environment == env).first())
        connected = acct is not None and acct.status != IntegrationConnectionStatus.DISCONNECTED
        base = self.db.query(StripePayoutRecon).filter(StripePayoutRecon.organization_id == organization_id)
        stamp = func.coalesce(StripePayoutRecon.arrival_date, StripePayoutRecon.reconciled_at)
        q = base
        if date_from is not None:
            q = q.filter(stamp >= date_from)
        if date_to is not None:
            q = q.filter(stamp <= date_to)
        rows = q.order_by(stamp.desc(), StripePayoutRecon.id.desc()).limit(limit).all()
        last = base.with_entities(func.max(StripePayoutRecon.reconciled_at)).scalar()
        total_ever = base.count()

        detail = {p["payout_id"]: p for p in self._mismatch_items(organization_id, [r for r in rows if r.state == "MISMATCH"])}
        payouts = []
        for r in rows:
            payouts.append({
                "payout_id": r.payout_id, "date": (r.arrival_date or r.reconciled_at).isoformat() if (r.arrival_date or r.reconciled_at) else None,
                "currency": r.currency, "amount": str(r.payout_amount), "fees": str(r.fee_amount),
                "expected": str(r.net_amount), "actual": str(r.payout_amount),
                "difference": str(Decimal(str(r.payout_amount)) - Decimal(str(r.net_amount))),
                "payout_status": r.payout_status, "state": r.state, "transactions": r.txn_count,
                "reconciled_at": r.reconciled_at.isoformat() if r.reconciled_at else None,
                "mismatches": detail.get(r.payout_id, {}).get("mismatches", [])})
        mismatch_count = sum(1 for r in rows if r.state == "MISMATCH")
        dated = [r.arrival_date or r.reconciled_at for r in rows if (r.arrival_date or r.reconciled_at)]

        if not connected:
            state = "NOT_CONNECTED"
        elif total_ever == 0:
            paid_any = (self.db.query(Payment.id).filter(
                Payment.organization_id == organization_id,
                (Payment.gateway_charge_id.isnot(None)) | (Payment.stripe_payment_intent_id.isnot(None))).first()) is not None
            state = "NOT_RUN" if paid_any else "NO_PAYOUTS"
        elif not rows:
            state = "NONE_IN_RANGE"
        else:
            state = "MISMATCHES" if mismatch_count else "ALL_MATCH"
        return {"state": state, "connected": connected, "checked": len(rows), "mismatch_count": mismatch_count,
                "last_checked_at": last.isoformat() if last else None,
                "checked_up_to": max(dated).isoformat() if dated else None, "payouts": payouts}

    # ── reads ──────────────────────────────────────────────────────────────

    def summary(self, organization_id: int, rows: Optional[List[StripePayoutRecon]] = None) -> Dict:
        if rows is None:
            rows = (self.db.query(StripePayoutRecon).filter(StripePayoutRecon.organization_id == organization_id)
                    .order_by(StripePayoutRecon.id.desc()).limit(200).all())
        by_cur: Dict[str, dict] = defaultdict(lambda: {"payouts": 0, "payout_total": Decimal("0"), "fees": Decimal("0"),
                                                       "mismatched_payouts": 0})
        for r in rows:
            c = by_cur[r.currency]
            c["payouts"] += 1
            c["payout_total"] += Decimal(str(r.payout_amount))
            c["fees"] += Decimal(str(r.fee_amount))
            c["mismatched_payouts"] += 1 if r.state == "MISMATCH" else 0
        return {
            "payouts": [{"payout_id": r.payout_id, "currency": r.currency, "payout_amount": str(r.payout_amount),
                         "status": r.payout_status, "transactions": r.txn_count, "matched_payments": r.matched_payments,
                         "gross": str(r.gross_amount), "fees": str(r.fee_amount), "net": str(r.net_amount),
                         "state": r.state, "mismatches": r.mismatches or []} for r in rows],
            "by_currency": {k: {**v, "payout_total": str(v["payout_total"]), "fees": str(v["fees"])} for k, v in by_cur.items()},
        }
