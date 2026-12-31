"""
core/scheduler.py
-----------------
APScheduler singleton for background periodic jobs (billing dunning,
recurring subscription billing, overdue-invoice detection).

Uses BackgroundScheduler (thread-based) — no Redis/Celery required.
Integrates with FastAPI startup/shutdown lifecycle. Only started when
settings.ENABLE_RECURRING_BILLING_SCHEDULER is true — see app/main.py.
"""

from app.core.time_utils import utc_now_naive
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.jobstores.memory import MemoryJobStore
from apscheduler.executors.pool import ThreadPoolExecutor

logger = logging.getLogger("zoiko_billing")

_scheduler: BackgroundScheduler | None = None


def _tracked_job_runner(func_ref: str, job_id: str, display_name: str) -> None:
    """Wraps a scheduled job with real run-history telemetry (ZB-SA-CMD-003
    §8, Domain C — 'background job health'). Resolves func_ref lazily (same
    "import only when the job actually runs" behavior the string-based
    add_job() call had before this wrapper existed) and records exactly one
    JobRunLog row per execution: RUNNING at start, then SUCCEEDED/FAILED
    with timestamps and (on failure only) the error message. Never raises —
    a job's own failure must not crash the scheduler thread — but always
    re-logs it, matching the prior bare-call behavior's visibility.
    """
    import importlib

    from app.database import SessionLocal
    from app.modules.super_admin.models import JobRunLog, JobRunStatus

    module_path, func_name = func_ref.split(":")
    module = importlib.import_module(module_path)
    target = getattr(module, func_name)

    db = SessionLocal()
    run = JobRunLog(
        job_name=job_id,
        display_name=display_name,
        status=JobRunStatus.RUNNING,
        started_at=utc_now_naive(),
    )
    try:
        db.add(run)
        db.commit()
        target()
        run.status = JobRunStatus.SUCCEEDED
    except Exception as exc:  # noqa: BLE001 - a job's failure must not crash the scheduler thread
        run.status = JobRunStatus.FAILED
        run.error_message = str(exc)[:2000]
        logger.error("[SCHEDULER] Job %s failed: %s", job_id, exc, exc_info=True)
    finally:
        run.finished_at = utc_now_naive()
        try:
            db.commit()
        except Exception:
            db.rollback()

        # ZB-SA-CMD-003 §10 — real Attention Engine event ingestion. A
        # separate try/except: a bug in attention bookkeeping must never
        # mask the job's own real result above, nor crash the scheduler.
        try:
            from app.modules.super_admin.attention_service import AttentionService
            from app.modules.super_admin.models import AttentionSeverity, JobRunStatus as _JRS

            attention = AttentionService(db)
            if run.status == _JRS.FAILED:
                attention.report_or_update(
                    source="job_failure",
                    source_key=f"job:{job_id}",
                    title=f"{display_name} failing",
                    description=run.error_message,
                    base_severity=AttentionSeverity.P2,
                )
            else:
                attention.auto_resolve(source="job_failure", source_key=f"job:{job_id}")
            db.commit()
        except Exception:
            db.rollback()
            logger.exception("[SCHEDULER] Attention-Engine bookkeeping failed for job %s", job_id)
        finally:
            db.close()


def get_scheduler() -> BackgroundScheduler | None:
    return _scheduler


def start_scheduler() -> None:
    """Start the global scheduler. Called once at application startup."""
    global _scheduler
    if _scheduler is not None:
        logger.warning("Scheduler already started — skipping")
        return

    from app.config import settings
    from app.core.worker_safety import try_acquire_scheduler_leadership
    from app.database import engine

    if not try_acquire_scheduler_leadership(engine, settings.SCHEDULER_LEADER_LOCK):
        logger.info("Scheduler not started: another worker holds the scheduler leader lock.")
        return

    jobstores = {"default": MemoryJobStore()}
    executors = {"default": ThreadPoolExecutor(max_workers=2)}
    job_defaults = {
        "coalesce": True,
        "max_instances": 1,
        "misfire_grace_time": 3600,
    }

    _scheduler = BackgroundScheduler(
        jobstores=jobstores,
        executors=executors,
        job_defaults=job_defaults,
    )

    _register_billing_jobs(_scheduler)

    _scheduler.start()
    logger.info("Recurring billing scheduler started")


def shutdown_scheduler() -> None:
    """Gracefully shut down the scheduler. Called at application shutdown."""
    global _scheduler
    from app.core.worker_safety import release_scheduler_leadership

    release_scheduler_leadership()
    if _scheduler is None:
        return
    try:
        _scheduler.shutdown(wait=False)
        logger.info("Recurring billing scheduler shut down")
    except Exception as exc:
        logger.warning("Scheduler shutdown error: %s", exc)
    finally:
        _scheduler = None


