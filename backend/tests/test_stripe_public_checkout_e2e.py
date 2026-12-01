"""tests/test_stripe_public_checkout_e2e.py
-------------------------------------------
Comprehensive end-to-end tests for both Plane 1 (SaaS platform billing)
and Plane 2 (tenant-to-customer billing) Stripe public checkout & invoice flows.
"""
from decimal import Decimal
from unittest.mock import MagicMock, patch
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.modules.organizations.models import Organization
from app.modules.billing.models import (
    BillingCustomer, Invoice, InvoiceStatus,
    IntegrationConnectionStatus, IntegrationEnvironment,
    StripeConnectedAccount,
)
from app.modules.billing.services.invoice_service import InvoiceService
from app.modules.commercial.models import (
    CommercialAccount, PlatformInvoice,
)
from app.modules.commercial.enums import (
    CommercialAccountStatus, PlatformInvoiceStatus, PlatformPaymentStatus,
    PlatformInvoicePaymentStatus,
)
from app.modules.commercial.platform_invoice_service import PlatformInvoiceService
from app.modules.commercial.platform_stripe_service import PlatformStripeService


@pytest.fixture(autouse=True)
def configure_stripe_keys(monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "STRIPE_PUBLISHABLE_KEY", "pk_test_sample_key")
    monkeypatch.setattr(settings, "PLATFORM_STRIPE_SECRET_KEY", "sk_test_sample_key")
    monkeypatch.setattr(settings, "PLATFORM_STRIPE_WEBHOOK_SECRET", "whsec_sample_key")


@pytest.fixture(scope="function")
def db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()
    Base.metadata.drop_all(engine)


def _seed_plane2_data(db, org_id=1, has_connect=False):
    from datetime import date
    org = Organization(id=org_id, organization_name="Acme Corp", organization_code=f"acme-{org_id}")
    db.add(org)

    cust = BillingCustomer(
        id=org_id * 10,
        organization_id=org_id,
        customer_code=f"CUST-{org_id}",
        company_name="Buyer LLC",
        display_name="Buyer Customer",
        currency="USD",
    )
    db.add(cust)

    inv = Invoice(
        id=org_id * 100,
        organization_id=org_id,
        customer_id=cust.id,
        invoice_number=f"INV-{org_id:04d}",
        status=InvoiceStatus.SENT,
        total_amount=Decimal("150.00"),
        balance_due=Decimal("150.00"),
        paid_amount=Decimal("0.00"),
        currency="USD",
        issue_date=date.today(),
        due_date=date.today(),
    )
    db.add(inv)

    if has_connect:
        connect = StripeConnectedAccount(
            organization_id=org_id,
            environment=IntegrationEnvironment.TEST,
            connected_account_id=f"acct_test_{org_id}",
            status=IntegrationConnectionStatus.ACTIVE,
            charges_enabled=True,
            payouts_enabled=True,
            details_submitted=True,
        )
        db.add(connect)

    db.commit()
    return org, cust, inv


