"""
Email service for the standalone Billing Platform.

Templates are stored in app/email_templates/ as HTML files. SMTP settings
come from the platform's own .env (SMTP_*), with an optional override stored
in PlatformSetting (category == "email"). The SMTP password is read only
from the environment, never from the DB.

Branding (company name, legal entity, address, logo) resolves from the
org's own BillingConfiguration when available, falling back to the
standalone platform's Organization table — never the old platform's hr/HR
modules.
"""

import base64
import html as _html
import json
import logging
import os
import re
import smtplib
import ssl
import time
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

import certifi

logger = logging.getLogger("zoiko_billing")

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "email_templates")

_IF_BLOCK_RE = re.compile(r"\{\{#if (\w+)\}\}(.*?)\{\{/if\}\}", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")


def _load_template(name: str) -> str:
    path = os.path.join(TEMPLATE_DIR, name)
    if not os.path.exists(path):
        logger.warning(f"Email template not found: {path}")
        return ""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _render_template(template: str, context: dict) -> str:
    def _eval_if(match):
        key, inner = match.group(1), match.group(2)
        return inner if context.get(key) else ""

    result = _IF_BLOCK_RE.sub(_eval_if, template)
    for key, value in context.items():
        if value is None:
            value = ""
        result = result.replace("{{" + key + "}}", str(value))
    return result


def _html_to_text(html: str) -> str:
    """The plain-text copy. A cell ends with a space, so a label never runs into its value ("Tax233.82 Invoice total1,532.82" reads as
    if each amount belonged to the next row, item 364); style rules and Outlook-only blocks are left out."""
    text = re.sub(r"(?s)<!--.*?-->", "", html)
    text = re.sub(r"(?is)<(style|title|script)\b.*?</\1>", "", text)
    text = re.sub(r"(?i)</t[dh]>", " ", text)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>|</li>", "\n", text)
    text = _html.unescape(_TAG_RE.sub("", text))
    text = re.sub("[\u200b\u200c\ufeff]", "", text).replace("\xa0", " ").replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n[ \t]*", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _get_smtp_settings(db=None) -> dict:
    from app.config import settings as _settings
    defaults = {
        "host": _settings.SMTP_HOST,
        "port": _settings.SMTP_PORT,
        "username": _settings.SMTP_USERNAME,
        "password": _settings.SMTP_PASSWORD,
        "from_email": _settings.SMTP_FROM_EMAIL,
        "use_tls": _settings.SMTP_USE_TLS,
    }
    try:
        from app.modules.super_admin.models import PlatformSetting

        own_session = False
        if db is None:
            from app.database import email_session as SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            # Savepoint-guarded for the same reason as _get_org_branding: a
            # broken query (unapplied migration, deadlock, transient blip)
            # must not abort the caller's wider transaction and make the
            # audit-log insert fail with "current transaction is aborted".
            with db.begin_nested():
                rows = db.query(PlatformSetting).filter(PlatformSetting.category == "email").all()
                mapping = {s.key: s.value for s in rows if s.value}
            return {
                "host": mapping.get("smtp_host", defaults["host"]),
                "port": mapping.get("smtp_port", defaults["port"]),
                "username": mapping.get("smtp_username", defaults["username"]),
                "password": defaults["password"],
                "from_email": mapping.get("smtp_from_email", defaults["from_email"]),
                "use_tls": mapping.get("smtp_use_tls", defaults["use_tls"]),
            }
        finally:
            if own_session:
                db.close()
    except Exception as e:
        logger.warning(f"[email] Could not load SMTP settings from DB, using defaults: {e}")
        return defaults


# Hosted product logo, served from the frontend's public/ directory so that every
# tenant gets a real, branded image even when they have not uploaded their own.
# An empty logo_url would render <img src=""> in every template, which most mail
# clients show as a broken-image placeholder. Tenants can still override this
# with their own uploaded logo via BillingConfiguration.

def _default_logo_url() -> str:
    """Hosted product logo, served from the frontend's public/ directory so that
    every tenant gets a real, branded image even when they have not uploaded one.

    An empty logo_url would render as <img src=""> in every template, which most
    mail clients show as a broken-image placeholder. Tenants can still override
    this with their own uploaded logo via BillingConfiguration.

    Resolved lazily (not at import time) to match the deferred ``app.config``
    import convention used throughout this module and to avoid a circular
    import at module load.
    """
    from app.config import settings as _settings

    return f"{_settings.FRONTEND_URL.rstrip('/')}/zoiko-billing-logo.png"


def _branding_defaults() -> dict:
    return {
        "company_name": "Zoiko Billing",
        "support_email": "",
        "reply_to_email": "",
        "website": "",
        "logo_url": _default_logo_url(),
        "own_logo_url": "",                                # the seller's own logo; none = its name is the heading (item 137)
        "invoice_footer": "",
        "legal_entity": "",
        "billing_address": "",
        "billing_phone": "",
    }


_BRANDING_DEFAULTS = _branding_defaults()


def branding_of(config, company_name: str) -> dict:
    """What the emails of a customer document say about its seller, from Billing Settings (today's, or those saved with an issued document)."""
    company_name = (company_name or "").strip() or _BRANDING_DEFAULTS["company_name"]
    reg_parts = []
    for label, value in (
        ("business registration", config.business_registration_number),
        ("GST", config.gst_number),
        ("VAT", config.vat_number),
        ("PAN", config.pan_number),
        ("TIN", config.tin_number),
    ):
        if value:
            reg_parts.append(f"{label} no. {value}")
    legal_entity = company_name
    if reg_parts:
        legal_entity = f"{company_name} — {', '.join(reg_parts)}"

    from app.modules.billing.services.printed_address import one_line

    logo = config.logo_url
    return {
        "company_name": company_name,
        "support_email": getattr(config, "support_email", None) or config.billing_email or "",
        "reply_to_email": config.billing_email or getattr(config, "support_email", None) or "",       # item 367
        "website": config.website or "",
        "logo_url": logo or _default_logo_url(),
        "own_logo_url": logo or "",
        "invoice_footer": config.invoice_footer or "",
        "legal_entity": legal_entity,
        "billing_address": one_line(config.address_line1, config.address_line2, config.city, config.state, config.postal_code, config.country),
        "billing_phone": config.billing_phone or "",
    }


def _get_org_branding(organization_id=None, db=None) -> dict:
    """Prefer the org's own BillingConfiguration (logo, invoice footer, tax
    registration numbers); fall back to the plain Organization record."""
    if not organization_id:
        return dict(_BRANDING_DEFAULTS)
    try:
        from app.modules.billing.services.settings_service import BillingConfigurationService

        own_session = False
        if db is None:
            from app.database import email_session as SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            # Savepoint-guarded: a single broken or temporarily-failing query
            # here (schema drift from an unapplied migration, a deadlock, a
            # transient connection blip) must not poison the caller's wider
            # transaction. Without the savepoint, Postgres aborts the whole
            # transaction on the first bad statement, so every later query in
            # the send path — the SMTP-settings read AND the audit-log insert —
            # fails with "current transaction is aborted" and the email is
            # reported as "could not be delivered" even though SMTP is fine.
            with db.begin_nested():
                config = BillingConfigurationService(db).get_configuration(organization_id)
                from app.modules.tax.company_name import real

                company_name = real(config.company_name)               # "NA" or "Test" is not a name (item 366)
                if not company_name:
                    from app.modules.organizations.models import Organization
                    org = db.query(Organization).filter(Organization.id == organization_id).first()
                    company_name = (real(org.organization_name) or real(org.display_name) or org.organization_name or "") if org else ""
                return branding_of(config, company_name)
        finally:
            if own_session:
                db.close()
    except Exception as e:
        logger.warning(f"[email] Could not load org branding for organization_id={organization_id}: {e}")
        return dict(_BRANDING_DEFAULTS)


# ── Platform branding ───────────────────────────────────────────────────────
# Every mail Zoiko Billing sends to a tenant, a tenant user, a prospect or Zoiko staff about their Zoiko account (security,
# trial, plan, Zoiko subscription billing, lifecycle, ops alerts ...) and every mail with no organisation is sent AS Zoiko
# Billing: sender name "Zoiko Billing", the platform reply-to, the Zoiko logo. Only mail a tenant sends to its OWN customers
# (invoices, receipts, quotes, dunning, statements, contracts) keeps the organisation's branding
# (email_foundation.audience.tenant_branded).
PLATFORM_SENDER_NAME = "Zoiko Billing"
_PLATFORM_BRANDING_KEY = "_platform_branding"          # carried in the send context so the outbox/recovery path keeps it


def _platform_reply_to(db=None) -> str:
    """Platform support address: PlatformSetting (category "email", key support_email / reply_to_email), else the env
    default PLATFORM_SUPPORT_EMAIL, else none (no Reply-To header)."""
    from app.config import settings as _settings

    value = ""
    try:
        from app.modules.super_admin.models import PlatformSetting

        own_session = False
        if db is None:
            from app.database import email_session as SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            with db.begin_nested():
                rows = db.query(PlatformSetting).filter(PlatformSetting.category == "email").all()
                mapping = {r.key: r.value for r in rows if r.value}
            value = (mapping.get("support_email") or mapping.get("reply_to_email") or "").strip()
        finally:
            if own_session:
                db.close()
    except Exception as exc:                                        # noqa: BLE001 - fall back to the env default
        logger.warning("[email] Could not read the platform support address, using the default: %s", type(exc).__name__)
    return value or (getattr(_settings, "PLATFORM_SUPPORT_EMAIL", "") or "").strip()


def uses_platform_branding(template_id=None, organization_id=None, context=None) -> bool:
    """True when this mail must carry Zoiko Billing branding, whoever the recipient belongs to."""
    if organization_id in (None, 0):
        return True
    if context and _PLATFORM_BRANDING_KEY in context:
        # An explicit decision: the notification pipeline decides for the real template behind its ZB-GEN-000 carrier, and
        # Zoiko's own invoice / quote mail sets it to True.
        return bool(context[_PLATFORM_BRANDING_KEY])
    if not template_id or not str(template_id).startswith("ZB-") or template_id == "ZB-GEN-000":
        # A legacy mail with no catalogue template (e.g. "customer responded to your quote" to a tenant's own users) is
        # Zoiko Billing writing to the tenant: platform branding.
        return True
    from app.services.email_foundation.audience import tenant_branded

    return not tenant_branded(template_id)


def _platform_branding(db=None) -> dict:
    branding = dict(_BRANDING_DEFAULTS)
    branding["company_name"] = PLATFORM_SENDER_NAME
    branding["support_email"] = _platform_reply_to(db)
    return branding


def _merge_context(branding: dict, context: dict, is_platform: bool) -> dict:
    """branding < context, except that a platform mail's name, reply-to and logo can never be overridden by the caller's
    context (some callers pass an empty support_email)."""
    merged = {**branding, **context}
    if is_platform:
        for key in ("company_name", "support_email", "logo_url", "own_logo_url"):
            merged[key] = branding.get(key, "")
    # Item 369: the footer names the company once. The line with its numbers starts with the name already.
    name, legal = str(merged.get("company_name") or ""), str(merged.get("legal_entity") or "")
    merged["footer_company"] = "" if legal == name or legal.startswith(f"{name} — ") else name
    merged["footer_dot"] = "1" if merged.get("support_email") and merged.get("website") else ""
    return merged


def _branding_for(template_id, organization_id, context, db=None) -> tuple:
    """(branding dict, is_platform). The ONE place that decides whose name and reply-to a mail carries."""
    if uses_platform_branding(template_id, organization_id, context):
        return _platform_branding(db), True
    return _get_org_branding(organization_id, db=db), False


def _organization_display_name(organization_id=None, db=None) -> str:
    """The organisation's own name for notices about a user (role or status changed). No organisation (a Zoiko staff
    account) = "Zoiko Billing"."""
    if not organization_id:
        return PLATFORM_SENDER_NAME
    try:
        from app.modules.organizations.models import Organization

        own_session = False
        if db is None:
            from app.database import email_session as SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            with db.begin_nested():
                org = db.query(Organization).filter(Organization.id == organization_id).first()
                name = ((org.organization_name or org.display_name or "") if org else "").strip()
        finally:
            if own_session:
                db.close()
        return name or "your organization"
    except Exception as exc:                                            # noqa: BLE001
        logger.warning("[email] Could not read the organisation name: %s", type(exc).__name__)
        return "your organization"


def _template_switched_off(db, template_id: str) -> bool:
    """The per-template switch (NotificationTemplateState) also governs mail sent straight through send_approval_email.
    No row = the template's default (on, except DEFAULT_OFF_TEMPLATES). ZB-GEN-000 is the notification pipeline's carrier, which checks the real template id itself."""
    if not template_id or template_id == "ZB-GEN-000":
        return False
    try:
        from app.modules.notifications.template_state_service import NotificationTemplateStateService

        with db.begin_nested():
            return not NotificationTemplateStateService(db).is_enabled(template_id)
    except Exception as exc:                                            # noqa: BLE001 - unreadable switch: treat as on
        logger.warning("[email] Could not read the switch for %s: %s", template_id, type(exc).__name__)
        return False


TEMPLATE_NAME_TO_ID = {
    "invoice_sent.html": "ZB-INV-006",
    "vat_invoice_sent.html": "ZB-INV-006",
    "platform_invoice_sent.html": "ZB-INV-006",
    "past_due_notice.html": "ZB-INV-013",
    "credit_note_issued.html": "ZB-INV-018",
    "debit_note_issued.html": "ZB-INV-019",
    "quote_sent.html": "ZB-CHG-006",
    "payment_received.html": "ZB-PAY-002",
    "refund_processed.html": "ZB-PAY-013",
    "subscription_renewed.html": "ZB-SUB-005",
    "renewal_reminder.html": "ZB-COM-016",
    "dunning_reminder.html": "ZB-COL-001",
    "write_off_executed.html": "ZB-COL-011",
    "org_created.html": "ZB-ORG-001",
    "product_welcome.html": "ZB-ONB-001",
    "org_admin_invite.html": "ZB-ORG-002",
    "org_admin_password_reset.html": "ZB-SEC-003",
    "registration_received.html": "ZB-ORG-002",
    "platform_quote_sent.html": "ZB-CHG-006",
    "contract_activated.html": "ZB-CON-001",
    "contract_renewed.html": "ZB-CON-002",
}


# ── B5: attachment MIME subtype ─────────────────────────────────────────────
# Previously hardcoded to "pdf" regardless of what was actually attached.
# Small, explicit map -- every current caller in this codebase only ever
# attaches PDFs, but a generic fallback keeps a future non-PDF attachment
# from being silently mislabeled as one.
_ATTACHMENT_SUBTYPE_MAP = {
    "pdf": "pdf",
    "csv": "csv",
    "png": "png",
    "jpg": "jpeg",
    "jpeg": "jpeg",
}


def _infer_attachment_subtype(filename: str) -> str:
    ext = (filename or "").rsplit(".", 1)[-1].lower() if filename and "." in filename else ""
    return _ATTACHMENT_SUBTYPE_MAP.get(ext, "octet-stream")


def _build_attachment_part(filename: str, data: bytes) -> MIMEApplication:
    part = MIMEApplication(data, _subtype=_infer_attachment_subtype(filename))
    part.add_header("Content-Disposition", "attachment", filename=filename)
    return part


def _build_email_message(subject, header_from, sender_name, to_email, reply_to, body, attachments=None) -> MIMEMultipart:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{sender_name} <{header_from}>"
    msg["To"] = to_email
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.attach(MIMEText(_html_to_text(body), "plain", "utf-8"))
    msg.attach(MIMEText(body, "html", "utf-8"))
    if attachments:
        for filename, data in attachments:
            msg.attach(_build_attachment_part(filename, data))
    return msg


# ── B2: bounded retry with short exponential backoff for transient SMTP
# failures only. Permanent failures (bad recipient, bad auth, 5xx) fail
# immediately -- retrying those can't ever succeed and only delays the
# FAILED audit log / outbox update a caller or the recovery sweep needs.
_RETRY_BACKOFF_SECONDS = (1, 2)  # waited before the 2nd and 3rd attempt
_MAX_SMTP_ATTEMPTS = len(_RETRY_BACKOFF_SECONDS) + 1  # 3 attempts total

_PERMANENT_SMTP_EXCEPTIONS = (
    smtplib.SMTPRecipientsRefused,
    smtplib.SMTPAuthenticationError,
    smtplib.SMTPSenderRefused,
)
_TRANSIENT_SMTP_EXCEPTIONS = (
    smtplib.SMTPConnectError,
    smtplib.SMTPServerDisconnected,
)


def _classify_smtp_exception(exc: Exception) -> str:
    """Returns "transient" (worth retrying) or "permanent" (fail immediately)."""
    # Checked before the generic SMTPResponseException branch below since
    # SMTPAuthenticationError/SMTPSenderRefused ARE SMTPResponseException
    # subclasses -- being explicit here matches B2's classification exactly
    # rather than relying on incidentally carrying a 5xx code.
    if isinstance(exc, _PERMANENT_SMTP_EXCEPTIONS):
        return "permanent"
    # A provider sending limit lasts until its reset: re-sending seconds later only spends more of the quota, so it
    # fails once (and is logged as "sending limit reached"). Other temporary errors keep their retries below.
    if isinstance(exc, smtplib.SMTPException) and is_sending_limit_error(exc):
        return "permanent"
    # SMTPConnectError is also an SMTPResponseException subclass but must
    # always be treated as transient regardless of the code it carries.
    if isinstance(exc, _TRANSIENT_SMTP_EXCEPTIONS):
        return "transient"
    if isinstance(exc, smtplib.SMTPResponseException):
        code = getattr(exc, "smtp_code", None)
        if isinstance(code, int) and 400 <= code < 500:
            return "transient"
        return "permanent"
    if isinstance(exc, (TimeoutError, ConnectionError, OSError)):
        return "transient"
    return "permanent"


_EMAIL_IN_TEXT = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_AUDIT_TEMPLATE_KEY = "_audit_template_id"      # the real template behind the notification pipeline's ZB-GEN-000 carrier


def normalize_recipient(email) -> str:
    """Recipient addresses are sent and compared trimmed and lower-cased (a stray space or capital in a stored address
    must never change where a mail goes or how it is de-duplicated)."""
    return (email or "").strip().lower()


def _smtp_text(value) -> str:
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = " ".join(str(value or "").split())
    return _EMAIL_IN_TEXT.sub("<address>", text)[:200]


# The provider's own sending limit (per-account daily / hourly quota), e.g. Gmail "550 5.4.5 Daily user sending limit
# exceeded", "exceeded its 24-hour sending limit", Microsoft "SubmissionQuotaExceeded", "4.7.0 ... rate limit".
_SENDING_LIMIT_TEXT = re.compile(
    r"sending limit|sending quota|send(?:ing)? rate|message (?:rate|limit)|daily (?:user )?(?:sending )?limit"
    r"|submission ?quota|submissionquotaexceeded|rate limit|rate-limit|ratelimit|too many messages"
    r"|exceeded (?:its |the |your )?(?:\d+-hour |daily |hourly )(?:sending |message )?(?:limit|quota)"
    r"|\b[45]\.4\.5\b",
    re.IGNORECASE,
)
_SENDING_LIMIT_PREFIX = "sending limit reached"


def _smtp_reply_parts(exc: Exception):
    """(code, full server message) of an SMTP error, before masking or cutting."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        refused = list((exc.recipients or {}).values())
        code, message = refused[0] if refused else (None, b"")
    elif isinstance(exc, smtplib.SMTPResponseException):
        code, message = exc.smtp_code, exc.smtp_error
    else:
        code, message = None, str(exc)
    if isinstance(message, bytes):
        message = message.decode("utf-8", "replace")
    return code, " ".join(str(message or "").split())


def is_sending_limit_error(exc: Exception) -> bool:
    """True when the server says OUR account hit its sending limit/quota (not a bad recipient, not a full mailbox)."""
    _code, message = _smtp_reply_parts(exc)
    return bool(message) and bool(_SENDING_LIMIT_TEXT.search(message))


def describe_smtp_error(exc: Exception) -> str:
    """The SMTP stage, reply code and the server's short message, so the delivery page can tell "sender refused" from
    "recipient refused" from "message refused". Addresses are masked and the text is cut to 200 characters; the SMTP
    password never appears in a server reply or here."""
    if is_sending_limit_error(exc):
        code, message = _smtp_reply_parts(exc)
        return f"{_SENDING_LIMIT_PREFIX}: SMTP {code} {_smtp_text(message)}".strip()
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        refused = list((exc.recipients or {}).values())
        code, message = refused[0] if refused else (None, b"")
        return f"recipient refused: SMTP {code} {_smtp_text(message)}".strip()
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return f"sender refused: SMTP {exc.smtp_code} {_smtp_text(exc.smtp_error)}".strip()
    if isinstance(exc, smtplib.SMTPDataError):
        return f"message refused: SMTP {exc.smtp_code} {_smtp_text(exc.smtp_error)}".strip()
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return f"login refused: SMTP {exc.smtp_code} {_smtp_text(exc.smtp_error)}".strip()
    if isinstance(exc, smtplib.SMTPResponseException):
        return f"SMTP {exc.smtp_code} {_smtp_text(exc.smtp_error)}".strip()
    return f"{type(exc).__name__}: {_smtp_text(exc)}"


def _send_with_retry(smtp: dict, msg, envelope_from: str, recipient: str, smtp_connection=None, template_name: str = "") -> None:
    """Sends `msg` via SMTP. Raises the final exception if every attempt is
    exhausted (or immediately, for a permanent failure -- never retried).

    If `smtp_connection` is given (an already-open, authenticated smtplib
    connection -- see open_bulk_smtp_connection, B4), it is reused directly
    and NEVER closed here: the batch caller that opened it owns its
    lifecycle. Only one extra attempt is made on a shared connection (never a
    fresh reconnect out from under a batch caller's loop)."""
    if smtp_connection is not None:
        last_exc = None
        for attempt in range(1, 3):
            try:
                smtp_connection.sendmail(envelope_from, recipient, msg.as_string())
                return
            except Exception as exc:
                last_exc = exc
                category = _classify_smtp_exception(exc)
                logger.warning(
                    "[email] Bulk SMTP send attempt %d/2 to %s (template=%s) failed (%s): %s",
                    attempt, recipient, template_name, category, exc,
                )
                if category == "permanent" or attempt >= 2:
                    raise
                time.sleep(_RETRY_BACKOFF_SECONDS[0])
        raise last_exc

    port = int(smtp["port"])
    use_tls = str(smtp.get("use_tls", "true")).strip().lower() in ("1", "true", "yes")
    context_ssl = ssl.create_default_context(cafile=certifi.where())

    last_exc = None
    for attempt in range(1, _MAX_SMTP_ATTEMPTS + 1):
        if attempt > 1:
            time.sleep(_RETRY_BACKOFF_SECONDS[attempt - 2])
        try:
            if use_tls and port != 465:
                with _open_smtp(smtp["host"], port) as server:
                    server.starttls(context=context_ssl)
                    if smtp["username"] and smtp["password"]:
                        server.login(smtp["username"], smtp["password"])
                    server.sendmail(envelope_from, recipient, msg.as_string())
            else:
                with _open_smtp(smtp["host"], port, ssl_context=context_ssl) as server:
                    if smtp["username"] and smtp["password"]:
                        server.login(smtp["username"], smtp["password"])
                    server.sendmail(envelope_from, recipient, msg.as_string())
            return
        except Exception as exc:
            last_exc = exc
            category = _classify_smtp_exception(exc)
            logger.warning(
                "[email] SMTP send attempt %d/%d to %s (template=%s) failed (%s): %s",
                attempt, _MAX_SMTP_ATTEMPTS, recipient, template_name, category, exc,
            )
            if category == "permanent" or attempt >= _MAX_SMTP_ATTEMPTS:
                raise
    raise last_exc


# Reaching the mail server (TCP connect and its greeting) gets a SHORT timeout, so an unreachable or silent server fails
# within seconds instead of holding the caller for 30 s per attempt. Every later step (STARTTLS, login, the message itself)
# keeps the 30 s it had before, so a slow but working server behaves exactly as it did.
SMTP_CONNECT_TIMEOUT_SECONDS = 10
SMTP_IO_TIMEOUT_SECONDS = 30


def _open_smtp(host, port, *, ssl_context=None):
    """smtplib.SMTP (or SMTP_SSL when ssl_context is given) with the short connect timeout above."""
    if ssl_context is not None:
        server = smtplib.SMTP_SSL(host, port, context=ssl_context, timeout=SMTP_CONNECT_TIMEOUT_SECONDS)
    else:
        server = smtplib.SMTP(host, port, timeout=SMTP_CONNECT_TIMEOUT_SECONDS)
    server.timeout = SMTP_IO_TIMEOUT_SECONDS
    sock = getattr(server, "sock", None)
    if sock is not None:
        sock.settimeout(SMTP_IO_TIMEOUT_SECONDS)
    return server


# ── B4: SMTP connection reuse for bulk sends ────────────────────────────────
@contextmanager
def open_bulk_smtp_connection(db=None):
    """Opens and authenticates ONE SMTP connection for reuse across many
    sends in a single batch operation (B4) -- e.g. a dunning sweep emailing
    dozens of overdue customers in one job run. Genuine one-off sends
    (send_approval_email's default path) never use this: each of those still
    opens/handshakes/closes its own connection exactly as before -- this is
    opt-in, passed as smtp_connection= to send_approval_email / send_*_email
    wrapper calls, never forced onto every call.

    Yields the live smtplib connection (already started-tls'd/authenticated)
    on success, or None if the connection could not be opened/authenticated
    -- callers should treat None as "fall back to a normal per-message
    connection for this batch" rather than aborting the whole batch. Closes
    the connection exactly once, on exit.
    """
    smtp = _get_smtp_settings(db=db)
    server = None
    try:
        port = int(smtp["port"])
        use_tls = str(smtp.get("use_tls", "true")).strip().lower() in ("1", "true", "yes")
        context_ssl = ssl.create_default_context(cafile=certifi.where())
        if use_tls and port != 465:
            server = _open_smtp(smtp["host"], port)
            server.starttls(context=context_ssl)
        else:
            server = _open_smtp(smtp["host"], port, ssl_context=context_ssl)
        if smtp["username"] and smtp["password"]:
            server.login(smtp["username"], smtp["password"])
        yield server
    except Exception as exc:
        logger.warning(f"[email] Could not open bulk SMTP connection (falling back to per-message connections): {exc}")
        yield None
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                try:
                    server.close()
                except Exception:
                    pass


class BulkSmtpConnection:
    """Lazy, batch-scoped SMTP connection holder (B4) for loop callers.

    open_bulk_smtp_connection() is eager: merely entering it performs a
    connect + TLS + login handshake. Loop callers (the dunning sweeps) do a
    lot of filtering work before their first send and very often send
    nothing at all, so this holder defers the handshake until the FIRST
    send actually happens and only then reuses that one connection for the
    rest of the batch.

    Never raises and never blocks a send: if the connection can't be
    opened/authenticated it stays None and every send falls back to its own
    per-message connection, exactly as if B4 did not exist. A failed open is
    remembered for the life of the holder so a broken SMTP config costs one
    connect attempt per batch, not one per recipient.

    invalidate() drops a connection that failed mid-batch. An smtplib
    connection is not guaranteed reusable after a protocol-level error (the
    server may have closed it, or left it mid-transaction), so a caller
    whose send raised should call this -- otherwise one bad recipient
    poisons every later send in the same batch. The next get() transparently
    opens a fresh connection.

    Not thread-safe: one holder belongs to one batch running in one thread,
    which is how every current caller uses it (a smtplib connection is not
    safe to share across threads).
    """

    def __init__(self, db=None):
        self._db = db
        self._stack = None
        self._conn = None
        self._open_failed = False

    def get(self):
        """The batch connection, or None if unavailable (caller should then
        omit smtp_connection= and get normal per-message behavior)."""
        if self._conn is not None:
            return self._conn
        if self._open_failed:
            return None
        if self._stack is None:
            self._stack = ExitStack()
        try:
            # enter_context keeps ownership here: the connection is closed
            # exactly once, in close(), and never by an individual send.
            self._conn = self._stack.enter_context(open_bulk_smtp_connection(db=self._db))
        except Exception:
            logger.warning("[email] Bulk SMTP connection holder failed to open", exc_info=True)
            self._open_failed = True
            self._conn = None
        if self._conn is None:
            self._open_failed = True
        return self._conn

    def invalidate(self):
        """Discard the current connection after a failed send so the next
        get() reconnects instead of reusing a possibly-broken socket."""
        self._conn = None
        self._dispose_stack()

    def close(self):
        """Release the batch connection. Safe to call more than once."""
        self._conn = None
        self._dispose_stack()

    def _dispose_stack(self):
        stack, self._stack = self._stack, None
        if stack is None:
            return
        try:
            stack.close()
        except Exception:
            logger.warning("[email] Error closing bulk SMTP connection", exc_info=True)


# ── B1: durable outbox row, written BEFORE the async dispatch ──────────────
def _create_outbox_row(
    db, dedupe_key, recipient, organization_id, template_name, template_id,
    event_name, event_id, target_record_id, context, attachments=None,
    from_email_override=None, from_display_name_override=None,
) -> Optional[int]:
    """Writes a QUEUED EmailOutbox row. This call is synchronous/blocking and
    completes BEFORE submit_email_task() hands the send off to the
    background thread pool -- that ordering is the entire point of B1: if
    the process crashes at any point after this commit (including before the
    background thread ever runs), the recovery sweep
    (email_foundation/recovery.py) will still find this row and redeliver
    it, so a queued send is never silently lost.

    Stores the PRE-render context + template_name (not an already-rendered
    body) so a redelivery always reflects the current template/branding, not
    a stale render from whenever this row was queued.

    Returns None (and logs, but never raises) if the row could not be
    written -- a bug in outbox bookkeeping must never block the send itself,
    which still proceeds via submit_email_task exactly as before B1 existed.
    """
    from app.services.email_foundation import EmailOutbox

    try:
        attachments_payload = None
        if attachments:
            attachments_payload = [
                [filename, base64.b64encode(data).decode("ascii")]
                for filename, data in attachments
            ]
        row = EmailOutbox(
            dedupe_key=dedupe_key,
            recipient=recipient.strip().lower(),
            organization_id=organization_id,
            template_name=template_name,
            template_id=template_id,
            event_name=event_name,
            event_id=event_id,
            target_record_id=target_record_id,
            context_json=json.dumps(context or {}, default=str),
            attachments_json=json.dumps(attachments_payload) if attachments_payload else None,
            from_email_override=from_email_override,
            from_display_name_override=from_display_name_override,
            status="QUEUED",
            attempts=0,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id
    except Exception:
        logger.exception(f"[email] Failed to write outbox row for {recipient} | template={template_name}")
        try:
            db.rollback()
        except Exception:
            pass
        return None


def _deliver_smtp_standalone(
    email: str,
    template_name: str,
    context: dict,
    db,
    organization_id=None,
    template_id: str = None,
    tier=None,
    event_name: str = None,
    event_id: str = None,
    target_record_id: str = None,
    dedupe_key: str = None,
    attachments=None,
    from_email_override=None,
    from_display_name_override=None,
    template_body: str = None,
    outbox_id: int = None,
    smtp_connection=None,
) -> bool:
    """Core render + SMTP-send (with B2 retry) + audit-log + outbox-update
    logic. This is the ONE code path used by:
      - send_approval_email's own sync delivery,
      - send_approval_email's async (thread-pool) delivery, and
      - the startup/periodic recovery sweep redelivering a stuck QUEUED
        outbox row (email_foundation/recovery.py),
    so all three can never silently drift apart. Always re-renders the
    template from template_name + context rather than reusing a cached
    rendered body -- see _create_outbox_row's docstring for why.
    """
    from app.services.email_foundation import SendStatus, TemplateTier, CommunicationAuditLogger, get_template_definition

    context = context or {}
    email = normalize_recipient(email)
    eff_template_id = template_id or context.get("template_id") or TEMPLATE_NAME_TO_ID.get(template_name, "ZB-GEN-000")
    log_template_id = context.get(_AUDIT_TEMPLATE_KEY) or eff_template_id
    if tier is None:
        template_def = get_template_definition(eff_template_id)
        tier = template_def.tier if template_def else TemplateTier.T1
    eff_event_name = event_name or context.get("event_name") or f"email.{eff_template_id.lower()}"

    def _mark_outbox(status: str, error_message: str = None) -> None:
        if outbox_id is None:
            return
        try:
            from app.services.email_foundation import EmailOutbox
            row = db.query(EmailOutbox).filter(EmailOutbox.id == outbox_id).first()
            if row is not None:
                row.attempts = (row.attempts or 0) + 1
                row.status = status
                row.last_error = error_message
                db.commit()
        except Exception:
            logger.exception(f"[email] Failed to update outbox row {outbox_id} to {status}")
            try:
                db.rollback()
            except Exception:
                pass

    try:
        template = template_body if template_body is not None else _load_template(template_name)
        if not template:
            logger.warning(f"Cannot send email to {email}: template {template_name} not found")
            _mark_outbox(SendStatus.FAILED.value, "template not found")
            return False

        branding, is_platform = _branding_for(eff_template_id, organization_id, context, db=db)
        from app.config import settings as _settings
        full_context = _merge_context({**branding, "login_url": _settings.FRONTEND_URL.rstrip("/") + "/login"}, context, is_platform)
        body = _render_template(template, full_context)

        subject = context.get("subject", "Zoiko Billing — Notification")
        if "{{" in subject:
            subject = _render_template(subject, full_context)

        smtp = _get_smtp_settings(db=db)
        envelope_from = smtp["from_email"]
        header_from = from_email_override or envelope_from
        if is_platform:
            sender_name = PLATFORM_SENDER_NAME                    # never a tenant's name, never "... Security"
            reply_to = branding.get("support_email") or None
        else:
            sender_name = from_display_name_override or full_context.get("company_name") or PLATFORM_SENDER_NAME
            # an issuing company without an address of its own prints none; replies still reach the organization
            # (reply_to_email: a document that prints the address it was issued with is answered at today's, item 358)
            reply_to = full_context.get("reply_to_email") or full_context.get("support_email") or branding.get("support_email")

        msg = _build_email_message(subject, header_from, sender_name, email, reply_to, body, attachments)

        try:
            _send_with_retry(smtp, msg, envelope_from, email, smtp_connection=smtp_connection, template_name=template_name)
            logger.info(f"[email] Sent to {email} | template={template_name}")
            CommunicationAuditLogger.log_attempt(
                db=db,
                dedupe_key=dedupe_key,
                recipient=email,
                organization_id=organization_id,
                template_id=log_template_id,
                event_name=eff_event_name,
                event_id=event_id,
                target_record_id=target_record_id,
                tier=tier,
                status=SendStatus.SENT,
            )
            _mark_outbox(SendStatus.SENT.value)
            return True
        except Exception as e:
            reason = describe_smtp_error(e)
            logger.error(f"[email] Failed to send to {email} | template={template_name} | error={reason}")
            CommunicationAuditLogger.log_attempt(
                db=db,
                dedupe_key=dedupe_key,
                recipient=email,
                organization_id=organization_id,
                template_id=log_template_id,
                event_name=eff_event_name,
                event_id=event_id,
                target_record_id=target_record_id,
                tier=tier,
                status=SendStatus.FAILED,
                error_message=reason,
            )
            _mark_outbox(SendStatus.FAILED.value, reason)
            return False
    except Exception as outer_exc:
        logger.error(
            f"[email] Unexpected error delivering to {email} | template={template_name} | error={outer_exc}",
            exc_info=True,
        )
        _mark_outbox(SendStatus.FAILED.value, str(outer_exc))
        return False


def send_approval_email(
    email: str,
    template_name: str,
    context: dict,
    db=None,
    organization_id=None,
    attachments=None,
    from_email_override=None,
    from_display_name_override=None,
    template_body: str = None,
    event_name: str = None,
    event_id: str = None,
    target_record_id: str = None,
    async_send: bool = False,
    smtp_connection=None,
) -> bool:
    """Send an email via SMTP passing through the Email Foundation Infrastructure.

    Includes consent/suppression checks, tier enforcement (T0 restriction),
    variable contract validation, idempotency deduplication, supersession handling,
    audit logging, and optional async dispatch.
    """
    from app.services.email_foundation import (
        TemplateTier,
        SendStatus,
        get_template_definition,
        validate_tier_compliance,
        validate_variable_contract,
        ConsentSuppressionEngine,
        IdempotencySupersessionEngine,
        CommunicationAuditLogger,
        submit_email_task,
    )
    from app.database import email_session as SessionLocal

    email = normalize_recipient(email)
    from app.modules.auth.held_invites import undeliverable
    if undeliverable(email):                            # a held invitation (317) or a released account (293): nobody reads it
        return False
    template_id = context.get("template_id") or TEMPLATE_NAME_TO_ID.get(template_name, "ZB-GEN-000")
    log_template_id = context.get(_AUDIT_TEMPLATE_KEY) or template_id     # shown on the Email delivery page
    template_def = get_template_definition(template_id)
    tier = template_def.tier if template_def else TemplateTier.T1
    family = template_def.family if template_def else "GEN"
    eff_event_name = event_name or context.get("event_name") or f"email.{template_id.lower()}"

    from app.config import settings as _settings

    # Internal Operator Alerts (ZB-OPS-*) MUST route to internal ops channel, never tenants
    if family == "OPS" or template_id.startswith("ZB-OPS-"):
        email = _settings.SMTP_FROM_EMAIL or "ops@zoikobilling.com"

    # Database Session for Engine Checks & Logging
    own_session = False
    if db is None:
        db = SessionLocal()
        own_session = True

    try:
        eff_event_id = event_id or context.get("event_id")
        eff_target_id = target_record_id or context.get("target_record_id")
        dedupe_key = IdempotencySupersessionEngine.generate_dedupe_key(eff_event_id, template_id, email)

        # 0. Template switched off (Email templates switch): skipped and logged on the Email delivery page, never silent.
        if _template_switched_off(db, template_id):
            from app.modules.notifications.models import CommunicationLogStatus
            from app.modules.notifications.service import record_direct_send
            logger.info(f"[EMAIL_FOUNDATION] Template {template_id} is switched off; not sending to {email}")
            record_direct_send(db, template_id=template_id, event_name=eff_event_name, organization_id=organization_id,
                               recipient_email=email, ok=False, status=CommunicationLogStatus.SKIPPED_INACTIVE,
                               reason="template switched off")
            return False

        # 1. Consent & Suppression Check (recipient-level short-circuit: runs
        # before template render/validation so a suppressed recipient returns
        # False without requiring a complete template context)
        eligible, suppression_reason = ConsentSuppressionEngine.check_send_eligibility(
            db, email, organization_id, tier, family
        )
        if not eligible:
            logger.info(f"[EMAIL_FOUNDATION] Suppressing email to {email} ({template_id}) | Reason: {suppression_reason}")
            CommunicationAuditLogger.log_attempt(
                db=db,
                dedupe_key=dedupe_key,
                recipient=email,
                organization_id=organization_id,
                template_id=log_template_id,
                event_name=eff_event_name,
                event_id=eff_event_id,
                target_record_id=eff_target_id,
                tier=tier,
                status=SendStatus.SUPPRESSED,
                suppression_reason=suppression_reason,
            )
            return False

        # 2. Idempotency Check
        if IdempotencySupersessionEngine.is_duplicate(db, dedupe_key):
            logger.info(f"[EMAIL_FOUNDATION] Duplicate send blocked for {email} | DedupeKey: {dedupe_key}")
            CommunicationAuditLogger.log_attempt(
                db=db,
                dedupe_key=dedupe_key,
                recipient=email,
                organization_id=organization_id,
                template_id=log_template_id,
                event_name=eff_event_name,
                event_id=eff_event_id,
                target_record_id=eff_target_id,
                tier=tier,
                status=SendStatus.DUPLICATE,
            )
            return False

        # 3. Apply Supersession
        IdempotencySupersessionEngine.apply_supersession(db, email, eff_target_id, eff_event_name)

        # 4. Template Loading & Render
        if template_body is not None:
            template = template_body
        else:
            template = _load_template(template_name)
        if not template:
            logger.warning(f"Cannot send email to {email}: template {template_name} not found")
            return False

        branding, _is_platform = _branding_for(template_id, organization_id, context, db=db)
        full_context = _merge_context({**branding, "login_url": _settings.FRONTEND_URL.rstrip("/") + "/login"}, context, _is_platform)
        body = _render_template(template, full_context)

        # 5. Variable Contract Validation (after branding merge so templates
        # requiring company_name receive it from branding, not raw caller context)
        if template_def:
            validate_variable_contract(template_def, full_context)

        # 6. Tier Compliance Check (T0 Restrictions)
        validate_tier_compliance(tier, full_context, body)

        # 7. B1 — durable outbox row, written BEFORE the background thread
        # pool ever sees this send. Only for the async path: the sync path
        # below runs the SMTP attempt inline, in this same request/thread, so
        # there is no "handed off to a background worker that might never
        # run" window to protect against.
        outbox_id = None
        if async_send:
            outbox_id = _create_outbox_row(
                db=db,
                dedupe_key=dedupe_key,
                recipient=email,
                organization_id=organization_id,
                template_name=template_name,
                template_id=template_id,
                event_name=eff_event_name,
                event_id=eff_event_id,
                target_record_id=eff_target_id,
                context=context,
                attachments=attachments,
                from_email_override=from_email_override,
                from_display_name_override=from_display_name_override,
            )

        # Inner SMTP delivery function -- delegates to _deliver_smtp_standalone
        # (the single render+send+audit+outbox-update code path shared with
        # the recovery sweep) using this call's already-resolved values.
        def _deliver_smtp():
            task_db = db
            task_own_db = False
            if async_send:
                task_db = SessionLocal()
                task_own_db = True

            try:
                return _deliver_smtp_standalone(
                    email=email,
                    template_name=template_name,
                    context=context,
                    db=task_db,
                    organization_id=organization_id,
                    template_id=template_id,
                    tier=tier,
                    event_name=eff_event_name,
                    event_id=eff_event_id,
                    target_record_id=eff_target_id,
                    dedupe_key=dedupe_key,
                    attachments=attachments,
                    from_email_override=from_email_override,
                    from_display_name_override=from_display_name_override,
                    template_body=template_body,
                    outbox_id=outbox_id,
                    smtp_connection=smtp_connection,
                )
            finally:
                if task_own_db and task_db:
                    task_db.close()

        if async_send:
            submit_email_task(_deliver_smtp)
            return True
        else:
            return _deliver_smtp()

    finally:
        if own_session:
            db.close()


# ── Org / auth lifecycle emails ─────────────────────────────────────────────

SECURITY_SENDER = "Zoiko Billing Security"


def _occurrence_id(kind: str) -> str:
    """A fresh event id for a notice that is a new occurrence every time (role changed, password reset, access revoked).
    Without one the legacy engine's fallback key is (template, recipient) and every later notice to the same address is
    dropped as a DUPLICATE."""
    return f"{kind}:{uuid.uuid4().hex}"

def _occurrence_day() -> str:
    """For notices with no record id of their own: one per recipient per day (a same-day retry is a duplicate)."""
    from app.core.time_utils import utc_now_naive
    return utc_now_naive().date().isoformat()


def _occurrence_minute() -> str:
    from app.core.time_utils import utc_now_naive
    return utc_now_naive().strftime("%Y-%m-%dT%H:%M")



def send_registration_received(email: str, org_name: str, db=None):
    return send_approval_email(email, "registration_received.html", {
        "subject": f"Registration Received — {org_name} | Zoiko Billing",
        "organization_name": org_name,
    }, db=db,
        event_id=f"registration_received:{org_name}")


def send_user_invite_email(
    email: str,
    first_name: str,
    invite_link: str,
    invited_by: str = "",
    organization_id=None,
    db=None,
) -> bool:
    workspace = _get_org_branding(organization_id, db=db).get("company_name", "your organization")
    return send_approval_email(email, "org_admin_invite.html", {
        "subject": "You have been invited to {{workspace_name}}",
        "recipient_name": first_name,
        "first_name": first_name,
        "recipient_first_name": first_name,
        "organization_name": workspace,
        "inviter_name": invited_by or "your administrator",
        "workspace_name": workspace,
        "expires_at_local": "24 hours",
        "timezone": "UTC",
        "invite_link": invite_link,
        "action_url": invite_link,
        "support_email": "",
        "template_id": "ZB-ORG-002",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER,
      # Every invitation send (first invite AND each resend) is a distinct
      # occurrence: without an event_id the dedupe key collapses to
      # sha256(template_id:email), so the resend of an invitation whose
      # previous email was successfully sent is misclassified as a DUPLICATE
      # and never goes out. A fresh per-attempt id lets the same recipient be
      # re-invited (the resend router supersedes the old link/token first),
      # while callers that supply their own event_id keep full idempotency.
      event_id=f"org_admin_invite:{organization_id or 'platform'}:{uuid.uuid4().hex}")


def send_org_admin_password_reset_email(
    email: str,
    first_name: str,
    reset_link: str,
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "org_admin_password_reset.html", {
        "subject": "Reset your Zoiko Billing password",
        "first_name": first_name,
        "expires_at_local": "24 hours",
        "timezone": "UTC",
        "action_url": reset_link,
        "support_email": "",
    }, db=db, organization_id=organization_id, from_display_name_override=SECURITY_SENDER,
      event_id=_occurrence_id("org_admin_password_reset"))


# ── Organization lifecycle emails (ZB-ORG-001, ZB-ONB-001) ──────────────────

# Client-safe role display names — internal enum values and system UUIDs are
# never exposed in notification emails.  Maps internal UserRole enum values
# to human-readable labels; any unrecognized role falls back to "Member".
_ROLE_DISPLAY_MAP = {
    "super_admin": "Administrator",
    "org_admin": "Owner",
    "billing_admin": "Billing Admin",
    "finance_approver": "Finance Approver",
    "auditor": "Auditor",
}


def _verify_tenant_boundary(
    recipient_organization_id,
    expected_organization_id,
    recipient_email: str,
) -> bool:
    """Tenant isolation guardrail for notification dispatch.

    Before rendering or sending any org-scoped email, this function verifies
    that the recipient's organization_id matches the expected tenant boundary.
    Returns True when the boundary is satisfied; False (and logs a warning)
    when a cross-tenant leak is blocked.
    """
    if recipient_organization_id != expected_organization_id:
        logger.warning(
            "[email] Tenant boundary violation blocked: recipient %s "
            "(org_id=%s) does not belong to expected org_id=%s",
            recipient_email,
            recipient_organization_id,
            expected_organization_id,
        )
        return False
    return True


def _sanitize_role_display(role_value: str) -> str:
    """Replace internal role enum values with client-safe display names.
    System UUIDs or unexpected values are replaced with 'Member'."""
    if not role_value:
        return "Member"
    return _ROLE_DISPLAY_MAP.get(str(role_value).lower().strip(), "Member")


def send_org_created_email(
    email: str,
    first_name: str,
    organization_name: str,
    recipient_role: str,
    actor_display_name: str,
    effective_time: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-ORG-001: Organization Created notification.

    Triggered immediately after tenant provisioning completes.  Includes a
    tenant isolation check and role sanitization before dispatch.
    """
    if not _verify_tenant_boundary(organization_id, organization_id, email):
        return False

    safe_role = _sanitize_role_display(recipient_role)
    safe_actor = _sanitize_role_display(actor_display_name) if actor_display_name else "System"

    from app.config import settings as _settings
    setup_url = _settings.FRONTEND_URL.rstrip("/") + "/login"

    return send_approval_email(email, "org_created.html", {
        "subject": f"{organization_name} is ready in Zoiko Billing",
        "organization_name": organization_name,
        "recipient_first_name": first_name or "there",
        "recipient_role": safe_role,
        "actor_display_name": safe_actor,
        "effective_time": effective_time,
        "setup_url": setup_url,
    }, db=db, organization_id=organization_id,
        event_id=f"org_created:{organization_id}")


def send_product_welcome_email(
    email: str,
    first_name: str,
    organization_name: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-ONB-001: Product Welcome / onboarding-started notification.

    Dispatched immediately after ZB-ORG-001 or when the primary user clicks
    Begin Setup.  Includes tenant isolation check before dispatch.
    """
    if not _verify_tenant_boundary(organization_id, organization_id, email):
        return False

    from app.config import settings as _settings
    onboarding_url = _settings.FRONTEND_URL.rstrip("/") + "/billing/settings"

    return send_approval_email(email, "product_welcome.html", {
        "subject": f"Welcome to Zoiko Billing — {organization_name}",
        "organization_name": organization_name,
        "recipient_first_name": first_name or "there",
        "onboarding_url": onboarding_url,
    }, db=db, organization_id=organization_id,
        event_id=f"product_welcome:{organization_id}")


def notify_super_admins_org_created(db=None, organization=None, actor_email: str = None) -> list[str]:
    """ZB-SA-CMD-003 v3.0 master directive: notify every ACTIVE Super Admin
    by real email whenever a new organization is created.

    Recipients are resolved server-side from the users table (role ==
    super_admin AND is_active) — never from client input. The email carries
    only operational metadata (name, code, country, currency, status,
    creator, timestamp and a deep link); it contains NO credentials or
    secrets. Returns the list of recipient addresses that were dispatched
    (best-effort per recipient; a send failure for one admin does not stop
    the others). Callers invoke this AFTER their transaction has committed;
    exceptions bubble to the caller's fire-and-forget guard so a transient
    SMTP failure never fails an already-committed creation.
    """
    if organization is None:
        return []

    from app.config import settings as _settings
    from app.modules.auth.models import User, UserRole

    recipients = (
        db.query(User)
        .filter(User.role == UserRole.SUPER_ADMIN, User.is_active.is_(True))
        .all()
        if db is not None
        else []
    )
    if not recipients:
        logger.warning(
            "[email] No active Super Admin found to notify about organization %s creation",
            getattr(organization, "organization_code", "?"),
        )
        return []

    view_url = _settings.FRONTEND_URL.rstrip("/") + "/super-admin/organizations"
    status = "Active" if getattr(organization, "is_active", True) else "Suspended"
    created_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    context = {
        "subject": f"New organization created: {organization.organization_name}",
        "organization_name": organization.organization_name,
        "organization_code": organization.organization_code,
        "country": organization.country or "—",
        "currency": organization.currency or "—",
        "status": status,
        "created_by": actor_email or "System",
        "created_time": created_time,
        "view_url": view_url,
    }

    dispatched: list[str] = []
    for admin in recipients:
        try:
            if send_approval_email(admin.email, "super_admin_org_created.html", context, db=db):
                dispatched.append(admin.email)
            else:
                logger.warning(
                    "[email] Super Admin org-created notification could not be sent to %s (org %s)",
                    admin.email, organization.organization_code,
                )
        except Exception as exc:
            logger.warning(
                "[email] Super Admin org-created notification failed for %s (org %s): %s",
                admin.email, organization.organization_code, exc,
            )
    logger.info(
        "[email] Super Admin org-created notifications dispatched to %d/%d admins for org %s",
        len(dispatched), len(recipients), organization.organization_code,
    )
    return dispatched


# ── Billing module emails ───────────────────────────────────────────────────


_ITEM_CELL = 'padding:9px 6px 9px 0;border-top:1px solid #eaeef2;font-size:13px;color:#1f2328;vertical-align:top;'
_ITEM_RIGHT = _ITEM_CELL + 'text-align:right;white-space:nowrap;'
_ITEM_HEAD = 'padding:10px 6px 10px 0;color:#64748B;font-weight:600;font-size:12px;'
_ITEM_COLUMNS = (("ITEM", "left"), ("QTY", "right"), ("RATE", "right"), ("DISC", "right"), ("TAX", "right"), ("AMOUNT", "right"))


def _email_tax_label() -> str:
    """"GST"/"VAT"... when the org's document preferences apply, else "Tax"."""
    from app.modules.billing.utils.money_display import current_prefs

    return current_prefs()["tax_label"] or "Tax"


def _render_quote_items_html(line_items, currency: str = "USD", tax_label: str = "") -> str:
    """Render the line-item table (header + rows) as email-safe HTML.

    Every value arrives pre-formatted from the billing service (see
    billing/services/document_lines.py) -- this renderer calculates nothing.
    Per line: product name, description, SKU, quantity with unit, rate,
    discount, tax and line amount. Used by invoice and quote emails alike.
    """
    def esc(v):
        return _html.escape(str(v or ""))

    from app.modules.billing.utils.money_display import current_prefs

    hide_tax = current_prefs()["hide_tax_column"]
    tax_header = (tax_label or _email_tax_label()).upper()
    columns = [(tax_header if label == "TAX" else label, align) for label, align in _ITEM_COLUMNS
               if not (hide_tax and label == "TAX")]
    head = "".join(
        f'<td class="dark-muted" style="{_ITEM_HEAD}text-align:{align};">{label}</td>' for label, align in columns
    )
    rows = [f'<tr style="border-bottom:2px solid #E2E8F0;">{head}</tr>']
    for item in line_items or []:
        name = esc(item.get("name"))
        description = esc(item.get("description"))
        sku = esc(item.get("sku"))
        parts = []
        if name:
            parts.append(f'<div style="font-weight:600;">{name}</div>')
        if name and current_prefs()["template"] == "compact":
            description = ""          # Compact template: one line per item
            sku = ""
        if description and description != name:
            parts.append(f'<div class="dark-muted" style="color:#57606a;font-size:12px;">{description}</div>')
        if sku:
            parts.append(f'<div class="dark-muted" style="color:#64748B;font-size:11px;">SKU: {sku}</div>')
        qty = esc(item.get("quantity"))
        unit = esc(item.get("unit"))
        tax_cell = "" if hide_tax else f'<td class="dark-text" style="{_ITEM_RIGHT}">{esc(item.get("tax")) or "&mdash;"}</td>'
        rows.append(
            f'<tr>'
            f'<td class="dark-text" style="{_ITEM_CELL}">{"".join(parts)}</td>'
            f'<td class="dark-text" style="{_ITEM_RIGHT}">{qty}{(" " + unit) if unit else ""}</td>'
            f'<td class="dark-text" style="{_ITEM_RIGHT}">{esc(item.get("unit_price"))}</td>'
            f'<td class="dark-text" style="{_ITEM_RIGHT}">{esc(item.get("discount")) or "&mdash;"}</td>'
            f'{tax_cell}'
            f'<td class="dark-text" style="{_ITEM_RIGHT}">{esc(item.get("total_amount"))}</td>'
            f'</tr>'
        )
    return "".join(rows)


_TOTAL_ROW = (
    '<td class="dark-muted" style="padding:4px 12px 4px 0;font-size:13px;color:#57606a;">{label}</td>'
    '<td class="dark-text" style="padding:4px 0;font-size:13px;color:#57606a;text-align:right;white-space:nowrap;">{value}</td>'
)
_GRAND_LABEL = (
    'border-top:1px solid #E2E8F0;padding:10px 0 0;font-size:15px;font-weight:700;color:#2563EB;'
)


def _total_row(label, value) -> str:
    # The colon keeps a label with its own amount where a mail program shows the table as running text (item 364).
    return "<tr>" + _TOTAL_ROW.format(label=_html.escape(str(label)) + ":", value=_html.escape(str(value or ""))) + "</tr>"


def _grand_row(label, value) -> str:
    return (
        f'<tr><td class="dark-link" style="{_GRAND_LABEL}">{_html.escape(str(label))}:</td>'
        f'<td class="dark-link" style="{_GRAND_LABEL}text-align:right;white-space:nowrap;">{_html.escape(str(value or ""))}</td></tr>'
    )


def _discount_label(discount_percentage) -> str:
    pct = str(discount_percentage or "").strip()
    try:
        if pct and float(pct) != 0:
            return f"Discount ({pct.rstrip('0').rstrip('.') if '.' in pct else pct}%)"
    except ValueError:
        pass
    return "Discount"


def _render_quote_totals_html(subtotal, discount_amount, tax_amount, total_amount, currency: str = "USD",
                              discount_percentage: str = "", tax_label: str = "") -> str:
    rows = [_total_row("Subtotal", subtotal)]
    if discount_amount:
        rows.append(_total_row(_discount_label(discount_percentage), f"-{discount_amount}"))
    rows.append(_total_row(tax_label or _email_tax_label(), tax_amount))
    rows.append(_grand_row(f"Total ({currency or ''})", total_amount))
    return "".join(rows)


def _render_invoice_totals_html(subtotal, tax_amount, amount_paid, balance_due, currency: str = "USD",
                                discount_amount: str = "", discount_percentage: str = "",
                                total_amount: str = "", shipping_amount: str = "", tax_label: str = "",
                                total_excluding_tax: str = "", prices_include_tax: bool = False) -> str:
    """Same order as the public invoice page: Subtotal -> Discount (%) ->
    Tax -> Invoice Total -> Amount paid -> Balance due. Values are
    pre-formatted by the billing service; nothing is calculated here.

    total_excluding_tax (UK and Australia, item 394): the row the PDF prints, right before the tax. The Subtotal is then
    shown only when a discount or shipping makes it a different figure."""
    if total_excluding_tax:
        word = tax_label or _email_tax_label()
        rows = [_total_row("Subtotal", subtotal)] if discount_amount or shipping_amount else []
        if discount_amount:
            rows.append(_total_row(_discount_label(discount_percentage), f"-{discount_amount}"))
        if shipping_amount:
            rows.append(_total_row("Shipping", shipping_amount))
        rows += [_total_row(f"Total excluding {word}", total_excluding_tax), _total_row(word, tax_amount),
                 _total_row("Total", total_amount), _total_row("Amount paid", amount_paid),
                 _grand_row(f"Balance due ({currency or ''})", balance_due)]
        if prices_include_tax:
            rows.append('<tr><td colspan="2" class="dark-muted" style="padding:6px 0 0;font-size:12px;color:#57606a;">'
                        f'Prices include {_html.escape(word)}</td></tr>')
        return "".join(rows)
    rows = [_total_row("Subtotal", subtotal)]
    if discount_amount:
        rows.append(_total_row(_discount_label(discount_percentage), f"-{discount_amount}"))
    if tax_amount:  # empty when Invoicing -> Show tax breakdown is off
        rows.append(_total_row(tax_label or _email_tax_label(), tax_amount))
    if shipping_amount:
        rows.append(_total_row("Shipping", shipping_amount))
    if total_amount:
        rows.append(_total_row("Invoice total", total_amount))
    rows.append(_total_row("Amount paid", amount_paid))
    rows.append(_grand_row(f"Balance due ({currency or ''})", balance_due))
    return "".join(rows)


_MONEY_SIGNS = {"GBP": "£", "USD": "$", "EUR": "€", "INR": "₹"}


def _plain_money(currency: str, amount) -> str:
    """"£120.00", or "AED 120.00" for a currency with no sign everybody knows."""
    code = (currency or "").upper()
    return f"{_MONEY_SIGNS[code]}{amount}" if code in _MONEY_SIGNS else f"{code} {amount}".strip()


def _plain_date(value) -> str:
    """"2027-01-27" -> "27 Jan 2027"; a date that is already text for people is kept."""
    from datetime import date as _date

    try:
        return _date.fromisoformat(str(value)[:10]).strftime("%d %b %Y").lstrip("0")
    except ValueError:
        return str(value or "")


def send_invoice_email(
    email: str,
    customer_name: str,
    invoice_number: str,
    issue_date: str,
    due_date: str,
    total_amount: str,
    currency: str = "USD",
    status: str = "Issued",
    balance_due: str = "",
    notes: str = "",
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    recipient_first_name: str = "",
    line_items: list = None,
    subtotal: str = "",
    tax_amount: str = "",
    amount_paid: str = "",
    reference: str = "",
    review_url: str = "",
    event_id: str = None,
    target_record_id: str = None,
    discount_amount: str = "",
    discount_percentage: str = "",
    shipping_amount: str = "",
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
    total_excluding_tax: str = "",    # document_lines.tax_layout_totals(): UK and Australian sellers only
    prices_include_tax: bool = False,
    layout_tax_label: str = "",
    vat_invoice: dict = None,         # services/vat_invoice.view(): a UK VAT or Australian GST invoice in the design of item 397
) -> bool:
    """event_id scopes the email engine's dedupe key. Without it the key falls
    back to template+recipient, which blocks every invoice email after the
    first one sent to the same address -- callers should pass one per send."""
    from app.config import settings as _settings
    attachments = [(pdf_filename or f"{invoice_number}.pdf", pdf_bytes)] if pdf_bytes else None
    balance_due = balance_due or total_amount
    cta_url = review_url or f"{_settings.FRONTEND_URL.rstrip('/')}/login"
    if vat_invoice:
        from app.services.vat_invoice_email import invoice_html

        design = {"invoice_html": invoice_html(vat_invoice), "notes": _html.escape(vat_invoice["notes"]).replace("\n", "<br/>"),
                  "amount_text": vat_invoice["balance_payable"]}
    return send_approval_email(email, "vat_invoice_sent.html" if vat_invoice else "invoice_sent.html", {
        **(issuer or {}),
        "subject": f"Invoice {invoice_number} — payment of {currency} {balance_due} due {due_date}",
        # "Brightwater UK Ltd has sent you invoice INV/2026/00001 for £120.00, due 27 Jan 2027."
        "sent_sentence": True,
        "amount_text": _plain_money(currency, balance_due),
        "due_text": "" if str(due_date or "") in ("", "N/A") else _plain_date(due_date),
        "customer_name": customer_name,
        "recipient_first_name": recipient_first_name or customer_name,
        "invoice_number": invoice_number,
        "issue_date": issue_date,
        "due_date": due_date,
        "total_amount": total_amount,
        "currency": currency,
        "status": status,
        "balance_due": balance_due,
        "amount_paid": amount_paid,
        "reference": reference,
        "notes": notes,
        "review_url": review_url,
        "cta_url": cta_url,
        "line_items_html": _render_quote_items_html(line_items, currency, layout_tax_label or (issuer or {}).get("tax_name") or ""),
        "discount_amount": discount_amount,
        "totals_html": _render_invoice_totals_html(
            subtotal, tax_amount, amount_paid, balance_due, currency,
            discount_amount=discount_amount, discount_percentage=discount_percentage, total_amount=total_amount,
            shipping_amount=shipping_amount, tax_label=layout_tax_label or (issuer or {}).get("tax_name") or "",
            total_excluding_tax=total_excluding_tax, prices_include_tax=prices_include_tax,
        ),
        **(design if vat_invoice else {}),
    }, db=db, organization_id=organization_id, attachments=attachments, event_name="invoice.sent",
       event_id=event_id, target_record_id=target_record_id)


def _get_platform_commercial_from_email(db=None):
    """Plane 1 (Zoiko-billing-the-org) from-email override — a separate
    PlatformSetting category ("email_commercial") from Plane 2's "email"
    category, so overriding one never touches the other's rows."""
    try:
        from app.modules.super_admin.models import PlatformSetting

        own_session = False
        if db is None:
            from app.database import email_session as SessionLocal
            db = SessionLocal()
            own_session = True
        try:
            row = (
                db.query(PlatformSetting)
                .filter(
                    PlatformSetting.category == "email_commercial",
                    PlatformSetting.key == "commercial_smtp_from_email",
                )
                .first()
            )
            return row.value if row and row.value else None
        finally:
            if own_session:
                db.close()
    except Exception as e:
        logger.warning(f"[email] Could not load Plane 1 from-email override: {e}")
        return None


def send_platform_invoice_email(
    email: str,
    recipient_org_name: str,
    invoice_number: str,
    issue_date: str,
    due_date: str,
    total_amount: str,
    currency: str = "USD",
    status: str = "Issued",
    balance_due: str = "",
    notes: str = "",
    db=None,
    recipient_first_name: str = "",
    line_items: list = None,
    subtotal: str = "",
    tax_amount: str = "",
    amount_paid: str = "",
    review_url: str = "",
    event_id: str = "",
    target_record_id: str = "",
) -> bool:
    """Plane 1 (Zoiko-billing-the-org) invoice email — always sent from the
    fixed "Zoiko Billing Accounts" identity, never the recipient org's own
    branding (Zoiko is the sender here, not the org). No organization_id/PDF
    param: no org-branding lookup, no PDF attachment this pass — the public
    link at review_url carries the full invoice detail."""
    from app.config import settings as _settings
    balance_due = balance_due or total_amount
    cta_url = review_url or f"{_settings.FRONTEND_URL.rstrip('/')}/login"
    from_email_override = _get_platform_commercial_from_email(db=db)
    return send_approval_email(email, "platform_invoice_sent.html", {
        _PLATFORM_BRANDING_KEY: True,          # Zoiko billing a tenant for its Zoiko subscription: platform branding
        "subject": f"Invoice {invoice_number} from Zoiko Billing — {currency} {balance_due} due {due_date}",
        "company_name": "Zoiko Billing Accounts",
        "recipient_org_name": recipient_org_name,
        "recipient_first_name": recipient_first_name or recipient_org_name,
        "invoice_number": invoice_number,
        "issue_date": issue_date,
        "due_date": due_date,
        "total_amount": total_amount,
        "currency": currency,
        "status": status,
        "balance_due": balance_due,
        "amount_paid": amount_paid,
        "notes": notes,
        "review_url": review_url,
        "cta_url": cta_url,
        "line_items_html": _render_quote_items_html(line_items, currency),
        "totals_html": _render_invoice_totals_html(subtotal, tax_amount, amount_paid, balance_due, currency, total_amount=total_amount),
     }, db=db, organization_id=None, from_display_name_override="Zoiko Billing Accounts", from_email_override=from_email_override,
         event_name="invoice.sent", event_id=event_id or None, target_record_id=target_record_id or None)


def send_platform_quote_email(
    email: str,
    recipient_org_name: str,
    quote_number: str,
    total_amount: str,
    currency: str = "USD",
    valid_until: str = "",
    notes: str = "",
    terms: str = "",
    db=None,
    recipient_first_name: str = "",
    line_items: list = None,
    subtotal: str = "",
    discount_amount: str = "",
    tax_amount: str = "",
    review_url: str = "",
) -> bool:
    """Plane 1 (Zoiko-billing-the-org) quote email — always sent from the
    fixed "Zoiko Billing Accounts" identity, never the recipient org's own
    branding. The CTA links to the public quote page where the org accepts
    or rejects with no login — mirrors send_platform_invoice_email's shape."""
    from app.config import settings as _settings
    cta_url = review_url or f"{_settings.FRONTEND_URL.rstrip('/')}/login"
    from_email_override = _get_platform_commercial_from_email(db=db)
    return send_approval_email(email, "platform_quote_sent.html", {
        _PLATFORM_BRANDING_KEY: True,          # Zoiko billing a tenant for its Zoiko subscription: platform branding
        "subject": f"Quote {quote_number} from Zoiko Billing — {currency} {total_amount}",
        "recipient_org_name": recipient_org_name,
        "recipient_first_name": recipient_first_name or recipient_org_name,
        "quote_number": quote_number,
        "total_amount": total_amount,
        "currency": currency,
        "valid_until": valid_until,
        "notes": notes,
        "terms": terms,
        "review_url": review_url,
        "cta_url": cta_url,
        "line_items_html": _render_quote_items_html(line_items, currency),
        "totals_html": _render_quote_totals_html(subtotal, discount_amount, tax_amount, total_amount, currency),
    }, db=db, organization_id=None, from_display_name_override="Zoiko Billing Accounts", from_email_override=from_email_override, event_id=str(quote_number), target_record_id=str(quote_number))


def send_quote_email(
    email: str,
    customer_name: str,
    quote_number: str,
    issue_date: str,
    valid_until: str,
    total_amount: str,
    currency: str = "USD",
    status: str = "Sent",
    notes: str = "",
    recipient_first_name: str = "",
    line_items: list = None,
    subtotal: str = "",
    discount_amount: str = "",
    tax_amount: str = "",
    reference: str = "",
    review_url: str = "",
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    subject_prefix: str = "",
    discount_percentage: str = "",
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    from app.config import settings as _settings
    attachments = [(pdf_filename or f"{quote_number}.pdf", pdf_bytes)] if pdf_bytes else None
    cta_url = review_url or f"{_settings.FRONTEND_URL.rstrip('/')}/login"
    return send_approval_email(email, "quote_sent.html", {
        **(issuer or {}),
        "subject": f"{subject_prefix}Estimate {quote_number} from {{{{company_name}}}} — {currency} {total_amount}",
        "amount_text": _plain_money(currency, total_amount),
        "customer_name": customer_name,
        "recipient_first_name": recipient_first_name or customer_name,
        "quote_number": quote_number,
        "issue_date": issue_date,
        "valid_until": valid_until,
        "total_amount": total_amount,
        "subtotal": subtotal,
        "discount_amount": discount_amount,
        "tax_amount": tax_amount,
        "currency": currency,
        "status": status,
        "reference": reference,
        "notes": notes,
        "review_url": review_url,
        "cta_url": cta_url,
        "line_items_html": _render_quote_items_html(line_items, currency, (issuer or {}).get("tax_name") or ""),
        "totals_html": _render_quote_totals_html(subtotal, discount_amount, tax_amount, total_amount, currency,
                                                 discount_percentage=discount_percentage,
                                                 tax_label=(issuer or {}).get("tax_name") or ""),
    }, db=db, organization_id=organization_id, attachments=attachments, event_name="quote.expiry_reminder" if subject_prefix else "quote.sent", event_id=str(quote_number), target_record_id=str(quote_number))


def send_quote_response_notification_email(
    email: str,
    quote_number: str,
    action: str,
    reason: str,
    customer_name: str,
    total_amount: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
) -> bool:
    """Notify org admins when a customer accepts/rejects an estimate from the
    public estimate page."""
    from app.config import settings as _settings
    action_label = "Accepted" if action == "accepted" else "Rejected"
    return send_approval_email(email, "quote_response_notification.html", {
        "subject": f"Estimate {quote_number} was {action_label} by customer",
        "action": action,
        "action_label": action_label,
        "accent_color": "#16A34A" if action == "accepted" else "#DC2626",
        "quote_number": quote_number,
        "reason": reason or "",
        "customer_name": customer_name,
        "total_amount": total_amount,
        "currency": currency,
        "dashboard_url": f"{_settings.FRONTEND_URL.rstrip('/')}/billing/quotations",
    }, db=db, organization_id=organization_id,
        event_id=f"quote_response:{organization_id}:{quote_number}:{action}")


def send_dunning_reminder_email(
    email: str,
    customer_name: str,
    invoice_number: str,
    days_overdue: str,
    overdue_amount: str,
    currency: str = "USD",
    late_fee: str = "0",
    organization_id=None,
    db=None,
    template_name: str = "dunning_reminder.html",
    custom_body: str = None,
    subject_override: str = None,
    smtp_connection=None,
    event_id: Optional[str] = None,   # the caller's own occurrence key (e.g. the dunning level)
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    """smtp_connection (B4): pass a connection opened via
    open_bulk_smtp_connection() to reuse it across a batch (e.g. a dunning
    sweep emailing many overdue customers in one job run) instead of opening
    a new SMTP connection per recipient. Omit it (default) for a normal
    one-off send -- behavior is unchanged for every existing caller."""
    return send_approval_email(email, template_name, {
        **(issuer or {}),
        "subject": subject_override or f"Payment reminder: Invoice {invoice_number} is {days_overdue} days overdue",
        "customer_name": customer_name,
        "invoice_number": invoice_number,
        "days_overdue": days_overdue,
        "overdue_amount": overdue_amount,
        "currency": currency,
        "late_fee": late_fee,
    }, db=db, organization_id=organization_id, template_body=custom_body, event_name="dunning.reminder",
       smtp_connection=smtp_connection,
        event_id=event_id or f"dunning:{organization_id}:{invoice_number}:{days_overdue}")


def send_contract_activated_email(
    email: str,
    customer_name: str,
    contract_number: str,
    start_date: str,
    end_date: str,
    total_amount: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "contract_activated.html", {
        "subject": f"Contract {contract_number} activated",
        "customer_name": customer_name,
        "contract_number": contract_number,
        "start_date": start_date,
        "end_date": end_date,
        "total_amount": total_amount,
        "currency": currency,
    }, db=db, organization_id=organization_id,
        event_id=f"contract_activated:{organization_id}:{contract_number}")


def send_contract_renewed_email(
    email: str,
    customer_name: str,
    contract_number: str,
    new_end_date: str,
    total_amount: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "contract_renewed.html", {
        "subject": f"Contract {contract_number} renewed",
        "customer_name": customer_name,
        "contract_number": contract_number,
        "new_end_date": new_end_date,
        "total_amount": total_amount,
        "currency": currency,
    }, db=db, organization_id=organization_id,
        event_id=f"contract_renewed:{organization_id}:{contract_number}:{new_end_date}")


def send_subscription_renewed_email(
    email: str,
    customer_name: str,
    subscription_number: str,
    plan_name: str,
    term_start: str,
    term_end: str,
    amount: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "subscription_renewed.html", {
        "subject": f"Your {plan_name} subscription was renewed",
        "customer_name": customer_name,
        "subscription_number": subscription_number,
        "plan_name": plan_name,
        "term_start": term_start,
        "term_end": term_end,
        "amount": amount,
        "currency": currency,
    }, db=db, organization_id=organization_id,
        event_id=f"subscription_renewed:{organization_id}:{subscription_number}:{term_start}")


def send_renewal_reminder_email(
    email: str,
    customer_name: str,
    organization_name: str,
    plan_name: str,
    billing_interval: str,
    renewal_date: str,
    amount: str,
    currency: str = "USD",
    days_until_renewal: int = 7,
    payment_method_last4: str | None = None,
    billing_url: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-COM-016 — advance renewal notification email.

    Sent ~7 days before current_period_end on a Plane-1 (SaaS) subscription.
    Includes plan name, billing interval (monthly/annual), exact amount, renewal
    date, and the card-on-file last-4 digits when available.
    """
    return send_approval_email(email, "renewal_reminder.html", {
        "subject": f"Heads up: your {plan_name} plan renews on {renewal_date}",
        "customer_name": customer_name,
        "organization_name": organization_name,
        "plan_name": plan_name,
        "billing_interval": billing_interval,
        "renewal_date": renewal_date,
        "amount": amount,
        "currency": currency,
        "days_until_renewal": days_until_renewal,
        "payment_method_last4": payment_method_last4,
        "billing_url": billing_url,
    }, db=db, organization_id=organization_id,
        event_id=f"renewal_reminder:{organization_id}:{plan_name}:{renewal_date}:{days_until_renewal}")


def send_past_due_notice_email(
    email: str,
    customer_name: str,
    subscription_number: str,
    plan_name: str,
    days_overdue: str,
    overdue_amount: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
) -> bool:
    return send_approval_email(email, "past_due_notice.html", {
        "subject": f"Subscription {subscription_number} with {{{{company_name}}}} is {days_overdue} days overdue",
        "customer_name": customer_name,
        "subscription_number": subscription_number,
        "plan_name": plan_name,
        "days_overdue": days_overdue,
        "overdue_amount": overdue_amount,
        "currency": currency,
    }, db=db, organization_id=organization_id, event_name="invoice.past_due",
        event_id=f"past_due:{organization_id}:{subscription_number}:{days_overdue}")


def send_collections_notice_email(
    email: str,
    customer_name: str,
    invoice_number: str,
    days_overdue: str,
    overdue_amount: str,
    currency: str = "USD",
    late_fee: str = "0",
    organization_id=None,
    db=None,
    custom_body: str = None,
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    """Final-stage notice used when a debt is escalated to collections. Uses
    the same layout as dunning (optionally overridden by
    BillingConfiguration.final_notice_template) under a 'collections' subject."""
    return send_approval_email(email, "dunning_reminder.html", {
        **(issuer or {}),
        "subject": f"Collection workflow started for invoice {invoice_number}",
        "customer_name": customer_name,
        "invoice_number": invoice_number,
        "days_overdue": days_overdue,
        "overdue_amount": overdue_amount,
        "currency": currency,
        "late_fee": late_fee,
    }, db=db, organization_id=organization_id, template_body=custom_body,
        event_id=f"collections:{organization_id}:{invoice_number}:{days_overdue}")


def send_payment_receipt_email(
    email: str,
    customer_name: str,
    payment_number: str,
    payment_date: str,
    amount: str,
    currency: str = "USD",
    payment_method: str = "",
    organization_id=None,
    db=None,
    subject: str = None,
    payment_notes: str = "",
    event_id: str = None,
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    """event_id scopes the dedupe key to this payment. Without one the key is
    template+recipient only, so a customer's second receipt was blocked as a
    "duplicate" of the first."""
    return send_approval_email(email, "payment_received.html", {
        **(issuer or {}),
        # Payment Settings "Payment notes": printed on the receipt when set.
        "payment_notes": (payment_notes or "").strip(),
        # Payments Settings "Receipt Email Subject" when set.
        "subject": subject or f"Payment received by {{{{company_name}}}}",
        "customer_name": customer_name,
        "payment_number": payment_number,
        # ZB-PAY-002 requires payment_reference; without it every receipt
        # failed variable validation and was never sent.
        "payment_reference": payment_number,
        "payment_date": payment_date,
        "amount": amount,
        "currency": currency,
        "payment_method": payment_method,
    }, db=db, organization_id=organization_id, event_id=event_id or f"payment_receipt:{payment_number}",
       target_record_id=str(payment_number))


def send_refund_email(
    email: str,
    customer_name: str,
    refund_number: str,
    refund_date: str,
    amount: str,
    currency: str = "USD",
    reason: str = "",
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    event_id: str = None,
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    attachments = [(pdf_filename or f"{refund_number}.pdf", pdf_bytes)] if pdf_bytes else None
    return send_approval_email(email, "refund_processed.html", {
        **(issuer or {}),
        "subject": f"Your refund from {{{{company_name}}}} is complete",
        "customer_name": customer_name,
        "refund_number": refund_number,
        # ZB-PAY-013 requires refund_reference; without it every refund email
        # failed variable validation and was never sent (BUG-15).
        "refund_reference": refund_number,
        "refund_date": refund_date,
        "amount": amount,
        "currency": currency,
        "reason": reason,
    }, db=db, organization_id=organization_id, attachments=attachments, event_id=event_id)


def send_write_off_email(
    email: str,
    customer_name: str,
    write_off_number: str,
    write_off_date: str,
    amount: str,
    currency: str = "USD",
    reason: str = "",
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    event_id: str = None,
    invoice_number: str = "",
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    attachments = [(pdf_filename or f"{write_off_number}.pdf", pdf_bytes)] if pdf_bytes else None
    return send_approval_email(email, "write_off_executed.html", {
        **(issuer or {}),
        "subject": f"Write-off decision recorded for {customer_name}",
        "customer_name": customer_name,
        "write_off_number": write_off_number,
        "write_off_date": write_off_date,
        # ZB-COL-011 requires invoice_number and written_off_amount; without
        # them every write-off email failed validation and was never sent.
        "invoice_number": invoice_number or "",
        "written_off_amount": amount,
        "amount": amount,
        "currency": currency,
        "reason": reason,
    }, db=db, organization_id=organization_id, attachments=attachments, event_id=event_id)


def send_credit_note_email(
    email: str,
    customer_name: str,
    credit_note_number: str,
    issue_date: str,
    total_amount: str,
    currency: str = "USD",
    customer_note: str = "",          # item 135: what the customer reads; the internal reason is never passed here
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    event_id: str = None,
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
    details: dict = None,             # against_invoice, net_amount, tax_amount, tax_name, applied_to (each optional)
) -> bool:
    attachments = [(pdf_filename or f"{credit_note_number}.pdf", pdf_bytes)] if pdf_bytes else None
    title = (details or {}).get("document_title") or "Credit Note"            # "Adjustment Note" in Australia, as on the PDF (item 258)
    return send_approval_email(email, "credit_note_issued.html", {
        **(issuer or {}),
        "subject": f"{title.capitalize()} {credit_note_number} from {{{{company_name}}}}",
        "document_title": title,
        "document_heading": title if title != "Credit Note" else "Credit Note Issued",
        "document_word": title.lower(),
        "customer_name": customer_name,
        "credit_note_number": credit_note_number,
        "issue_date": issue_date,
        "total_amount": total_amount,
        "currency": currency,
        "customer_note": _html.escape(customer_note or "").replace("\n", "<br/>"),
        **(details or {}),
    }, db=db, organization_id=organization_id, attachments=attachments, event_name="credit_note.issued", event_id=event_id)


def send_debit_note_email(
    email: str,
    customer_name: str,
    debit_note_number: str,
    issue_date: str,
    total_amount: str,
    currency: str = "USD",
    reason: str = "",
    organization_id=None,
    db=None,
    pdf_bytes: bytes = None,
    pdf_filename: str = None,
    organization_name: str = "",
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    """Same path as send_credit_note_email: ZB-INV-019, PDF attached when it could be rendered."""
    attachments = [(pdf_filename or f"{debit_note_number}.pdf", pdf_bytes)] if pdf_bytes else None
    return send_approval_email(email, "debit_note_issued.html", {
        **(issuer or {}),
        "subject": f"Debit note {debit_note_number} from {{{{company_name}}}}",
        "customer_name": customer_name,
        "recipient_first_name": customer_name,
        "organization_name": organization_name,
        "debit_note_number": debit_note_number,
        "issue_date": issue_date,
        "total_amount": total_amount,
        "currency": currency,
        "reason": reason,
    }, db=db, organization_id=organization_id, attachments=attachments, event_name="debit_note.issued",
        event_id=f"debit_note:{organization_id}:{debit_note_number}")


# ── ZB-INV-011: Invoice pre-due reminder ─────────────────────────────────────

def send_invoice_reminder_email(
    email: str,
    customer_name: str,
    invoice_number: str,
    due_date: str,
    days_until_due: int,
    balance_due: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
    review_url: str = "",
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    """ZB-INV-011: Pre-due invoice reminder.

    Sent N days before an invoice's due_date (where N = settings.INVOICE_REMINDER_LEAD_DAYS).
    Subject and preheader match the catalog spec verbatim.
    """
    from app.config import settings as _settings
    cta_url = review_url or f"{_settings.FRONTEND_URL.rstrip('/')}/billing/invoices"
    # invoice_sent.html renders the full line-item table and totals block, so a
    # pre-due reminder has to supply those same keys. Without them the reminder
    # shipped an empty items table plus literal placeholders. A reminder is a
    # notice about an already-issued invoice, so the itemised block is reduced to
    # a single summary row rather than repeating the whole document.
    return send_approval_email(email, "invoice_sent.html", {
        **(issuer or {}),
        "subject": f"Reminder: Invoice {invoice_number} from {{{{company_name}}}} is due in {days_until_due} day{'s' if days_until_due != 1 else ''}",
        "preheader": f"Payment of {currency} {balance_due} is due on {due_date}.",
        "reminder_sentence": True,
        "amount_text": _plain_money(currency, balance_due),
        "due_text": _plain_date(due_date) if due_date else "",
        "customer_name": customer_name,
        "recipient_first_name": customer_name,
        "invoice_number": invoice_number,
        "issue_date": "—",
        "due_date": due_date,
        "days_until_due": days_until_due,
        "balance_due": balance_due,
        "total_amount": balance_due,
        "currency": currency,
        "status": "Due Soon",
        "reference": "",
        "notes": "",
        "cta_url": cta_url,
        "line_items_html": (
            '<tr><td style="padding:10px 0; color:#475569;">As previously issued</td>'
            '<td style="padding:10px 0; text-align:center; color:#475569;">1</td>'
            '<td style="padding:10px 0; text-align:right; color:#475569;">—</td>'
            f'<td style="padding:10px 0; text-align:right; font-weight:600; color:#1E293B;">{currency} {balance_due}</td></tr>'
        ),
        "totals_html": (
            f'<tr><td style="padding:6px 0; color:#64748B;">Amount due</td>'
            f'<td style="padding:6px 0; text-align:right; font-weight:700; color:#1E293B;">{currency} {balance_due}</td></tr>'
        ),
        "template_id": "ZB-INV-011",
    }, db=db, organization_id=organization_id, event_name="invoice.pre_due_reminder",
        event_id=f"invoice_reminder:{organization_id}:{invoice_number}:{due_date}:{days_until_due}")


# ── ZB-COM-003: Trial ending soon warning ─────────────────────────────────────

def send_trial_ending_warning_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    trial_ends_at: str,
    days_remaining: int,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-COM-003: Trial ending soon — proactive warning N days before trial_ends_at.

    T3 template: consent-aware; the pipeline suppresses if org has opted out of
    lifecycle communications. Subject and body copy match catalog spec.
    """
    from app.config import settings as _settings
    upgrade_url = _settings.FRONTEND_URL.rstrip("/") + "/billing/plans"
    return send_approval_email(email, "product_update_notification.html", {
        "subject": f"Your Zoiko Billing trial ends in {days_remaining} day{'s' if days_remaining != 1 else ''} — upgrade to keep access",
        "preheader": f"Your free trial expires on {trial_ends_at}. Upgrade now to avoid interruption.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Your trial ends in {days_remaining} day{'s' if days_remaining != 1 else ''}",
        "notification_body": f"The trial for {organization_name} ends on {trial_ends_at}. Upgrade to a paid plan to keep your data and avoid any interruption to billing.",
        "primary_action_url": upgrade_url,
        "primary_action_label": "Upgrade now",
        "fact_1_label": "Organization",
        "fact_1_value": organization_name,
        "fact_2_label": "Trial ends",
        "fact_2_value": str(trial_ends_at),
        "template_id": "ZB-COM-003",
        "organization_name": organization_name,          # the ZB-COM-003 variable contract
        "days_remaining": days_remaining,
    }, db=db, organization_id=organization_id, event_name="commercial.trial_ending_soon",
        event_id=f"trial_ending:{organization_id}:{trial_ends_at}:{days_remaining}")


# ── ZB-COM-004: Trial expired / account suspended ─────────────────────────────

def send_trial_expired_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-COM-004: Trial expired and account suspended.

    T1 template: critical — sent immediately after trial_expiry.py transitions
    the subscription to SUSPENDED. Includes payment/upgrade CTA.
    """
    from app.config import settings as _settings
    upgrade_url = _settings.FRONTEND_URL.rstrip("/") + "/billing/plans"
    return send_approval_email(email, "account_notification.html", {
        "subject": "Your Zoiko Billing trial has ended — reactivate to restore access",
        "preheader": f"Your trial for {organization_name} has expired. Upgrade now to restore access.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": "Your trial has ended",
        # §5: the trial-expired email describes the 14-day READ/EXPORT-only
        # recovery window — the recipient has 14 days to view/export their
        # data or convert to a paid plan, NOT an immediate total lockout.
        "notification_body": f"The trial for {organization_name} has ended and the subscription is now suspended. You have 14 days to view and export your data, or reactivate a paid plan to restore full access.",
        "primary_action_url": upgrade_url,
        "primary_action_label": "Choose a plan",
        "fact_1_label": "Organization",
        "fact_1_value": organization_name,
        "fact_2_label": "Recovery window",
        "fact_2_value": "14 days to view or export your data",
        "template_id": "ZB-COM-004",
        "organization_name": organization_name,          # the ZB-COM-004 variable contract
    }, db=db, organization_id=organization_id, event_name="commercial.trial_expired",
        event_id=f"trial_expired:{organization_id}")


# ── §5 gap closure: Recovery window expired (TRIAL_RECOVERY -> SUSPENDED) ─────

def send_recovery_window_expired_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    organization_id=None,
    db=None,
) -> bool:
    """Gap-closure: recovery window expired, subscription now fully suspended.

    Sent exactly once when commercial/tasks/recovery_window_expiry.py moves a
    subscription from TRIAL_RECOVERY to SUSPENDED — recovery_ends_at passed
    with no conversion. The org can no longer self-serve; retention follows
    the applicable account/data-retention policy.
    """
    from app.config import settings as _settings

    org = None
    if db is not None and organization_id is not None:
        try:
            from app.modules.organizations.models import Organization
            org = db.query(Organization).filter(Organization.id == organization_id).first()
        except Exception:
            org = None
    support_url = _settings.FRONTEND_URL.rstrip("/") + "/support"
    org_label = organization_name or (org.organization_name if org else "your organization")
    return send_approval_email(email, "account_notification.html", {
        "subject": "Your Zoiko Billing recovery window has ended",
        "preheader": f"Your recovery window for {org_label} has ended. Contact support to restore access.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": "Your recovery window has ended",
        "notification_body": f"The recovery window for {org_label} has closed, so the subscription is now fully suspended and self-service restore is no longer available. Contact support and data follows your account's retention policy.",
        "primary_action_url": support_url,
        "primary_action_label": "Contact support",
        "fact_1_label": "Organization",
        "fact_1_value": org_label,
        "template_id": "ZB-COM-014",
        "organization_name": organization_name,          # the ZB-COM-014 variable contract
    }, db=db, organization_id=organization_id, event_name="commercial.recovery_window_expired",
        event_id=f"recovery_window_expired:{organization_id}")


# ── §5.2 gap closure: Trial->paid conversion confirmation ─────────────────────

def send_trial_converted_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    plan_name: str,
    organization_id=None,
    db=None,
) -> bool:
    """Gap-closure: trial converted to a paid plan, confirmation sent.

    Sent by the self-service conversion sequence (Part 2, step 9) when a
    trialing/recovery subscription successfully converts to ACTIVE.
    """
    from app.config import settings as _settings

    billing_url = _settings.FRONTEND_URL.rstrip("/") + "/billing/plans"
    return send_approval_email(email, "product_update_notification.html", {
        "subject": f"Your Zoiko Billing subscription is now on {plan_name}",
        "preheader": f"Your trial for {organization_name} has been converted to {plan_name}.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"You're now on {plan_name}",
        "notification_body": f"The trial for {organization_name} has been converted to a paid subscription. Your plan is active and billing has started.",
        "primary_action_url": billing_url,
        "primary_action_label": "View billing",
        "fact_1_label": "Organization",
        "fact_1_value": organization_name,
        "fact_2_label": "Plan",
        "fact_2_value": plan_name,
        "template_id": "ZB-COM-015",
        "organization_name": organization_name,          # the ZB-COM-015 variable contract
        "plan_name": plan_name,
    }, db=db, organization_id=organization_id, event_name="commercial.trial_converted",
        event_id=f"trial_converted:{organization_id}:{plan_name}")


# ── ZB-COM-011: Past-due paid subscription suspension warning ─────────────────

def send_past_due_suspension_warning_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    days_overdue: int,
    amount_due: str,
    currency: str = "USD",
    organization_id=None,
    db=None,
    smtp_connection=None,
    plan_name: str = "",
    subscription_number: str = "",
) -> bool:
    """ZB-COM-011: Past-due suspension warning for paid subscriptions.

    T1 template: sent by the commercial dunning job before suspending a paid
    subscription that has been past-due for enough days. Copy matches catalog spec.

    smtp_connection (B4): pass a connection opened via
    open_bulk_smtp_connection() to reuse it across the sweep's candidate
    loop instead of a new SMTP connection per subscription. Omit it
    (default) for a normal one-off send.

    plan_name / subscription_number: past_due_notice.html renders both, so the
    dunning sweep supplies them from the subscription it is suspending. They
    are optional keyword arguments with empty defaults so existing callers keep
    working; when omitted the template shows a neutral placeholder rather than
    an unsubstituted {{token}}.
    """
    from app.config import settings as _settings
    pay_url = _settings.FRONTEND_URL.rstrip("/") + "/billing/payments"
    return send_approval_email(email, "past_due_notice.html", {
        "subject": f"Action required: Your Zoiko Billing subscription is {days_overdue} days past due",
        "preheader": f"Pay {currency} {amount_due} now to avoid suspension of {organization_name}.",
        "recipient_first_name": recipient_first_name or "there",
        "customer_name": organization_name,
        "plan_name": plan_name or "Your subscription",
        "subscription_number": subscription_number or "—",
        "days_overdue": days_overdue,
        "overdue_amount": amount_due,
        "currency": currency,
        "pay_url": pay_url,
        "template_id": "ZB-COM-011",
    }, db=db, organization_id=organization_id, event_name="commercial.past_due_suspension_warning",
       smtp_connection=smtp_connection,
        event_id=f"past_due_suspension:{organization_id}:{subscription_number}:{days_overdue}")


# ── Tier 2 Operational & Support Email Dispatches ────────────────────────────

def send_report_ready_email(
    email: str,
    recipient_first_name: str,
    report_name: str,
    report_url: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-RPT-001: Scheduled financial or audit report is ready for download (T2)."""
    from app.config import settings as _settings

    download_url = report_url or f"{_settings.FRONTEND_URL.rstrip('/')}/billing/reports"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Your scheduled report '{report_name}' is ready",
        "preheader": f"Download your {report_name} from Zoiko Billing.",
        "recipient_first_name": recipient_first_name or "there",
        "report_name": report_name,
        "notification_title": f"Your report '{report_name}' is ready",
        "notification_body": "Your scheduled report has finished generating and is ready to download. Reports are retained for the period set in your billing preferences.",
        "primary_action_url": download_url,
        "primary_action_label": "Download report",
        "fact_1_label": "Report",
        "fact_1_value": report_name,
        "template_id": "ZB-RPT-001",
    }, db=db, organization_id=organization_id, event_name="reports.scheduled_ready",
        event_id=f"report_ready:{organization_id}:{report_name}:{report_url}")


def send_support_ticket_updated_email(
    email: str,
    recipient_first_name: str,
    ticket_id: str,
    subject: str,
    status: str = "Updated",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-SUP-001: Support ticket status update (T2)."""
    from app.config import settings as _settings

    ticket_url = f"{_settings.FRONTEND_URL.rstrip('/')}/support/tickets"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Support Ticket #{ticket_id}: {subject} [{status}]",
        "preheader": f"Your support ticket #{ticket_id} has been updated.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Support ticket #{ticket_id} was updated",
        "notification_body": f"Your support ticket has moved to '{status}'. Our team will follow up if any action is needed from you.",
        "primary_action_url": ticket_url,
        "primary_action_label": "View ticket",
        "ticket_id": ticket_id,
        "fact_1_label": "Ticket",
        "fact_1_value": f"#{ticket_id}",
        "fact_2_label": "Status",
        "fact_2_value": status,
        "template_id": "ZB-SUP-001",
    }, db=db, organization_id=organization_id, event_name="support.ticket_updated",
        event_id=f"support_ticket:{organization_id}:{ticket_id}:{status}")


def send_service_maintenance_email(
    email: str,
    recipient_first_name: str,
    incident_title: str,
    scheduled_time: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-SUP-005: Service incident or scheduled maintenance notice (T2)."""
    from app.config import settings as _settings

    status_url = f"{_settings.FRONTEND_URL.rstrip('/')}/status"
    maintenance_window = f" (scheduled for {scheduled_time})" if scheduled_time else ""
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Maintenance Notice: {incident_title}",
        "preheader": f"Scheduled maintenance update for Zoiko Billing.",
        "recipient_first_name": recipient_first_name or "there",
        "incident_title": incident_title,
        "incident_public_title": incident_title,
        "notification_title": "Scheduled maintenance notice",
        "notification_body": f"We are performing maintenance to improve reliability. Affected window{maintenance_window}.",
        "primary_action_url": status_url,
        "primary_action_label": "View service status",
        "fact_1_label": "Incident",
        "fact_1_value": incident_title,
        "template_id": "ZB-SUP-005",
    }, db=db, organization_id=organization_id, event_name="support.service_maintenance",
        event_id=f"maintenance:{organization_id}:{incident_title}:{scheduled_time}")


# ── Tier 3 & Tier 4 Consent-Gated Email Dispatches ───────────────────────────

def send_demo_request_received_email(
    email: str,
    recipient_first_name: str,
    organization_id=None,
    db=None,
    *,
    demo_request_id,
) -> bool:
    """ZB-ACQ-001: Demo request received confirmation (T3 — consent-aware). One email per demo request: the key is the
    request's own id, so a retry of the same request is a duplicate and a new request sends."""
    from app.config import settings as _settings

    demo_url = f"{_settings.FRONTEND_URL.rstrip('/')}/demo"
    return send_approval_email(email, "product_update_notification.html", {
        "subject": "We received your Zoiko Billing demo request",
        "preheader": "Thank you for requesting a demo of Zoiko Billing.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": "We received your demo request",
        "notification_body": "Thanks for your interest in Zoiko Billing. A member of our team will follow up shortly to schedule a walkthrough.",
        "primary_action_url": demo_url,
        "primary_action_label": "Explore the product",
        "template_id": "ZB-ACQ-001",
    }, db=db, organization_id=organization_id, event_name="commercial.demo_requested",
        event_id=f"demo_request_received:{demo_request_id}")


def send_marketing_newsletter_email(
    email: str,
    recipient_first_name: str,
    campaign_title: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-MKT-001: Promotional newsletter / product announcement (T4 — REQUIRES EXPLICIT OPT-IN CONSENT)."""
    from app.config import settings as _settings

    updates_url = f"{_settings.FRONTEND_URL.rstrip('/')}/changelog"
    return send_approval_email(email, "product_update_notification.html", {
        "subject": f"Zoiko Billing Updates: {campaign_title}",
        "preheader": f"Latest features and updates: {campaign_title}.",
        "recipient_first_name": recipient_first_name or "there",
        "campaign_title": campaign_title,
        "notification_title": campaign_title,
        "notification_body": "Here is the latest from the Zoiko Billing team. You are receiving this because you opted in to product updates.",
        "primary_action_url": updates_url,
        "primary_action_label": "See what's new",
        "fact_1_label": "Campaign",
        "fact_1_value": campaign_title,
        "template_id": "ZB-MKT-001",
    }, db=db, organization_id=organization_id, event_name="marketing.newsletter",
        event_id=f"newsletter:{organization_id}:{campaign_title}")


def send_preference_updated_email(
    email: str,
    recipient_first_name: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-PRF-001: Email preference updated confirmation (T3 — consent-aware)."""
    from app.config import settings as _settings

    prefs_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/settings/notifications"
    return send_approval_email(email, "account_notification.html", {
        "subject": "Your email communication preferences have been updated",
        "preheader": "Confirmation of your updated communication settings.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": "Your notification preferences were updated",
        "notification_body": "We have saved the changes to your email communication preferences. Mandatory transactional messages such as invoices and payment receipts are sent regardless of these settings.",
        "primary_action_url": prefs_url,
        "primary_action_label": "Review preferences",
        "template_id": "ZB-PRF-001",
    }, db=db, organization_id=organization_id, event_name="preferences.updated",
        event_id=f"preference_updated:{organization_id}:{_occurrence_minute()}")


# ── Full Audit Gap Closure Dispatches (ZB-GAP-001..009) ───────────────────────

def send_tenant_subscription_cancelled_email(
    email: str,
    recipient_first_name: str,
    subscription_number: str,
    cancellation_reason: str = "",
    initiated_by: str = "Self-Service",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-001: Tenant subscription cancelled notification (T1)."""
    from app.config import settings as _settings

    billing_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/subscriptions"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Subscription {subscription_number} Has Been Cancelled",
        "preheader": f"Your subscription {subscription_number} was cancelled ({initiated_by}).",
        "recipient_first_name": recipient_first_name or "there",
        "subscription_number": subscription_number,
        "cancellation_reason": cancellation_reason,
        "initiated_by": initiated_by,
        "notification_title": f"Subscription {subscription_number} was cancelled",
        "notification_body": "This subscription is no longer active. Any usage recorded after the cancellation date will not be billed.",
        "primary_action_url": billing_url,
        "primary_action_label": "Manage subscriptions",
        "fact_1_label": "Subscription",
        "fact_1_value": subscription_number,
        "fact_2_label": "Reason",
        "fact_2_value": cancellation_reason or "None provided",
        "fact_3_label": "Cancelled by",
        "fact_3_value": initiated_by,
        "template_id": "ZB-GAP-001",
    }, db=db, organization_id=organization_id, event_name="subscription.cancelled",
        event_id=f"subscription_cancelled:{organization_id}:{subscription_number}")


def send_invoice_voided_email(
    email: str,
    customer_name: str,
    invoice_number: str,
    reason: str = "",
    organization_id=None,
    db=None,
    issuer: dict = None,              # issuing_company.issuer_branding(): the company that bills this customer
) -> bool:
    """ZB-GAP-002: Customer invoice voided notification (T1)."""
    from app.config import settings as _settings

    cta_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/invoices"
    # An empty reason is passed through as "": invoice_voided.html wraps the
    # reason block in a conditional, so a blank value drops the whole block
    # rather than rendering an empty "REASON" row.
    return send_approval_email(email, "invoice_voided.html", {
        **(issuer or {}),
        "subject": f"Notice: Invoice {invoice_number} Has Been Voided",
        "preheader": f"Invoice {invoice_number} is void and no longer requires payment.",
        "customer_name": customer_name,
        "recipient_first_name": customer_name,
        "invoice_number": invoice_number,
        "reason": reason or "",
        "cta_url": cta_url,
        "template_id": "ZB-GAP-002",
    }, db=db, organization_id=organization_id, event_name="invoice.voided",
        event_id=f"invoice_voided:{organization_id}:{invoice_number}")

def send_commercial_plan_changed_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    plan_name: str,
    change_type: str = "Update",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-003: Commercial platform plan changed notification (T1)."""
    from app.config import settings as _settings

    plans_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/plans"
    return send_approval_email(email, "product_update_notification.html", {
        "subject": f"Your Zoiko Billing Commercial Plan Has Been Updated ({plan_name})",
        "preheader": f"Plan change ({change_type}) applied for {organization_name}.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Your plan is now {plan_name}",
        "notification_body": f"A plan change has been applied to {organization_name}. Review the new entitlements and pricing for your subscription.",
        "primary_action_url": plans_url,
        "primary_action_label": "Review plan",
        "fact_1_label": "Organization",
        "fact_1_value": organization_name,
        "fact_2_label": "Plan",
        "fact_2_value": plan_name,
        "fact_3_label": "Change type",
        "fact_3_value": change_type,
        # Required by the ZB-GAP-003 variable contract; without them every
        # send failed validation and no plan-change email went out.
        "organization_name": organization_name,
        "plan_name": plan_name,
        "template_id": "ZB-GAP-003",
    }, db=db, organization_id=organization_id, event_name="commercial.plan_changed",
        event_id=f"plan_changed:{organization_id}:{plan_name}:{change_type}:{_occurrence_day()}")


def send_plan_version_published_digest_email(
    email: str,
    recipient_first_name: str,
    plan_name: str,
    version_number: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-004: New commercial plan version published digest (T1)."""
    from app.config import settings as _settings

    catalog_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/plans"
    return send_approval_email(email, "product_update_notification.html", {
        "subject": f"Notice: New Catalog Version Published for Plan '{plan_name}'",
        "preheader": f"Catalog version {version_number} published for plan {plan_name}.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"New catalog version for {plan_name}",
        "notification_body": f"Catalog version {version_number} has been published for {plan_name}. Review the updated pricing and entitlements.",
        "primary_action_url": catalog_url,
        "primary_action_label": "View catalog",
        "fact_1_label": "Plan",
        "fact_1_value": plan_name,
        "fact_2_label": "Version",
        "fact_2_value": str(version_number),
        "template_id": "ZB-GAP-004",
        "plan_name": plan_name,                          # the ZB-GAP-004 variable contract
    }, db=db, organization_id=organization_id, event_name="commercial.plan_version_published",
        event_id=f"plan_version_published:{plan_name}:{version_number}")


def send_entitlement_override_decided_email(
    email: str,
    recipient_first_name: str,
    override_id: int,
    status: str,
    reason: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-005: Entitlement override decision notification (T1)."""
    from app.config import settings as _settings

    overrides_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/entitlements/overrides"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Entitlement Override Request #{override_id} [{status.upper()}]",
        "preheader": f"Your entitlement override request has been {status}.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Entitlement override #{override_id} was {status}",
        "notification_body": "The access change for this request has now been applied. Review the decision details below.",
        "primary_action_url": overrides_url,
        "primary_action_label": "Review override",
        "fact_1_label": "Request",
        "fact_1_value": f"#{override_id}",
        "fact_2_label": "Decision",
        "fact_2_value": status,
        "fact_3_label": "Reason",
        "fact_3_value": reason or "No detail provided",
        "template_id": "ZB-GAP-005",
    }, db=db, organization_id=organization_id, event_name="override.decided",
        event_id=f"override_decided:{override_id}:{status}")


def send_org_lifecycle_changed_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    target_state: str,
    reason: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-006: Manual organization lifecycle transition notification (T0)."""
    from app.config import settings as _settings

    org_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/settings/organization"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Important Notice: Organization Status Updated to {target_state}",
        "preheader": f"Lifecycle status update for {organization_name}.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Organization status changed to {target_state}",
        "notification_body": f"The status of {organization_name} was updated by an administrator. This may affect who can sign in and what data is accessible.",
        "primary_action_url": org_url,
        "primary_action_label": "View organization",
        "fact_1_label": "Organization",
        "fact_1_value": organization_name,
        "fact_2_label": "New status",
        "fact_2_value": target_state,
        "fact_3_label": "Reason",
        "fact_3_value": reason or "Administrative update",
        "template_id": "ZB-GAP-006",
        "organization_name": organization_name,          # the ZB-GAP-006 variable contract
    }, db=db, organization_id=organization_id, event_name="organization.lifecycle_changed",
        event_id=f"org_lifecycle:{organization_id}:{target_state}:{_occurrence_day()}")


def send_user_role_changed_email(
    email: str,
    recipient_first_name: str,
    user_email: str,
    new_role: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-007: User role changed by admin notification (T1)."""
    from app.config import settings as _settings

    team_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/settings/team"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Your Role in Zoiko Billing Has Been Updated to {new_role}",
        "preheader": f"An administrator updated your account role to {new_role}.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Your role is now {new_role}",
        "notification_body": "An administrator changed the role assigned to your account. Your new permissions apply immediately across Zoiko Billing.",
        "primary_action_url": team_url,
        "primary_action_label": "Review team settings",
        "fact_1_label": "Account",
        "fact_1_value": user_email,
        "fact_2_label": "New role",
        "fact_2_value": new_role,
        "template_id": "ZB-GAP-007",
        "organization_name": _organization_display_name(organization_id, db),   # the ZB-GAP-007 variable contract
    }, db=db, organization_id=organization_id, event_name="user.role_changed_by_admin",
      event_id=_occurrence_id("user.role_changed_by_admin"))


def send_user_status_changed_email(
    email: str,
    recipient_first_name: str,
    user_email: str,
    status: str,
    reason: str = "",
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-008: User account status changed by admin notification (T0)."""
    from app.config import settings as _settings

    team_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/settings/team"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Security Alert: Your Zoiko Billing Account Status Is Now {status}",
        "preheader": f"Account status update for {user_email}.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Your account status is now {status}",
        "notification_body": "An administrator changed the status of your account. If you did not expect this, contact your organization administrator immediately.",
        "primary_action_url": team_url,
        "primary_action_label": "Review team settings",
        "fact_1_label": "Account",
        "fact_1_value": user_email,
        "fact_2_label": "New status",
        "fact_2_value": status,
        "fact_3_label": "Reason",
        "fact_3_value": reason or "Administrative action",
        "template_id": "ZB-GAP-008",
        "organization_name": _organization_display_name(organization_id, db),   # the ZB-GAP-008 variable contract
    }, db=db, organization_id=organization_id, event_name="user.status_changed_by_admin",
      event_id=_occurrence_id("user.status_changed_by_admin"))


def send_privileged_access_ended_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-GAP-009: Privileged support session exited notification (T0)."""
    from app.config import settings as _settings

    support_url = f"{_settings.FRONTEND_URL.rstrip('/')}/support"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Security Notice: Privileged support access session ended for {organization_name}",
        "preheader": "Support operator session has concluded.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": "Privileged support session ended",
        "notification_body": "A support operator's elevated access session to your organization has concluded and the access has been revoked. No action is required from you.",
        "primary_action_url": support_url,
        "primary_action_label": "Contact support",
        "fact_1_label": "Organization",
        "fact_1_value": organization_name,
        "template_id": "ZB-GAP-009",
        "organization_name": organization_name,          # the ZB-GAP-009 variable contract
    }, db=db, organization_id=organization_id, event_name="support.privileged_access_exited",
      event_id=_occurrence_id("support.privileged_access_exited"))


# ─────────────────────────────────────────────────────────────────────────────
# ZB-ONB-011  First invoice issued milestone
# ─────────────────────────────────────────────────────────────────────────────

def send_first_invoice_milestone_email(
    email: str,
    recipient_first_name: str,
    organization_name: str,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-ONB-011: once per organisation, when its first invoice is issued (billing/services/first_invoice.py)."""
    from app.config import settings as _settings

    dashboard_url = f"{_settings.FRONTEND_URL.rstrip('/')}/billing/invoices"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Congratulations — {organization_name} just issued its first invoice",
        "preheader": "Your first invoice is out — here's what to watch next.",
        "recipient_first_name": recipient_first_name or "there",
        "organization_name": organization_name,
        "notification_title": "Your first invoice is issued 🎉",
        "notification_body": (
            f"Great news, {recipient_first_name or 'there'}! {organization_name} has just issued its very first invoice. "
            "You can track payment status, send reminders, and manage all your invoices from the Invoices dashboard."
        ),
        "primary_action_url": dashboard_url,
        "primary_action_label": "View invoices",
        "template_id": "ZB-ONB-011",
    }, db=db, organization_id=organization_id, event_name="onboarding.first_invoice_issued",
        event_id=f"first_invoice:{organization_id}", async_send=True)      # issuing an invoice never waits for this one


# ─────────────────────────────────────────────────────────────────────────────
# ZB-PAY-021  Reconciliation exceptions detected
# ─────────────────────────────────────────────────────────────────────────────

def send_reconciliation_exception_email(
    email: str,
    recipient_first_name: str,
    exception_count: int,
    run_id: int,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-PAY-021: Fires when a reconciliation run surfaces one or more exceptions (T1 ops alert)."""
    from app.config import settings as _settings

    recon_url = f"{_settings.FRONTEND_URL.rstrip('/')}/super-admin/reconciliation/{run_id}"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Action required: {exception_count} reconciliation exception(s) detected",
        "preheader": f"{exception_count} payment reconciliation exception(s) need your review.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"{exception_count} reconciliation exception(s) detected",
        "notification_body": (
            f"The latest reconciliation run (Run #{run_id}) has flagged {exception_count} exception(s) "
            "that require manual review. These may indicate mismatches between your internal ledger "
            "and the payment processor records."
        ),
        "primary_action_url": recon_url,
        "primary_action_label": "Review exceptions",
        "fact_1_label": "Run ID",
        "fact_1_value": str(run_id),
        "fact_2_label": "Exceptions",
        "fact_2_value": str(exception_count),
        "template_id": "ZB-PAY-021",
    }, db=db, organization_id=organization_id, event_name="reconciliation.exceptions_detected",
        event_id=f"reconciliation_exception:{organization_id}:{run_id}")


# ─────────────────────────────────────────────────────────────────────────────
# ZB-PAY-022  Reconciliation run completed (clean)
# ─────────────────────────────────────────────────────────────────────────────

def send_reconciliation_completed_email(
    email: str,
    recipient_first_name: str,
    run_id: int,
    records_inspected: int = 0,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-PAY-022: Fires when a reconciliation run completes with zero exceptions (T1 ops confirmation)."""
    from app.config import settings as _settings

    recon_url = f"{_settings.FRONTEND_URL.rstrip('/')}/super-admin/reconciliation/{run_id}"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Reconciliation run #{run_id} completed — no exceptions found",
        "preheader": "All payment records are balanced. No action required.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": "Reconciliation completed successfully",
        "notification_body": (
            f"Reconciliation run #{run_id} has completed. {records_inspected} record(s) were inspected "
            "and no discrepancies were found between your internal ledger and payment processor records."
        ),
        "primary_action_url": recon_url,
        "primary_action_label": "View run report",
        "fact_1_label": "Run ID",
        "fact_1_value": str(run_id),
        "fact_2_label": "Records inspected",
        "fact_2_value": str(records_inspected),
        "template_id": "ZB-PAY-022",
    }, db=db, organization_id=organization_id, event_name="reconciliation.run_completed",
        event_id=f"reconciliation_completed:{organization_id}:{run_id}")


# ─────────────────────────────────────────────────────────────────────────────
# ZB-OPS-007  Integration failure threshold crossed
# ─────────────────────────────────────────────────────────────────────────────

def send_integration_failure_alert_email(
    email: str,
    recipient_first_name: str,
    integration_name: str,
    failure_count: int,
    attention_item_id: int,
    organization_id=None,
    db=None,
) -> bool:
    """ZB-OPS-007: Fires when an integration's failure count crosses the escalation threshold (T1 ops alert — internal ops channel)."""
    from app.config import settings as _settings

    ops_url = f"{_settings.FRONTEND_URL.rstrip('/')}/super-admin/attention/{attention_item_id}"
    return send_approval_email(email, "account_notification.html", {
        "subject": f"Integration alert: {integration_name} has exceeded the failure threshold",
        "preheader": f"{integration_name} has failed {failure_count} time(s) — immediate attention required.",
        "recipient_first_name": recipient_first_name or "there",
        "notification_title": f"Integration failure threshold crossed: {integration_name}",
        "notification_body": (
            f"The integration '{integration_name}' has recorded {failure_count} consecutive failure(s), "
            "crossing the escalation threshold. This item has been escalated in the Platform Operations "
            "dashboard and requires immediate review."
        ),
        "primary_action_url": ops_url,
        "primary_action_label": "Review in Ops dashboard",
        "fact_1_label": "Integration",
        "fact_1_value": integration_name,
        "fact_2_label": "Failure count",
        "fact_2_value": str(failure_count),
        "template_id": "ZB-OPS-007",
    }, db=db, organization_id=organization_id, event_name="ops.integration_failure_threshold_crossed",
        event_id=f"integration_failure:{organization_id}:{attention_item_id}:{failure_count}")