def get_job_definitions() -> list[tuple[str, int, str, str]]:
    """(func_ref, interval_minutes, job_id, display_name) for every recurring
    job. Single source of truth — used both to register the jobs and by
    TelemetryService to compute each job's expected cadence for freshness
    (ZB-SA-CMD-003 §10.2), so the two can never silently drift apart."""
    from app.config import settings

    return [
        (
            # Switches confirmed legacy-to-governed migrations on their effective date; does nothing for a tenant whose flag is off.
            "app.modules.tax.tenant_migration:apply_due_job",
            60,
            "tenant_regime_migration_apply_job",
            "Apply confirmed tax regime migrations on their effective date",
        ),
        (
            # ZoikoSuite delivery worker (ZS-INT-06). Does nothing unless recording is on for some tenant, and delivery
            # goes through the refusing transport, so nothing is ever sent.
            "app.modules.zoikosuite.worker_job:run_outbox_delivery_job",
            1,
            "zoikosuite_outbox_delivery_job",
            "ZoikoSuite outbox delivery worker (refusing transport; off unless recording is on)",
        ),
        (
            "app.modules.billing.tasks.webhook_inbox:run_webhook_inbox_job",
            5,
            "webhook_inbox_job",
            "Stripe Webhook Inbox Worker (retries and dead-letter)",
        ),
        (
            "app.modules.billing.tasks.recurring_billing:run_recurring_billing_job",
            settings.RECURRING_BILLING_INTERVAL_MINUTES,
            "recurring_billing_job",
            "Recurring Subscription Billing",
        ),
        (
            "app.modules.billing.tasks.exchange_rates:run_exchange_rate_refresh_job",
            settings.EXCHANGE_RATE_REFRESH_INTERVAL_MINUTES,
            "exchange_rate_refresh_job",
            "Scheduled Exchange-Rate Refresh",
        ),
        (
            "app.modules.billing.tasks.overdue_invoices:run_overdue_invoice_job",
            settings.OVERDUE_INVOICE_CHECK_INTERVAL_MINUTES,
            "overdue_invoice_job",
            "Overdue Invoice Detection",
        ),
        (
            "app.modules.billing.tasks.quote_expiry_reminder:run_quote_expiry_reminder_job",
            settings.QUOTE_EXPIRY_REMINDER_INTERVAL_MINUTES,
            "quote_expiry_reminder_job",
            "Quotation Expiry Reminders",
        ),
        (
            "app.modules.billing.tasks.dunning_process:run_dunning_process_job",
            settings.DUNNING_PROCESS_INTERVAL_MINUTES,
            "dunning_process_job",
            "Dunning/Reminder Processing",
        ),
        (
            "app.modules.billing.tasks.escalation_to_collections:run_escalation_to_collections_job",
            settings.ESCALATION_TO_COLLECTIONS_INTERVAL_MINUTES,
            "escalation_to_collections_job",
            "Dunning-to-Collections Escalation",
        ),
        (
            "app.modules.billing.tasks.promise_to_pay_check:run_promise_to_pay_check_job",
            settings.PROMISE_TO_PAY_CHECK_INTERVAL_MINUTES,
            "promise_to_pay_check_job",
            "Promise-to-Pay Status Check",
        ),
        (
            "app.modules.commercial.tasks.dunning_process:run_commercial_dunning_job",
            settings.COMMERCIAL_DUNNING_INTERVAL_MINUTES,
            "commercial_dunning_job",
            "Commercial (Plane-1) Failed-Payment Dunning",
        ),
        (
            "app.modules.commercial.tasks.recurring_invoice:run_commercial_recurring_invoice_job",
            settings.COMMERCIAL_RECURRING_INVOICING_INTERVAL_MINUTES,
            "commercial_recurring_invoice_job",
            "Commercial (Plane-1) Recurring Invoice Generation",
        ),
        (
            "app.modules.commercial.tasks.renewal_reminder:run_commercial_renewal_reminder_job",
            getattr(settings, "COMMERCIAL_RENEWAL_REMINDER_INTERVAL_MINUTES", 1440),
            "commercial_renewal_reminder_job",
            "Commercial (Plane-1) Renewal Reminder & Auto-Charge",
        ),
        (
            "app.modules.commercial.tasks.trial_expiry:run_commercial_trial_expiry_job",
            settings.COMMERCIAL_TRIAL_EXPIRY_CHECK_INTERVAL_MINUTES,
            "commercial_trial_expiry_job",
            "Commercial (Plane-1) Free-Trial Expiry Sweep",
        ),
        (
            "app.modules.commercial.tasks.recovery_window_expiry:run_commercial_recovery_window_expiry_job",
            settings.COMMERCIAL_RECOVERY_WINDOW_CHECK_INTERVAL_MINUTES,
            "commercial_recovery_window_expiry_job",
            "Commercial (Plane-1) Trial Recovery-Window Expiry Sweep",
        ),
        (
            "app.modules.commercial.tasks.apply_scheduled_change:run_scheduled_plan_change_job",
            settings.SCHEDULED_PLAN_CHANGE_CHECK_INTERVAL_MINUTES,
            "scheduled_plan_change_job",
            "Commercial (Plane-1) Scheduled Plan-Change Apply Sweep",
        ),
        (
            "app.modules.super_admin.tasks.financial_consistency:run_financial_consistency_job",
            settings.FINANCIAL_CONSISTENCY_INTERVAL_MINUTES,
            "financial_consistency_job",
            "Financial Integrity Check",
        ),
        (
            # ZB-TAX-ARCH-001 Phase 8 PR 5: official source change detection and review cadence.
            "app.modules.tax.source_monitor_service:run_tax_source_monitor_job",
            getattr(settings, "TAX_SOURCE_MONITOR_INTERVAL_MINUTES", 60),
            "tax_source_monitor_job",
            "Tax Source Monitoring",
        ),
        (
            # ZB-TAX-ARCH-001 Phase 8 PR 4: retroactive change analysis (batched, resumable).
            "app.modules.tax.retro_service:run_tax_retro_analysis_job",
            getattr(settings, "TAX_RETRO_ANALYSIS_INTERVAL_MINUTES", 5),
            "tax_retro_analysis_job",
            "Tax Retroactive Analysis",
        ),
        (
            # ZB-TAX-ARCH-001 Phase 8 PR 2: scheduled rule-pack / availability activation.
            "app.modules.tax.activation:run_tax_activation_job",
            getattr(settings, "TAX_ACTIVATION_INTERVAL_MINUTES", 1),
            "tax_activation_job",
            "Tax Scheduled Activation",
        ),
        (
            # ZB-TAX-ARCH-001 Phase 7 PR 3: daily anomaly checks on issued invoices.
            "app.modules.tax.anomaly_service:run_tax_anomaly_job",
            getattr(settings, "TAX_ANOMALY_INTERVAL_MINUTES", 1440),
            "tax_anomaly_job",
            "Tax Anomaly Checks",
        ),
        (
            # ZB-TAX-ARCH-001 Phase 7 PR 1: shadow compare of issued legacy invoices.
            "app.modules.tax.shadow_service:run_tax_shadow_job",
            getattr(settings, "TAX_SHADOW_INTERVAL_MINUTES", 15),
            "tax_shadow_job",
            "Tax Shadow Compare",
        ),
        (
            # ZB-TAX-ARCH-001 Phase 6 PR 2: aggregate tax metrics -> Attention Engine.
            "app.modules.tax.monitoring:run_tax_monitoring_job",
            getattr(settings, "TAX_MONITORING_INTERVAL_MINUTES", 5),
            "tax_monitoring_job",
            "Tax Monitoring and Alerts",
        ),
        (
            "app.modules.super_admin.tasks.reconciliation:run_reconciliation_job",
            settings.RECONCILIATION_INTERVAL_MINUTES,
            "reconciliation_job",
            "Ledger Reconciliation (REC-01)",
        ),
        (
            "app.modules.billing.tasks.invoice_reminder:run_invoice_reminder_job",
            settings.INVOICE_REMINDER_INTERVAL_MINUTES,
            "invoice_reminder_job",
            "Invoice Pre-Due Reminder (ZB-INV-011)",
        ),
        (
            "app.modules.commercial.tasks.trial_warning:run_commercial_trial_warning_job",
            settings.COMMERCIAL_TRIAL_WARNING_INTERVAL_MINUTES,
            "commercial_trial_warning_job",
            "Commercial Trial Ending Warning (ZB-COM-003)",
        ),
        (
            "app.services.email_foundation.recovery:run_email_queue_recovery_job",
            settings.EMAIL_QUEUE_RECOVERY_INTERVAL_MINUTES,
            "email_queue_recovery_job",
            "Email Outbox Crash-Recovery Sweep (B1)",
        ),
        (
            "app.services.email_foundation.health_task:run_email_smtp_health_job",
            settings.EMAIL_SMTP_HEALTH_INTERVAL_MINUTES,
            "email_smtp_health_job",
            "Email SMTP Delivery Health Check (A3)",
        ),
        (
            "app.modules.super_admin.tasks.attention_maintenance:run_attention_maintenance_job",
            1,
            "attention_maintenance_job",
            "Attention Suppression Expiry Sweep",
        ),
        (
            "app.modules.super_admin.tasks.support_access_expiry:run_support_access_expiry_job",
            1,
            "support_access_expiry_job",
            "Support Access Expiry Sweep",
        ),
        (
            "app.modules.tax.pilot_service:run_tax_pilot_reconciliation_job",
            1440,
            "tax_pilot_reconciliation_job",
            "Pilot Reconciliation, UK and AU (off unless a scope has pilot tenants)",
        ),
        (
            "app.modules.tax.tasks:run_tax_review_sweep_job",
            settings.TAX_REVIEW_SWEEP_INTERVAL_MINUTES,
            "tax_review_sweep_job",
            "Tax Evidence Expiry Review (ZB-TAX-ARCH-001 T14)",
        ),
        (
            "app.modules.super_admin.tasks.security_detection:run_security_detection_job",
            5,
            "security_detection_job",
            "Security & Anomaly Detection (AUD-03, GOV-08)",
        ),
        (
            "app.modules.tax.ops_baseline:run_ops_baseline_job",
            60,
            "ops_baseline_job",
            "Operations Baseline Recorder and Alerts (off unless the Rollout controls flag is on)",
        ),
        (
            "app.modules.notifications.tasks:run_notification_retention_job",
            24 * 60,
            "notification_retention_job",
            "In-App Notification Retention Cleanup",
        ),
    ]


