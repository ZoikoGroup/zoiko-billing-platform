"""A company logo uploaded as a file (item 312, 30 Dec 2026).

The picture is checked by its own bytes, decoded, trimmed and written again by this server, so nothing of the original file (metadata,
hidden data, a second format) is kept or served. It lives in organization_logos, one per organization and use, and its address goes
into the same Logo URL setting everything already reads: PDF, quotes, emails and the public pages.

The address holds a random 256-bit token, because a mail program or a customer without an account must be able to load it. Nobody can
work it out or list it, and inside the app an organization only ever reaches its own row."""
import hashlib
import logging
import secrets
from datetime import datetime, timezone
from io import BytesIO
from typing import Optional, Union

from sqlalchemy.orm import Session, object_session

from app.core import logo_address
from app.core.exceptions import BadRequestException, PayloadTooLargeException
from app.core.logo_address import token_of
from app.modules.billing.models import BillingAuditAction, OrganizationLogo

logger = logging.getLogger("zoiko_billing")

MAX_BYTES = 1024 * 1024
MAX_PIXELS = 25_000_000            # a small file can unpack into a huge picture
MAX_SIDE = 1200                    # plenty for print; keeps emails light
FIELDS = {"company": "logo_url", "invoice": "invoice_logo_url"}
WRONG_TYPE = "Choose a PNG or JPG picture. Other files, including SVG, can't be used as a logo."


