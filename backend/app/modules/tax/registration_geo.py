"""
app/modules/tax/registration_geo.py
-----------------------------------
Country (ISO 3166-1 alpha-2) and state (ISO 3166-2) of a tax registration (UX decision 6, 15 Dec 2026).

The registration's `jurisdiction_id` stays the source of truth for every tax calculation and is never changed here.
`country_code` and `subdivision_code` are derived from that jurisdiction so screens can show and pick country and state.
A registration whose jurisdiction has no country (a supranational one, or missing reference data) is NOT guessed: it
is marked `geo_review = 'needs_review'` and listed for a person to look at.
"""
from typing import Optional, Tuple

REVIEW = "needs_review"

#: Shared by the additive migration and by tests. Plain SQL that works on PostgreSQL and SQLite.
BACKFILL_SQL = (
    """UPDATE entity_tax_registrations SET
         country_code = (SELECT j.country_code FROM tax_jurisdictions j WHERE j.id = entity_tax_registrations.jurisdiction_id),
         subdivision_code = (SELECT CASE WHEN j.country_code IS NOT NULL AND j.subdivision_code IS NOT NULL
                                         THEN j.country_code || '-' || j.subdivision_code END
                             FROM tax_jurisdictions j WHERE j.id = entity_tax_registrations.jurisdiction_id)
       WHERE country_code IS NULL""",
    f"""UPDATE entity_tax_registrations SET geo_review = '{REVIEW}' WHERE country_code IS NULL AND geo_review IS NULL""",
)


def geo_of(jurisdiction) -> Tuple[Optional[str], Optional[str]]:
    """(country, full ISO 3166-2 code) of a jurisdiction row; (None, None) when the jurisdiction has no country."""
    country = (getattr(jurisdiction, "country_code", None) or "").upper() or None
    suffix = (getattr(jurisdiction, "subdivision_code", None) or "").upper() or None
    if country is None:
        return None, None
    return country, (f"{country}-{suffix}" if suffix else None)


def backfill(connection) -> None:
    from sqlalchemy import text

    for statement in BACKFILL_SQL:
        connection.execute(text(statement))