def get_job_interval_minutes(job_id: str) -> Optional[int]:
    for _func_ref, interval_minutes, jid, _name in get_job_definitions():
        if jid == job_id:
            return interval_minutes
    return None


def run_job_now(job_name: str) -> bool:
    """Manually queue one immediate, tracked execution of a registered job
    (sidebar-audit followup: real backing for the "Processing Failures &
    Reprocessing" retry action, which previously had none). Reuses
    _tracked_job_runner via a one-off 'date' trigger on the same
    scheduler/executor as the periodic jobs, so a manual retry writes an
    identical JobRunLog / Attention-Engine trail to a scheduled run — there
    is no second execution path to keep in sync with this one.

    Returns False (and does nothing) if the scheduler isn't running in this
    environment or job_name doesn't match a registered job; the caller is
    responsible for turning that into an HTTP error.
    """
    if _scheduler is None:
        return False
    definition = next((d for d in get_job_definitions() if d[2] == job_name), None)
    if definition is None:
        return False
    func_ref, _interval_minutes, job_id, display_name = definition
    run_at = utc_now_naive()
    _scheduler.add_job(
        func=_tracked_job_runner,
        args=[func_ref, job_id, display_name],
        trigger="date",
        run_date=run_at,
        id=f"{job_id}_manual_retry_{run_at.strftime('%Y%m%d%H%M%S%f')}",
        name=f"{display_name} (manual retry)",
    )
    return True