class TestPlane2PublicInvoiceStripe:
    def test_public_invoice_view_unconfigured_when_no_connect(self, db):
        org, cust, inv = _seed_plane2_data(db, org_id=1, has_connect=False)
        svc = InvoiceService(db)
        token = svc._public_invoice_token(inv.id)

        view = svc.get_public_invoice(token)
        assert view["id"] == inv.id
        assert view["invoice_number"] == inv.invoice_number
        assert view["payment"]["stripe"]["configured"] is False
        assert view["payment"]["stripe"]["publishable_key"] is None
        # The page gets a safe reason code, not a generic "not enabled".
        assert view["payment"]["stripe"]["reason"] == "not_connected"

    def test_public_draft_invoice_is_not_payable(self, db):
        org, cust, inv = _seed_plane2_data(db, org_id=11, has_connect=False)
        inv.status = InvoiceStatus.DRAFT
        db.commit()

        svc = InvoiceService(db)
        view = svc.get_public_invoice(svc._public_invoice_token(inv.id))

        assert view["payment"]["payable"] is False

    def test_public_invoice_view_configured_when_connect_active(self, db):
        org, cust, inv = _seed_plane2_data(db, org_id=2, has_connect=True)
        svc = InvoiceService(db)
        token = svc._public_invoice_token(inv.id)

        view = svc.get_public_invoice(token)
        assert view["id"] == inv.id
        assert view["payment"]["stripe"]["configured"] is True
        assert view["payment"]["stripe"]["publishable_key"] is not None
        assert view["payment"]["stripe"]["reason"] is None

    def test_pay_online_follows_connect_readiness_not_the_payment_methods_list(self, db):
        """"Pay online" depends on Stripe Connect readiness only. The old
        Stripe / card toggles are gone and the payment methods list only
        drives the OFFLINE methods, so neither an emptied list nor the legacy
        gateway_stripe_enabled flag may switch online payment on or off."""
        from app.modules.billing.services.settings_service import BillingConfigurationService

        org, cust, inv = _seed_plane2_data(db, org_id=21, has_connect=True)
        config = BillingConfigurationService(db).get_configuration(21)
        config.supported_payment_methods = []        # no methods listed at all
        config.gateway_stripe_enabled = False        # the removed toggle, off
        db.commit()
        svc = InvoiceService(db)
        view = svc.get_public_invoice(svc._public_invoice_token(inv.id))
        assert view["payment"]["stripe"]["configured"] is True      # button available
        assert view["payment"]["gateways"] == []                    # no offline methods listed

        # And the reverse: card listed + legacy flag on, but no connected account.
        org2, cust2, inv2 = _seed_plane2_data(db, org_id=22, has_connect=False)
        config2 = BillingConfigurationService(db).get_configuration(22)
        config2.supported_payment_methods = ["credit_card", "bank_transfer"]
        config2.gateway_stripe_enabled = True
        db.commit()
        view2 = svc.get_public_invoice(svc._public_invoice_token(inv2.id))
        assert view2["payment"]["stripe"]["configured"] is False
        assert view2["payment"]["stripe"]["reason"] == "not_connected"

    def test_public_checkout_graceful_response_when_no_connect(self, db):
        org, cust, inv = _seed_plane2_data(db, org_id=3, has_connect=False)
        svc = InvoiceService(db)
        token = svc._public_invoice_token(inv.id)

        result = svc.create_public_checkout_session(token=token)
        assert result["configured"] is False
        assert result["checkout_url"] is None
        assert "not enabled yet for this merchant" in result["message"]

    @patch("stripe.Customer.create")
    @patch("stripe.checkout.Session.create")
    def test_public_checkout_succeeds_when_connect_active(self, mock_session_create, mock_cust_create, db, monkeypatch):
        from app.config import settings
        mock_cust_create.return_value = MagicMock(id="cus_test_999")
        mock_session_create.return_value = MagicMock(
            id="cs_test_session_123",
            url="https://checkout.stripe.com/pay/cs_test_session_123",
        )

        org, cust, inv = _seed_plane2_data(db, org_id=4, has_connect=True)
        inv.balance_due = Decimal("42.50")  # partial payment / credit already applied
        db.commit()
        monkeypatch.setattr(settings, "FRONTEND_URL", "https://billing.example.test")
        svc = InvoiceService(db)
        token = svc._public_invoice_token(inv.id)

        result = svc.create_public_checkout_session(token=token)
        assert result["configured"] is True
        assert result["checkout_url"] == "https://checkout.stripe.com/pay/cs_test_session_123"
        assert result["session_id"] == "cs_test_session_123"

        # Verify stripe_account parameter was passed to ensure Plane 2 isolation
        mock_session_create.assert_called_once()
        stripe_args = mock_session_create.call_args.kwargs
        assert stripe_args.get("stripe_account") == "acct_test_4"
        assert stripe_args["line_items"] == [{
            "quantity": 1,
            "price_data": {
                "currency": "usd",
                "unit_amount": 4250,
                "product_data": {"name": f"Invoice {inv.invoice_number} balance due"},
            },
        }]
        assert stripe_args["success_url"].startswith(f"https://billing.example.test/invoice/{token}?paid=true&session_id=")
        assert "{CHECKOUT_SESSION_ID}" in stripe_args["success_url"]
        assert stripe_args["cancel_url"] == f"https://billing.example.test/invoice/{token}?cancelled=true"

    def test_stripe_minor_unit_conversion_respects_currency_precision(self):
        from app.modules.billing.services.stripe_service import _from_cents, _to_cents

        assert _to_cents(Decimal("123.45"), "USD") == 12345
        assert _to_cents(Decimal("123"), "JPY") == 123
        assert _to_cents(Decimal("12.345"), "KWD") == 12345
        assert _from_cents(123, "JPY") == Decimal("123")
        assert _from_cents(12345, "KWD") == Decimal("12.345")


