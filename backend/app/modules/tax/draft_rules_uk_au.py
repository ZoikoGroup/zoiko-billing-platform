"""Draft UK VAT and AU GST rule declarations for Tax Lead review (14 Dec 2026).

Draft prepared by engineering - not tax advice - pending Tax Lead review.

This is a REVIEW artifact, not an engine input. Nothing in the determination path imports it, so it can never change a
calculation (a test proves that). The native packs it describes (``GB-VAT-DOMESTIC-SERVICES`` and
``AU-GST-DOMESTIC-SERVICES``, GB versions 1 to 3, AU versions 1 and 2) already exist in ``rule_packs/``; they hold no rates, and they are
unusable until the Tax Lead publishes them through the maker-checker flow (RulePackService).

Every rule cites rows of ``docs/tax-implementation/sources/SOURCE_REGISTER.csv``. ``cited_value`` is copied only from a
row whose retrieval is VERIFIED; otherwise it is None (EMPTY) and the rule says which source to fetch. ``implemented_by``
says what in code enforces the rule today, or NOT_IMPLEMENTED (outside the pack: the line is NOT_DETERMINED, never 0%).
"""
from typing import List, Optional

STATUS = "DRAFT"
LABEL = "Draft prepared by engineering - not tax advice - pending Tax Lead review"
UK_PACK = "GB-VAT-DOMESTIC-SERVICES"
AU_PACK = "AU-GST-DOMESTIC-SERVICES"


def _r(id, market, topic, statement, cited_value, sources, implemented_by, note=""):
    return {"id": id, "market": market, "topic": topic, "statement": statement, "cited_value": cited_value,
            "sources": tuple(sources), "implemented_by": implemented_by, "status": STATUS, "reviewer": None, "note": note}


