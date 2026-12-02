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
import hashlib
import hmac
import secrets
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException, NotFoundException
from app.core.security import signing_secret
from app.modules.billing.models import (
    IntegrationConnectionStatus, IntegrationEnvironment, Payment, StripeConnectedAccount,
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
        StripeConnectService(self.db)._sync_account_fields(row, acct, _derive_status(acct), datetime.utcnow())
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
        self.db.commit()
        return self.summary(organization_id, rows=out)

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
            if t.get("type") not in ("charge", "payment"):
                continue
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
                mism.append({"code": "AMOUNT_MISMATCH", "balance_transaction_id": t.get("id")})
            if Decimal(str(pay.gateway_fee or 0)) > 0 and Decimal(str(pay.gateway_fee)) != f:
                mism.append({"code": "FEE_MISMATCH", "balance_transaction_id": t.get("id")})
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
        row.state = "MISMATCH" if mism else "MATCHED"
        row.mismatches = mism
        row.reconciled_at = _now()
        return row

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
