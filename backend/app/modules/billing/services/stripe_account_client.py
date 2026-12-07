"""
app/modules/billing/services/stripe_account_client.py
----------------------------------------------------
The Stripe calls P1-8 needs, behind a small contract so tests use a fake (tests/fixtures/stripe_fake_client.py):

  create_account(country, metadata)        a Standard connected account (platform key, no tenant secret)
  create_account_link(account, return_url, refresh_url)   hosted onboarding link, short lived
  retrieve_account(account)                the CURRENT requirements/capabilities (the return URL proves nothing)
  list_payouts(account, created_gte, created_lte)
  list_balance_transactions(account, payout_id)

Amounts are Stripe minor units. The live client uses the platform key already configured for Plane 2;
no call is made unless something invokes the service with it.
"""
from abc import ABC, abstractmethod
from typing import Dict, List, Optional


class StripeAccountClient(ABC):
    @abstractmethod
    def create_account(self, country: Optional[str], metadata: Dict[str, str]) -> Dict: ...

    @abstractmethod
    def create_account_link(self, account_id: str, return_url: str, refresh_url: str) -> Dict: ...

    @abstractmethod
    def retrieve_account(self, account_id: str) -> Dict: ...

    @abstractmethod
    def list_payouts(self, account_id: str, created_gte: Optional[int], created_lte: Optional[int]) -> List[Dict]: ...

    @abstractmethod
    def list_balance_transactions(self, account_id: str, payout_id: str) -> List[Dict]: ...


def _d(obj):
    return obj.to_dict() if hasattr(obj, "to_dict") else dict(obj)


class StripeLibAccountClient(StripeAccountClient):
    """Live client over the stripe package (platform key; connected account via stripe_account)."""

    def __init__(self):
        from app.modules.billing.services.stripe_connect_service import _stripe_module
        self.stripe = _stripe_module()

    def create_account(self, country, metadata):
        args = {"type": "standard", "metadata": metadata}
        if country:
            args["country"] = country
        return _d(self.stripe.Account.create(**args))

    def create_account_link(self, account_id, return_url, refresh_url):
        return _d(self.stripe.AccountLink.create(account=account_id, return_url=return_url,
                                                 refresh_url=refresh_url, type="account_onboarding"))

    def retrieve_account(self, account_id):
        return _d(self.stripe.Account.retrieve(account_id))

    def list_payouts(self, account_id, created_gte, created_lte):
        created = {k: v for k, v in (("gte", created_gte), ("lte", created_lte)) if v is not None}
        res = self.stripe.Payout.list(stripe_account=account_id, limit=100, **({"created": created} if created else {}))
        return [_d(p) for p in res.auto_paging_iter()]

    def list_balance_transactions(self, account_id, payout_id):
        res = self.stripe.BalanceTransaction.list(stripe_account=account_id, payout=payout_id, limit=100)
        return [_d(t) for t in res.auto_paging_iter()]
