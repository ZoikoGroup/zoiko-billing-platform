"""
core/email_domain.py
--------------------
Can this email domain receive mail at all? (BUG-39)

"name@ggg.com" is well formed and the domain is registered, but it publishes no
mail server and no address, so nothing sent there can ever arrive. Only DNS
shows that. The answer is "no" only when DNS says so clearly; a timeout or any
other lookup failure is treated as fine, so a network problem never blocks a
real address.
"""
import logging

_logger = logging.getLogger("app.email_domain")
_TIMEOUT_SECONDS = 3.0


def _records(domain: str, record_type: str):
    """The domain's records, [] when it publishes none, None when the domain
    does not exist. Raises when DNS could not answer."""
    import dns.resolver

    resolver = dns.resolver.Resolver()
    resolver.lifetime = _TIMEOUT_SECONDS
    try:
        return list(resolver.resolve(domain, record_type))
    except dns.resolver.NXDOMAIN:
        return None
    except dns.resolver.NoAnswer:
        return []


def domain_cannot_receive_email(domain: str) -> bool:
    try:
        mx = _records(domain, "MX")
        if mx is None:
            return True
        if mx:
            # RFC 7505: a single "." record means "this domain takes no mail".
            return all(str(r.exchange) == "." for r in mx)
        # RFC 5321: without MX records, mail goes to the domain's own address.
        return not _records(domain, "A") and not _records(domain, "AAAA")
    except Exception:  # noqa: BLE001 - fail open, see the module docstring
        _logger.warning("Email domain lookup failed; accepting the address", exc_info=True)
        return False


def require_deliverable_email(email: str | None) -> None:
    """Raise a 400 the form can show when mail to this address can't arrive."""
    if not email:
        return
    from app.core.exceptions import BadRequestException

    domain = email.rpartition("@")[2]
    if domain_cannot_receive_email(domain):
        raise BadRequestException(f"Email addresses at {domain} can't receive mail. Check the address and try again.")
