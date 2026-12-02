"""A fake Stripe account client for P1-8 (no network, no key). Amounts in minor units."""
from app.modules.billing.services.stripe_account_client import StripeAccountClient


class FakeStripeAccountClient(StripeAccountClient):
    def __init__(self):
        self.accounts = {}            # id -> account dict (what retrieve_account returns)
        self.links = []               # (account, return_url, refresh_url)
        self.payouts = []             # payout dicts
        self.txns = {}                # payout_id -> [balance transaction dicts]
        self.created = 0

    def create_account(self, country, metadata):
        self.created += 1
        acct = {"id": f"acct_fake{self.created}", "country": country, "details_submitted": False,
                "charges_enabled": False, "payouts_enabled": False, "requirements": {"currently_due": ["external_account"]}}
        self.accounts[acct["id"]] = acct
        return dict(acct)

    def create_account_link(self, account_id, return_url, refresh_url):
        self.links.append((account_id, return_url, refresh_url))
        return {"url": f"https://connect.stripe.test/setup/{account_id}", "expires_at": 0}

    def retrieve_account(self, account_id):
        return dict(self.accounts[account_id])

    def list_payouts(self, account_id, created_gte, created_lte):
        return list(self.payouts)

    def list_balance_transactions(self, account_id, payout_id):
        return list(self.txns.get(payout_id, []))

    def complete_kyc(self, account_id):
        self.accounts[account_id].update(details_submitted=True, charges_enabled=True, payouts_enabled=True,
                                         requirements={"currently_due": []})