class TestPlane1PlatformInvoiceStripe:
    @patch("stripe.Customer.create")
    @patch("stripe.checkout.Session.create")
    def test_plane1_checkout_and_webhook_settlement(self, mock_session_create, mock_cust_create, db):
        from datetime import date
        org = Organization(id=10, organization_name="Tenant Ten", organization_code="tenant-ten")
        db.add(org)

        account = CommercialAccount(
            id=10,
            organization_id=org.id,
            status=CommercialAccountStatus.ACTIVE,
        )
        db.add(account)

        pinv = PlatformInvoice(
            id=50,
            commercial_account_id=account.id,
            invoice_number="PINV-0050",
            status=PlatformInvoiceStatus.ISSUED,
            payment_status=PlatformInvoicePaymentStatus.NONE,
            total_amount=Decimal("299.00"),
            balance_due=Decimal("299.00"),
            paid_amount=Decimal("0.00"),
            currency="USD",
            issue_date=date.today(),
            due_date=date.today(),
            public_token="test_token_pinv_50",
        )
        db.add(pinv)
        db.commit()

        mock_cust_create.return_value = MagicMock(id="cus_platform_10")
        mock_session_create.return_value = MagicMock(
            id="cs_platform_session_50",
            url="https://checkout.stripe.com/pay/cs_platform_session_50",
        )

        stripe_svc = PlatformStripeService(db)
        res = stripe_svc.create_checkout_session_for_invoice(pinv)

        assert res["session_id"] == "cs_platform_session_50"
        assert res["checkout_url"] == "https://checkout.stripe.com/pay/cs_platform_session_50"

        # Webhook processing for checkout.session.completed
        event_payload = {
            "id": "evt_platform_cs_completed_50",
            "type": "checkout.session.completed",
            "livemode": False,
            "data": {
                "object": {
                    "id": "cs_platform_session_50",
                    "payment_status": "paid",
                    "amount_total": 29900,
                    "currency": "usd",
                    "metadata": {"platform_invoice_id": str(pinv.id)},
                }
            },
        }

        with patch("stripe.Webhook.construct_event", return_value=event_payload):
            hook_res = stripe_svc.handle_webhook_event(b"{}", "dummy_sig")
            assert hook_res.get("received") is True

        # Refresh pinv and verify paid status
        db.refresh(pinv)
        assert pinv.payment_status == PlatformInvoicePaymentStatus.FULL
        assert pinv.status == PlatformInvoiceStatus.PAID
        assert pinv.balance_due == Decimal("0.00")
        assert pinv.paid_amount == Decimal("299.00")


class TestPlane1PublicInvoiceOnlinePaymentFlag:
    """The public platform-invoice view says whether card payment can start,
    so the page shows payment instructions instead of a Pay button that can
    only dead-end on "Online payment is not available yet"."""

    def _invoice(self, db):
        from datetime import date

        org = Organization(id=11, organization_name="Tenant Eleven", organization_code="tenant-eleven")
        db.add(org)
        account = CommercialAccount(id=11, organization_id=org.id, status=CommercialAccountStatus.ACTIVE)
        db.add(account)
        db.add(PlatformInvoice(
            id=51, commercial_account_id=account.id, invoice_number="PINV-0051",
            status=PlatformInvoiceStatus.ISSUED, payment_status=PlatformInvoicePaymentStatus.NONE,
            total_amount=Decimal("149.00"), balance_due=Decimal("149.00"), paid_amount=Decimal("0.00"),
            currency="USD", issue_date=date.today(), due_date=date.today(), public_token="tok_pinv_51",
        ))
        db.commit()

    @pytest.mark.parametrize("key,expected", [("", False), ("sk_test_123", True)])
    def test_view_reports_whether_online_payment_is_available(self, db, monkeypatch, key, expected):
        from app.modules.commercial import platform_stripe_service
        from app.modules.commercial.commercial_billing_router import get_public_invoice

        self._invoice(db)
        monkeypatch.setattr(platform_stripe_service, "_platform_secret_key", lambda: key)
        view = get_public_invoice("tok_pinv_51", db=db)
        assert view["online_payment_available"] is expected
        assert view["invoice_number"] == "PINV-0051"


