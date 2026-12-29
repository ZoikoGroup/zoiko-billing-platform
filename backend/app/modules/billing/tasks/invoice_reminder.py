"""
backend/app/modules/billing/tasks/invoice_reminder.py
-------------------------------------------------------
Scheduled job for ZB-INV-011: Pre-due invoice reminder.

Queries open invoices whose due date is exactly N days away
(where N = settings.INVOICE_REMINDER_LEAD_DAYS) and dispatches
a pre-due reminder email.
"""

from app.modules.billing.utils.document_dates import document_date
from app.modules.billing.services.issuing_company import issuer_branding
from app.core.time_utils import utc_now_naive
import logging
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict

from app.config import settings
from app.database import SessionLocal
from app.modules.billing.models import Invoice, InvoiceStatus
from app.services.email_service import send_invoice_reminder_email
from app.modules.billing.utils.currency_utils import format_amount

logger = logging.getLogger("zoiko_billing")


def _due_for_reminder(db, today):
    """Open invoices whose due date is exactly each org's "Payment reminder
    days before" setting away (BillingConfiguration.payment_reminder_days_before;
    0 turns reminders off for that org). Orgs without a configuration row use
    the platform default INVOICE_REMINDER_LEAD_DAYS. Already-reminded
    invoices are skipped."""
    from app.modules.billing.models import BillingConfiguration

    lead_by_org = {
        org_id: days
        for org_id, days in db.query(BillingConfiguration.organization_id, BillingConfiguration.payment_reminder_days_before).all()
    }
    max_lead = max([int(d or 0) for d in lead_by_org.values()] + [int(settings.INVOICE_REMINDER_LEAD_DAYS or 0)])
    if max_lead <= 0:
        return []
    open_invoices = (
        db.query(Invoice)
        .filter(
            Invoice.status.in_([InvoiceStatus.SENT, InvoiceStatus.PARTIALLY_PAID]),
            Invoice.is_active == True,
            Invoice.deleted_at == None,
            Invoice.balance_due > 0,
            Invoice.reminded_at.is_(None),
            Invoice.due_date > today,
            Invoice.due_date <= today + timedelta(days=max_lead),
        )
        .all()
    )
    due = []
    for inv in open_invoices:
        lead = lead_by_org.get(inv.organization_id, settings.INVOICE_REMINDER_LEAD_DAYS)
        if lead and lead > 0 and inv.due_date == today + timedelta(days=int(lead)):
            due.append(inv)
    return due


def run_invoice_reminder_job() -> Dict[str, Any]:
    """Entry point called by APScheduler for ZB-INV-011 pre-due reminders.

    Queries invoices due in each org's payment_reminder_days_before days.
    """
    start_time = time.monotonic()
    logger.info("[SCHEDULER] Invoice pre-due reminder job started")

    summary = {
        "started_at": utc_now_naive().isoformat(),
        "invoices_checked": 0,
        "reminders_sent": 0,
        "errors": [],
    }

    if not settings.ENABLE_INVOICE_PRE_DUE_REMINDER:
        logger.info("[SCHEDULER] Invoice pre-due reminders are disabled in settings")
        summary["duration_seconds"] = round(time.monotonic() - start_time, 3)
        return summary

    db = SessionLocal()
    try:
        invoices = _due_for_reminder(db, utc_now_naive().date())
        summary["invoices_checked"] = len(invoices)

        for inv in invoices:
            try:
                recipient_email = None
                customer_name = "Valued Customer"
                if inv.customer:
                    recipient_email = getattr(inv.customer, "email", None)
                    customer_name = (
                        getattr(inv.customer, "display_name", None)
                        or getattr(inv.customer, "company_name", None)
                        or customer_name
                    )

                if not recipient_email:
                    logger.warning(
                        f"[SCHEDULER] Invoice #{inv.invoice_number} has no customer email; skipping reminder"
                    )
                    continue

                sent = send_invoice_reminder_email(
                    issuer=issuer_branding(db, inv.organization_id, inv),
                    email=recipient_email,
                    customer_name=customer_name,
                    invoice_number=inv.invoice_number,
                    due_date=document_date(db, inv.organization_id, inv, inv.due_date),
                    days_until_due=(inv.due_date - utc_now_naive().date()).days if inv.due_date else 0,
                    balance_due=format_amount(inv.balance_due, inv.currency).replace(",", ""),
                    currency=inv.currency or "USD",
                    organization_id=inv.organization_id,
                    db=db,
                )
                if sent:
                    inv.reminded_at = utc_now_naive()
                    db.commit()
                    summary["reminders_sent"] += 1
            except Exception as exc:
                db.rollback()
                err_msg = f"Failed to send reminder for invoice #{inv.invoice_number}: {exc}"
                logger.exception(err_msg)
                summary["errors"].append(err_msg)

    except Exception as exc:
        err_msg = f"Error in run_invoice_reminder_job: {exc}"
        logger.exception(err_msg)
        summary["errors"].append(err_msg)
    finally:
        db.close()

    summary["duration_seconds"] = round(time.monotonic() - start_time, 3)
    logger.info(
        f"[SCHEDULER] Invoice pre-due reminder job finished. Sent {summary['reminders_sent']} reminders."
    )
    return summary
