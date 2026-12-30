"""What a source row itself says about a rate (item 241, 30 Dec 2026): its place, a start date and the page. Read from the
words people wrote on the source (citation, document version, notes); a date is offered only when they name exactly one start
date. The rate itself is never read or suggested: the maker types it and a second person checks it."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundException

_MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sept?|Oct|Nov|Dec"
_DATE = rf"(\d{{4}}-\d{{2}}-\d{{2}}|\d{{1,2}}\s+(?:{_MONTHS})\.?\s+\d{{4}})"
_START = re.compile(rf"\b(?:effective(?:\s+date)?|in force|commence[sd]?|commencement|appl(?:y|ies)|with effect|start(?:s|ed|ing)?|"
                    rf"(?:increased|reduced|changed)\s+to\s+[\d.]+\s*%)\s*(?:date)?\s*[:,]?\s*(?:from|on|since|as of|as at)?\s*:?\s*{_DATE}", re.IGNORECASE)
_PAGE = re.compile(r"\b(?:pp?\.|pages?)\s*(\d+(?:\s*[-–]\s*\d+)?)", re.IGNORECASE)
_SECTION = re.compile(r"\b(?:ss?\.?|sections?|subsection)\s*(\d+[A-Za-z]*(?:-\d+)?(?:\(\w+\))*)", re.IGNORECASE)


def _date(text: str) -> Optional[date]:
    text = re.sub(r"\s+", " ", text.replace(".", "")).replace("Sept ", "Sep ")
    for shape in ("%Y-%m-%d", "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(text, shape).date()
        except ValueError:
            continue
    return None


def read(*texts: Optional[str]) -> dict:
    said = "\n".join(t for t in texts if t)
    days = sorted({d for d in (_date(m) for m in _START.findall(said)) if d is not None})
    pages, sections = list(dict.fromkeys(_PAGE.findall(said))), list(dict.fromkeys(_SECTION.findall(said)))
    where = ", ".join([f"section {s}" for s in sections[:3]] + [f"page {p}" for p in pages[:3]]) or None
    return {"valid_from": days[0].isoformat() if len(days) == 1 else None, "place": where,
            "date_note": None if len(days) == 1 else "This source records no start date. Enter it yourself." if not days
            else f"This source names {len(days)} start dates ({', '.join(d.isoformat() for d in days)}). Choose one yourself."}


def rate_hints(db: Session, revision_id: int) -> dict:
    from app.modules.tax.registry_models import TaxComponent, TaxLegalSourceRevision

    s = db.get(TaxLegalSourceRevision, revision_id)
    if s is None:
        raise NotFoundException("Legal source revision", revision_id)
    j = getattr(s.authority, "jurisdiction", None)
    parts = db.query(TaxComponent).filter(TaxComponent.jurisdiction_id == j.id, TaxComponent.is_active.is_(True)).order_by(TaxComponent.id).all() if j is not None else []
    return {"source_id": s.id, "reference": s.handoff_ref, "title": s.title, "citation": s.citation,
            "jurisdiction": {"id": j.id, "code": j.code, "name": j.name} if j is not None else None,
            "component_id": parts[0].id if len(parts) == 1 else None, **read(s.citation, s.document_version, s.internal_notes)}
