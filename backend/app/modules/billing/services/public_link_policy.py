"""UK Part B, B3: whether old-format public links ({id}.{hmac}) may be used at all.

Old invoice and quote links share one signature and say nothing about what they point at, so an old quote link for
id N would also open invoice N, which can belong to another tenant. They are therefore rejected unless
PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL holds a valid ISO date (YYYY-MM-DD) that is today or later. Empty or badly written
means rejected. The token itself is never logged."""
import logging
from datetime import date

from app.config import settings

logger = logging.getLogger(__name__)


def legacy_public_links_allowed() -> bool:
    raw = getattr(settings, "PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL", None)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return False
    if isinstance(raw, date):
        cutoff = raw
    else:
        try:
            cutoff = date.fromisoformat(str(raw).strip())
        except (TypeError, ValueError):
            logger.warning("PUBLIC_INVOICE_LEGACY_TOKEN_UNTIL is not a valid YYYY-MM-DD date; "
                           "old-format public links are rejected")
            return False
    return date.today() <= cutoff
