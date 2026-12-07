"""
app/modules/tax/source_parsers.py
---------------------------------
Optional parser plugins for monitored sources (ZB-TAX-ARCH-001 Phase 8
PR 5). A parser reads a changed source's normalized text and may propose
staged rates. Proposals enter the normal Phase 1 pipeline as drafts with
origin OFFICIAL_FEED: they still need validation, a submitter and a
different publisher. A parser never publishes anything.

P2-1 registers three rate parsers (HMRC S11, ATO S16, CRA S12). They read normalized source text
(recorded fixtures in tests; the monitor feeds them fetched text) and only run while the source has an
ACTIVE licence record. Anything ambiguous, malformed or out of range yields no proposal (fail closed).
"""
import logging
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

logger = logging.getLogger("zoiko_billing.tax.source_parsers")


@dataclass
class ProposedRate:
    component_id: int
    tax_code: str
    rate_percent: Decimal
    valid_from: date
    source_revision_id: int
    valid_to: Optional[date] = None
    supersedes_rate_version_id: Optional[int] = None



@dataclass
class ParsedRate:
    """A rate read from text, by component code; stage_proposals resolves the component and the
    source revision from the registry (a parser has no database)."""
    component_code: str
    rate_percent: Decimal
    valid_from: date


class SourceParser(ABC):
    #: A parser that needs a licence record refuses to run without an ACTIVE one (P2-1).
    requires_licence: bool = False

    @abstractmethod
    def parse(self, monitor, text: str) -> list:
        """ProposedRate or ParsedRate items read from the source's normalized text."""


MONTHS = {m: i for i, m in enumerate(
    ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"), 1)}
_DATE = r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})"
MAX_STANDARD_RATE = Decimal("30")


def parse_date(day: str, month: str, year: str) -> Optional[date]:
    m = MONTHS.get(month.lower())
    if m is None:
        return None
    try:
        return date(int(year), m, int(day))
    except ValueError:
        return None


class _LineRateParser(SourceParser):
    """One line per component: '<label>: <rate>% effective <d Month yyyy>'. A component is proposed
    only when exactly one line states it and the rate and date are well formed."""
    requires_licence = True
    #: component code -> regex for the line label (anchored at the start of a line)
    labels: dict = {}

    def parse(self, monitor, text: str) -> list:
        out = []
        for code, label in self.labels.items():
            pattern = re.compile(rf"^{label}\s*:\s*(\d{{1,2}}(?:\.\d{{1,4}})?)\s*%\s*,?\s*effective(?: from)?\s+{_DATE}\s*\.?\s*$",
                                 re.I | re.M)
            hits = pattern.findall(text or "")
            if len(hits) != 1:
                continue
            rate, d, mo, y = hits[0]
            valid_from, value = parse_date(d, mo, y), Decimal(rate)
            if valid_from is None or not (0 < value <= MAX_STANDARD_RATE):
                continue
            out.append(ParsedRate(component_code=code, rate_percent=value, valid_from=valid_from))
        return out


class HmrcVatRateParser(_LineRateParser):
    labels = {"GB-VAT": r"Standard rate of VAT"}


class AtoGstRateParser(_LineRateParser):
    labels = {"AU-GST": r"Rate of GST"}


class CraGstHstRateParser(_LineRateParser):
    labels = {"CA-GST": r"GST", "CA-ON-HST": r"HST Ontario", "CA-NB-HST": r"HST New Brunswick",
              "CA-NL-HST": r"HST Newfoundland and Labrador", "CA-NS-HST": r"HST Nova Scotia",
              "CA-PE-HST": r"HST Prince Edward Island"}


#: handoff_ref -> SourceParser.
SOURCE_PARSERS: dict = {"S11": HmrcVatRateParser(), "S16": AtoGstRateParser(), "S12": CraGstHstRateParser()}


def _resolve(db, monitor, item):
    """(component_id, source_revision_id, supersedes id, skip reason) for a ParsedRate."""
    from app.modules.tax.enums import RateVersionStatus
    from app.modules.tax.registry_models import TaxComponent, TaxLegalSourceRevision, TaxRateVersion

    component = db.query(TaxComponent).filter(TaxComponent.code == item.component_code).first()
    if component is None:
        return None, None, None, "unknown component"
    source = (db.query(TaxLegalSourceRevision).filter(TaxLegalSourceRevision.handoff_ref == monitor.handoff_ref)
              .order_by(TaxLegalSourceRevision.id.desc()).first())
    if source is None:
        return None, None, None, "source not in the register"
    current = (db.query(TaxRateVersion).filter(
        TaxRateVersion.component_id == component.id, TaxRateVersion.tax_code == "STANDARD",
        TaxRateVersion.product_scope == "GENERAL", TaxRateVersion.status == RateVersionStatus.ACTIVE,
        TaxRateVersion.valid_to.is_(None)).order_by(TaxRateVersion.valid_from.desc()).first())
    if current is not None:
        if current.rate_percent == item.rate_percent:
            return None, None, None, "rate unchanged"
        if item.valid_from <= current.valid_from:
            return None, None, None, "not newer than the published rate"
    return component.id, source.id, current.id if current else None, None


def stage_proposals(db, monitor, text: str) -> list:
    """Stage a registered parser's proposals as OFFICIAL_FEED drafts."""
    from app.modules.tax.enums import RateKind, StagingOrigin
    from app.modules.tax.registry_models import TaxRateStaging
    from app.modules.tax.registry_service import TaxRegistryPipeline
    from app.modules.tax.source_licence_service import licence_for, require_active_licence

    ref = (monitor.handoff_ref or "").strip().upper()
    parser = SOURCE_PARSERS.get(ref)
    if parser is None:
        return []
    licence = licence_for(db, ref)
    if getattr(parser, "requires_licence", False):
        problem = require_active_licence(db, ref)
        if problem:
            logger.warning("Parser for %s not run: %s", ref, problem)
            return []
    staged = []
    for p in parser.parse(monitor, text):
        notes = None
        if isinstance(p, ParsedRate):
            component_id, revision_id, supersedes, skip = _resolve(db, monitor, p)
            if skip:
                logger.info("Parser for %s skipped %s: %s", ref, p.component_code, skip)
                continue
            key = f"parser:{ref}:{p.component_code}:{p.rate_percent}:{p.valid_from.isoformat()}"
            if db.query(TaxRateStaging.id).filter(TaxRateStaging.external_ref == key).first() is not None:
                continue
            notes = (f"Parsed from the monitored source {ref}"
                     + (f" under licence from {licence.licensor} ({licence.terms_url}): {licence.attribution_text}"
                        if licence else ""))
            p = ProposedRate(component_id=component_id, tax_code="STANDARD", rate_percent=p.rate_percent,
                             valid_from=p.valid_from, source_revision_id=revision_id,
                             supersedes_rate_version_id=supersedes)
            external_ref = key
        else:
            external_ref = None
        staged.append(TaxRegistryPipeline(db).stage(
            actor_id=None, origin=StagingOrigin.OFFICIAL_FEED, component_id=p.component_id, tax_code=p.tax_code,
            rate_kind=RateKind.STANDARD, rate_percent=p.rate_percent, valid_from=p.valid_from, valid_to=p.valid_to,
            source_revision_id=p.source_revision_id, owner="Source monitor parser",
            supersedes_rate_version_id=p.supersedes_rate_version_id, external_ref=external_ref,
            reviewer_notes=notes))
    logger.info("Parser for %s staged %s draft rate(s)", ref, len(staged))
    return staged