NI = "NOT_IMPLEMENTED"
DRAFT_RULES: List[dict] = [
    # ── United Kingdom ──
    _r("UK-R01", "GB", "standard rate", "Services in the standard-rated category are charged at the standard rate.", "20%",
       ["UK-01", "UK-02"], f"{UK_PACK} v1, v2, v3 (GENERAL -> STANDARD; the rate is a published registry row, never in code)",
       "Source quote: 'Standard rate | 20% | Most goods and services'; 20% since 4 January 2011."),
    _r("UK-R02", "GB", "reduced rate", "Services in the reduced-rated category are charged at the reduced rate.", "5%",
       ["UK-01", "UK-02"], f"{UK_PACK} v2, v3 (REDUCED)", "Which services qualify comes from UK-02; the Tax Lead assigns tax codes."),
    _r("UK-R03", "GB", "zero rate", "Services in the zero-rated category are zero-rated: 0% with a legal reason, not 'no tax'.", "0%",
       ["UK-01", "UK-02"], f"{UK_PACK} v2, v3 (ZERO_RATED, needs a published row that states 0)"),
    _r("UK-R04", "GB", "exempt", "Exempt services are exempt: a distinct outcome from zero-rated.", None,
       ["UK-02"], f"{UK_PACK} v2, v3 (EXEMPT, needs a published row that states 0)", "No rate; the category list is on UK-02."),
    _r("UK-R05", "GB", "place of supply, B2B", "B2B services: the place of supply is where the customer belongs.",
       "where the customer belongs", ["UK-06"], NI, "A UK seller to a non-UK business is outside this pack (NOT_DETERMINED). The Tax Lead decides the out-of-scope treatment and evidence."),
    _r("UK-R06", "GB", "place of supply, B2C", "B2C services: the place of supply is where the supplier belongs (general rule).",
       "where the supplier belongs", ["UK-06"], f"{UK_PACK} (UK seller, UK buyer only)", "The digital-services exception is UK-R08."),
    _r("UK-R07", "GB", "reverse charge, B2B", "The reverse charge applies to almost all B2B supplies of services except exempt supplies.",
       "almost all B2B services except exempt", ["UK-08"], NI, "Applies to the buyer of a cross-border supply; outside this pack."),
    _r("UK-R08", "GB", "digital services to consumers, location evidence", "EMPTY", None, ["UK-07"], NI,
       "Source not read (guessed URLs returned 404). Fetch Notice 741A section 14 and Notice 700 section 4.8.4."),
    _r("UK-R09", "GB", "pricing mode and rounding", "EMPTY", None, ["UK-04"],
       f"{UK_PACK}: PER_LINE / HALF_UP is an engineering PROPOSAL for the Tax Lead to confirm",
       "The Notice 700 rounding section (17.5) was only seen in a summary, not verbatim."),
    _r("UK-R10", "GB", "invoice field requirements", "EMPTY", None, ["UK-05"], NI,
       "Source not read. Fetch Notice 700/21 and list the required fields."),
    _r("UK-R11", "GB", "registration dependency", "A seller entity with no approved UK activation gets NOT_DETERMINED, never 0%.",
       None, ["UK-03"], f"{UK_PACK} (activation required) and the issuance gate", "Registration threshold GBP 90,000 is information only; the engine does not test turnover."),
    _r("UK-R12", "GB", "effective dates", "Rates and pack versions are effective-dated; the tax date selects the version.",
       "standard rate 20% from 4 January 2011", ["UK-01"], "registry rate versions and RulePackService (valid_from / valid_to)"),
    _r("UK-R13", "GB", "FX for VAT", "EMPTY", None, ["UK-09"], NI, "Source refused (403) and the old collection is withdrawn. Fetch the trade-tariff exchange rates page."),
    # ── Australia: the ATO refused every fetch, so no value is cited ──
    _r("AU-R01", "AU", "GST rate", "EMPTY", None, ["AU-01"], f"{AU_PACK} v1, v2 (rate comes from a published registry row)", "Fetch the ATO GST page."),
    _r("AU-R02", "AU", "B2C imported services and digital products (non-resident regime)", "EMPTY", None, ["AU-02"], NI,
       "Fetch the ATO page on GST on imported services and digital products."),
    _r("AU-R03", "AU", "B2B, GST-registered business customer", "EMPTY", None, ["AU-02"], NI, "Same source as AU-R02."),
    _r("AU-R04", "AU", "GST-free export of services", "EMPTY", None, ["AU-05"], f"{AU_PACK} v2 (GST_FREE row, only for domestic scope; exports are NOT_IMPLEMENTED)"),
    _r("AU-R05", "AU", "tax invoice requirements", "EMPTY", None, ["AU-03"], NI),
    _r("AU-R06", "AU", "registration threshold", "EMPTY", None, ["AU-04"], NI),
    _r("AU-R07", "AU", "rounding", "EMPTY", None, ["AU-06"], f"{AU_PACK}: engineering PROPOSAL for the Tax Lead to confirm", "URL itself unconfirmed."),
    _r("AU-R08", "AU", "FX for GST", "EMPTY", None, ["AU-07"], NI, "URL itself unconfirmed."),
    _r("AU-R09", "AU", "ABN rules and lookup", "EMPTY", None, ["AU-08", "AU-09"], "vendor kit for ABN Lookup (needs a GUID)"),
    _r("AU-R10", "AU", "registration dependency", "A seller entity with no approved AU activation gets NOT_DETERMINED, never 0%.",
       None, ["AU-04"], f"{AU_PACK} (activation required) and the issuance gate", "The threshold value itself is EMPTY."),
    _r("AU-R11", "AU", "effective dates", "Rates and pack versions are effective-dated; the tax date selects the version.", None,
       ["AU-01"], "registry rate versions and RulePackService (valid_from / valid_to)"),
]


def rules_for(market: str) -> List[dict]:
    return [r for r in DRAFT_RULES if r["market"] == market]


def open_questions() -> List[str]:
    return [f"{r['id']} {r['topic']}: value EMPTY, fetch {', '.join(r['sources'])}" for r in DRAFT_RULES if r["cited_value"] is None and r["statement"] == "EMPTY"]