def _format(data: bytes) -> Optional[str]:
    """What the file really is, from its first bytes. Its name and the browser's word for it are not looked at."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    return "JPEG" if data.startswith(b"\xff\xd8\xff") else None


def _trim(image):
    """The picture without its empty border (white or see-through), and whether something was cut off."""
    from PIL import Image

    rgba = image.convert("RGBA")
    on_white = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("L")
    box = on_white.point(lambda v: 255 if v < 245 else 0).getbbox()
    if box is None:
        # Nothing darker than the paper: a white logo on a see-through background would not show on a white invoice either.
        raise BadRequestException("This picture looks empty on white paper. Choose a logo with darker colours.")
    pad = max(2, round(max(box[2] - box[0], box[3] - box[1]) * 0.02))
    box = (max(0, box[0] - pad), max(0, box[1] - pad), min(image.width, box[2] + pad), min(image.height, box[3] + pad))
    trimmed = (box[2] - box[0]) * (box[3] - box[1]) < image.width * image.height * 0.9
    return (image.crop(box), True) if trimmed else (image, False)


def clean(data: bytes) -> dict:
    """The file as a picture this server wrote itself. Refuses anything that is not a readable PNG or JPG of at most 1 MB."""
    from PIL import Image, ImageOps

    if not data:
        raise BadRequestException("The file is empty.")
    if len(data) > MAX_BYTES:
        raise PayloadTooLargeException("The file is larger than 1 MB. Choose a smaller picture.")
    kind = _format(data)
    if kind is None:
        raise BadRequestException(WRONG_TYPE)
    try:
        image = Image.open(BytesIO(data), formats=[kind])
        if image.width * image.height > MAX_PIXELS:
            raise BadRequestException("The picture has too many pixels. Choose one of at most 5000 by 5000.")
        image.load()
        image = ImageOps.exif_transpose(image)
        image = image.convert("RGB" if kind == "JPEG" else "RGBA")
    except BadRequestException:
        raise
    except Exception:
        raise BadRequestException("The picture could not be read. It may be damaged: save it again as PNG or JPG.")
    image, trimmed = _trim(image)
    image.thumbnail((MAX_SIDE, MAX_SIDE))
    fresh = Image.new(image.mode, image.size)           # a new picture: only the pixels go along, no metadata
    fresh.paste(image)
    out = BytesIO()
    fresh.save(out, format=kind, **({"quality": 90, "optimize": True} if kind == "JPEG" else {"optimize": True}))
    content = out.getvalue()
    return {"content": content, "media_type": "image/jpeg" if kind == "JPEG" else "image/png", "width": fresh.width, "height": fresh.height,
            "size_bytes": len(content), "sha256": hashlib.sha256(content).hexdigest(), "trimmed": trimmed}


def address(row: OrganizationLogo) -> str:
    """The logo's public address (PUBLIC_API_URL, or FRONTEND_URL when that is empty). The token stays when a logo is replaced, so sent emails show the current one; the
    number after ?v= changes, so nobody keeps seeing the old picture from a cache."""
    return logo_address.full(f"{logo_address.PATH}{row.token}?v={row.sha256[:12]}")


def _own(db: Session, organization_id: int, kind: str) -> Optional[OrganizationLogo]:
    return db.query(OrganizationLogo).filter(OrganizationLogo.organization_id == organization_id, OrganizationLogo.kind == kind).first()


def _described(row: Optional[OrganizationLogo], url: Optional[str]) -> dict:
    """What the audit log keeps: which picture, never its secret address."""
    if row is not None:
        return {"logo": "uploaded picture", "sha256": row.sha256, "size_bytes": row.size_bytes, "width": row.width, "height": row.height}
    return {"logo": "link", "url": url} if url else {"logo": None}


def _audit(db: Session, organization_id: int, actor_id: int, kind: str, row_id: Optional[int], old: dict, new: dict) -> None:
    from app.modules.billing.services.audit_service import BillingAuditService

    BillingAuditService(db).log_no_commit(organization_id, actor_id, BillingAuditAction.UPDATE, "OrganizationLogo", row_id,
                                          old_values={"used_for": kind, **old}, new_values={"used_for": kind, **new})


def _forget_cached(organization_id: int) -> None:
    from app.core import cache_service

    cache_service.invalidate_billing_config(organization_id)


def status(db: Session, organization_id: int, kind: str) -> dict:
    """The logo in use, for this organization's own settings. An address that belongs to another organization's picture is not repeated."""
    from app.modules.billing.services import BillingConfigurationService

    url = getattr(BillingConfigurationService(db).get_configuration(organization_id), FIELDS[kind]) or None
    token, row = token_of(url), _own(db, organization_id, kind)
    if token is None:
        return {"uploaded": False, "url": url}
    if row is None or row.token != token:
        return {"uploaded": False, "url": None}
    return {"uploaded": True, "url": address(row), "width": row.width, "height": row.height, "size_bytes": row.size_bytes}


def upload(db: Session, organization_id: int, actor_id: int, kind: str, data: bytes) -> dict:
    from app.modules.billing.services import BillingConfigurationService

    picture = clean(data)
    trimmed = picture.pop("trimmed")
    config = BillingConfigurationService(db).get_configuration(organization_id)
    row = _own(db, organization_id, kind)
    before = _described(row, getattr(config, FIELDS[kind]))
    if row is None:
        row = OrganizationLogo(organization_id=organization_id, kind=kind, token=secrets.token_urlsafe(32))
        db.add(row)
    for key, value in picture.items():
        setattr(row, key, value)
    row.uploaded_by, row.uploaded_at = actor_id, datetime.now(timezone.utc)
    db.flush()
    setattr(config, FIELDS[kind], address(row))
    _audit(db, organization_id, actor_id, kind, row.id, before, _described(row, None))
    db.commit()
    _forget_cached(organization_id)
    return {"uploaded": True, "url": address(row), "width": row.width, "height": row.height, "size_bytes": row.size_bytes, "trimmed": trimmed}


def remove(db: Session, organization_id: int, actor_id: int, kind: str) -> dict:
    from app.modules.billing.services import BillingConfigurationService

    config = BillingConfigurationService(db).get_configuration(organization_id)
    row, url = _own(db, organization_id, kind), getattr(config, FIELDS[kind])
    if row is not None or url:
        _audit(db, organization_id, actor_id, kind, row.id if row else None, _described(row, url), _described(None, None))
        if row is not None:
            db.delete(row)
        setattr(config, FIELDS[kind], None)
        db.commit()
        _forget_cached(organization_id)
    return {"url": None}


def store_short(config) -> None:
    """Settings are being saved: a logo address that was saved in full before item 330 is written again in its short form."""
    from sqlalchemy.orm.attributes import flag_modified

    for field in FIELDS.values():
        if token_of(getattr(config, field, None)):
            flag_modified(config, field)


def drop_unused(db: Session, organization_id: int, actor_id: int, config) -> None:
    """After Settings was saved with another link, or reset: a picture nothing points to any more is deleted, and that is audited."""
    gone = False
    for kind, field in FIELDS.items():
        row, url = _own(db, organization_id, kind), getattr(config, field, None)
        # Its own token on a domain that is no longer in the settings still means this picture: never delete it for that.
        if row is not None and token_of(url) != row.token and f"{logo_address.PATH}{row.token}" not in (url or ""):
            _audit(db, organization_id, actor_id, kind, row.id, _described(row, None), _described(None, url))
            db.delete(row)
            gone = True
    if gone:
        db.commit()


def by_token(db: Session, token: str):
    """The picture behind an address: a logo in use, or one kept with an issued document (item 358)."""
    from app.modules.billing.document_snapshot_models import DocumentLogoFile

    return (db.query(OrganizationLogo).filter(OrganizationLogo.token == token).first()
            or db.query(DocumentLogoFile).filter(DocumentLogoFile.token == token).first())


def for_document(config, db: Optional[Session] = None) -> Union[bytes, str, None]:
    """The logo a PDF prints: the uploaded picture itself, read from this organization's own row, or the link that was typed. An
    issued document prints the picture it was issued with, and none when it had none (item 358)."""
    from app.modules.billing.services.issued_details import Issued

    saved = getattr(config, "issued_details", None)
    if isinstance(saved, Issued):
        return saved.logo_bytes()
    url = getattr(config, "invoice_logo_url", None) or getattr(config, "logo_url", None)
    token = token_of(url)
    organization_id = getattr(config, "organization_id", None)
    if token is None or organization_id is None:
        return url
    try:
        db = db or object_session(config)
    except Exception:
        db = None
    if db is None:
        return url
    row = by_token(db, token)
    return row.content if row is not None and row.organization_id == organization_id else None