class TestPlatformInvoiceCheckoutEndpoints:
    """Verifies public platform invoice lookup, token validation, 404 behavior,
    and checkout session handling across the HTTP route layer."""

    def test_lookup_valid_token(self, db):
        from app.modules.commercial.commercial_billing_router import get_public_invoice
        from datetime import date

        org = Organization(id=20, organization_name="Tenant Twenty", organization_code="tenant-twenty")
        db.add(org)
        account = CommercialAccount(id=20, organization_id=org.id, status=CommercialAccountStatus.ACTIVE)
        db.add(account)
        db.add(PlatformInvoice(
            id=60, commercial_account_id=account.id, invoice_number="PINV-0060",
            status=PlatformInvoiceStatus.ISSUED, payment_status=PlatformInvoicePaymentStatus.NONE,
            total_amount=Decimal("200.00"), balance_due=Decimal("200.00"), paid_amount=Decimal("0.00"),
            currency="USD", issue_date=date.today(), due_date=date.today(), public_token="tok_valid_pinv_60",
        ))
        db.commit()

        res = get_public_invoice("tok_valid_pinv_60", db=db)
        assert res["invoice_number"] == "PINV-0060"
        assert res["balance_due"] == "200.00"

    def test_lookup_invalid_token_raises_404(self, db):
        from fastapi import HTTPException
        from app.modules.commercial.commercial_billing_router import get_public_invoice

        with pytest.raises(HTTPException) as exc_info:
            get_public_invoice("non_existent_token_xyz", db=db)
        assert exc_info.value.status_code == 404
        assert "Invoice not found or link expired" in str(exc_info.value.detail)

    def test_checkout_invalid_token_raises_404(self, db):
        from fastapi import HTTPException
        from app.modules.commercial.platform_stripe_router import create_checkout_session

        with pytest.raises(HTTPException) as exc_info:
            create_checkout_session("non_existent_token_xyz", db=db)
        assert exc_info.value.status_code == 404
        assert "Invoice not found or link expired" in str(exc_info.value.detail)

    def test_checkout_non_payable_invoice_raises_400(self, db):
        from datetime import date
        from fastapi import HTTPException
        from app.modules.commercial.platform_stripe_router import create_checkout_session

        org = Organization(id=21, organization_name="Tenant Twenty-One", organization_code="tenant-twenty-one")
        db.add(org)
        account = CommercialAccount(id=21, organization_id=org.id, status=CommercialAccountStatus.ACTIVE)
        db.add(account)
        db.add(PlatformInvoice(
            id=61, commercial_account_id=account.id, invoice_number="PINV-0061",
            status=PlatformInvoiceStatus.VOIDED, payment_status=PlatformInvoicePaymentStatus.NONE,
            total_amount=Decimal("200.00"), balance_due=Decimal("0.00"), paid_amount=Decimal("0.00"),
            currency="USD", issue_date=date.today(), due_date=date.today(), public_token="tok_voided_61",
        ))
        db.commit()

        with pytest.raises(HTTPException) as exc_info:
            create_checkout_session("tok_voided_61", db=db)
        assert exc_info.value.status_code == 400
        assert "cannot be paid" in str(exc_info.value.detail).lower()

    @patch("stripe.Customer.create")
    @patch("stripe.checkout.Session.create")
    def test_checkout_session_success(self, mock_session_create, mock_cust_create, db):
        from datetime import date
        from app.modules.commercial.platform_stripe_router import create_checkout_session

        org = Organization(id=22, organization_name="Tenant Twenty-Two", organization_code="tenant-twenty-two")
        db.add(org)
        account = CommercialAccount(id=22, organization_id=org.id, status=CommercialAccountStatus.ACTIVE)
        db.add(account)
        db.add(PlatformInvoice(
            id=62, commercial_account_id=account.id, invoice_number="PINV-0062",
            status=PlatformInvoiceStatus.ISSUED, payment_status=PlatformInvoicePaymentStatus.NONE,
            total_amount=Decimal("300.00"), balance_due=Decimal("300.00"), paid_amount=Decimal("0.00"),
            currency="USD", issue_date=date.today(), due_date=date.today(), public_token="tok_payable_62",
        ))
        db.commit()

        mock_cust_create.return_value = MagicMock(id="cus_test_22")
        mock_session_create.return_value = MagicMock(
            id="cs_test_62",
            url="https://checkout.stripe.com/pay/cs_test_62",
        )

        res = create_checkout_session("tok_payable_62", db=db)
        assert res["session_id"] == "cs_test_62"
        assert res["checkout_url"] == "https://checkout.stripe.com/pay/cs_test_62"