def first_run(index: int, interval_minutes: int, delay_seconds: int, now: datetime) -> datetime:
    """When a job runs first after a start: one interval later as before, but not before the delay, and 5 seconds after the job
    listed before it, so that jobs with the same interval never all start in the same second (item 384)."""
    interval = interval_minutes * 60
    return now + timedelta(seconds=max(interval, delay_seconds) + (index * 5) % min(interval, 300))


def _register_billing_jobs(scheduler: BackgroundScheduler) -> None:
    """Register every recurring billing job.

    Each entry is registered in its own try/except: a bad string reference in
    one job must not prevent the other jobs from being registered.
    """
    from app.config import settings

    now, delay = datetime.now(timezone.utc), int(settings.SCHEDULER_START_DELAY_SECONDS)
    for index, (func_ref, interval_minutes, job_id, name) in enumerate(get_job_definitions()):
        try:
            scheduler.add_job(
                func=_tracked_job_runner,
                args=[func_ref, job_id, name],
                trigger="interval",
                minutes=interval_minutes,
                start_date=first_run(index, interval_minutes, delay, now),
                id=job_id,
                name=name,
                replace_existing=True,
            )
            logger.info("Registered %s (every %d minutes)", name, interval_minutes)
        except Exception as exc:
            logger.error("Failed to register scheduler job %s (%s): %s", job_id, func_ref, exc, exc_info=True)
