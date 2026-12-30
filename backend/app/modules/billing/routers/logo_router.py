"""Company logo as a file (item 312). Settings: the same people who may change billing settings, for their own organization only.
Public: one picture by its unguessable address, for emails and the pages a customer opens without an account."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_billing_admin
from app.core.exceptions import NotFoundException
from app.database import get_db
from app.modules.billing.services import logo_service

router = APIRouter(prefix="/api/v1/logos", tags=["🧾 Settings"])
public_router = APIRouter(prefix="/api/v1/public/logos", tags=["🧾 Settings"])
Kind = Literal["company", "invoice"]


class LogoResponse(BaseModel):
    url: Optional[str]
    width: Optional[int] = None
    height: Optional[int] = None
    size_bytes: Optional[int] = None
    trimmed: bool = False


@router.post("/{kind}", response_model=LogoResponse, summary="Upload or replace a logo (PNG or JPG, at most 1 MB)")
def upload_logo(kind: Kind, file: UploadFile = File(...), db: Session = Depends(get_db), user=Depends(get_current_billing_admin)):
    data = file.file.read(logo_service.MAX_BYTES + 1)            # never more than the limit into memory
    return logo_service.upload(db, user.organization_id, user.id, kind, data)


@router.delete("/{kind}", response_model=LogoResponse, summary="Remove a logo")
def remove_logo(kind: Kind, db: Session = Depends(get_db), user=Depends(get_current_billing_admin)):
    return logo_service.remove(db, user.organization_id, user.id, kind)


@public_router.get("/{token}", summary="A logo by its unguessable address", include_in_schema=False)
def public_logo(token: str, db: Session = Depends(get_db)):
    row = logo_service.by_token(db, token)
    if row is None:
        raise NotFoundException("Logo")
    return Response(content=row.content, media_type=row.media_type, headers={
        "Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff", "Content-Disposition": "inline",
        "Content-Security-Policy": "default-src 'none'", "Cross-Origin-Resource-Policy": "cross-origin", "X-Robots-Tag": "noindex"})
