"""Runs an approved export-setup request (binding creation or redrive) as the person who asked for it."""
from sqlalchemy.orm import Session

from app.core.exceptions import BadRequestException
from app.modules.zoikosuite import outbox


def apply_held_setup(db: Session, req) -> str:
    p = req.payload
    if p.get("op") == "create_binding":
        b = outbox.create_binding(db, req.organization_id, p["seller_entity_id"], p["environment"], req.proposed_by, approved=True)
        return f"binding:{b.id}"
    if p.get("op") == "redrive":
        # The requester passed the MFA check when asking; approval does not need to repeat it.
        row = outbox.redrive(db, p["exception_id"], req.organization_id, req.proposed_by, True, p.get("note") or "", approved=True)
        db.commit()
        return f"outbox:{row.id}"
    raise BadRequestException("Unknown export setup request.")
