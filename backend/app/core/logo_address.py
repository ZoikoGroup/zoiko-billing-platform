"""The address of an uploaded logo (items 312 and 330).

The database keeps only the path with the token. The domain is added when the value is read, from PUBLIC_API_URL (or FRONTEND_URL when
that is empty), so a changed setting also corrects logos that were saved before it. Addresses that were saved in full are recognised by
their path, but only on a domain of ours: a link somebody typed to another site is never touched."""
import re
from typing import Optional
from urllib.parse import urlsplit

from sqlalchemy.types import String, TypeDecorator

PATH = "/api/v1/public/logos/"
_TOKEN = re.compile(re.escape(PATH) + r"([A-Za-z0-9_-]{20,64})")


def base_url() -> str:
    """Where the public reaches this API, without a slash at the end."""
    from app.config import settings

    return (settings.PUBLIC_API_URL.strip() or settings.FRONTEND_URL).rstrip("/")


def _our_hosts() -> set:
    """The hosts of both settings; with app.<domain> also api.<domain>, and the other way round."""
    from app.config import settings

    hosts = {(urlsplit(u.strip()).hostname or "").lower() for u in (settings.PUBLIC_API_URL, settings.FRONTEND_URL)} - {""}
    return hosts | {other + h[4:] for h in hosts for here, other in (("app.", "api."), ("api.", "app.")) if h.startswith(here)}


def _split(url: Optional[str]):
    """(token, query) of one of our own logo addresses, or None."""
    try:
        parts = urlsplit((url or "").strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    here = not parts.scheme and not parts.netloc
    if not here and (parts.scheme not in ("http", "https") or host not in _our_hosts()):
        return None
    m = _TOKEN.fullmatch(parts.path)
    return (m.group(1), parts.query) if m else None


def token_of(url: Optional[str]) -> Optional[str]:
    found = _split(url)
    return found[0] if found else None


def stored(url: Optional[str]) -> Optional[str]:
    """What the database keeps: the path only for a logo of ours, any other link as it is."""
    found = _split(url)
    return f"{PATH}{found[0]}" + (f"?{found[1]}" if found[1] else "") if found else url


def full(url: Optional[str]) -> Optional[str]:
    """What everybody reads: a logo of ours on the current public address, any other link as it is."""
    return base_url() + stored(url) if _split(url) else url


class LogoAddress(TypeDecorator):
    """A VARCHAR as before (no migration) that writes `stored` and reads `full`."""
    impl = String
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return stored(value)

    def process_result_value(self, value, dialect):
        return full(value)
