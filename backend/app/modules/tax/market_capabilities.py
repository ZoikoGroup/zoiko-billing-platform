"""
app/modules/tax/market_capabilities.py
--------------------------------------
Market capability registry (spec 04 s7.1, Task 13). Extends the certification register; it adds no new store.

Every country is CATALOGUED by default, for every capability, so nothing is live unless the certification register
says so. A capability's state in a country is derived from the register's scopes (country, seller, scenario, route,
pack version) and their state and switched-on flags; nothing here can raise a state, and an absent scope is catalogued.

Capabilities and the register flag that governs them:
  signup, own_fee_billing  no register flag yet: always catalogued (nothing certifies them today)
  tenant_manual_invoicing  TENANT_MANAGED
  automated_tax            TAX_NATIVE or TAX_PROVIDER
  e_invoicing              E_INVOICE
  return_export            REPORTING
  payments                 PAYMENTS
States: catalogued < sandbox < pilot_approved < live_approved, and suspended (a SUSPENDED scope; never hidden behind
another scope's better state: both are returned). Approved means the register's gates are signed by people; this
module never signs anything.
"""
from collections import Counter
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

CATALOGUED, SANDBOX, PILOT_APPROVED, LIVE_APPROVED, SUSPENDED = (
    "catalogued", "sandbox", "pilot_approved", "live_approved", "suspended")
STATES = (CATALOGUED, SANDBOX, PILOT_APPROVED, LIVE_APPROVED, SUSPENDED)
_RANK = {CATALOGUED: 0, SANDBOX: 1, PILOT_APPROVED: 2, LIVE_APPROVED: 3}

#: capability -> register flags (by flag column suffix) that govern it. Empty: not governed by the register yet.
CAPABILITIES: Dict[str, tuple] = {
    "signup": (),
    "own_fee_billing": (),
    "tenant_manual_invoicing": ("tenant_managed",),
    "automated_tax": ("tax_native", "tax_provider"),
    "e_invoicing": ("e_invoice",),
    "return_export": ("reporting",),
    "payments": ("payments",),
}

#: register scope state -> registry state
_SCOPE_STATE = {"inventory": CATALOGUED, "build_ready": SANDBOX, "tested": SANDBOX, "certified": PILOT_APPROVED,
                "pilot_live": PILOT_APPROVED, "live": LIVE_APPROVED, "blocked": CATALOGUED, "suspended": SUSPENDED}

#: ISO 3166-1 alpha-2, officially assigned codes.
COUNTRIES = tuple("""AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR BS BT
BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ EC EE EG EH ER ES ET FI FJ FK FM
FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO
JP KE KG KH KI KM KN KP KR KW KY KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU
MV MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RU RW SA SB SC
SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA
VC VE VG VI VN VU WF WS YE YT ZA ZM ZW""".split())


def _country(jurisdiction_code: str) -> str:
    return (jurisdiction_code or "").split("-")[0].upper()


def _sub(jurisdiction_code: str) -> Optional[str]:
    parts = (jurisdiction_code or "").split("-", 1)
    return parts[1].upper() if len(parts) == 2 and parts[1] else None


def _state_of(scope) -> str:
    return _SCOPE_STATE.get(getattr(scope.state, "value", str(scope.state)).lower(), CATALOGUED)


def _flag_on(scope, flag: str) -> bool:
    return bool(getattr(scope, f"flag_{flag}", False))


def _capability_view(scopes: list, flags: tuple) -> dict:
    """Best state among the scopes that switch this capability on, any suspension, and counts per state."""
    if not flags:
        return {"state": CATALOGUED, "suspended": False, "by_state": {CATALOGUED: 0}, "basis": "not governed by the register"}
    counts: Counter = Counter()
    for s in scopes:
        st = _state_of(s)
        # a suspended scope has its flags dropped by the register, so suspension is judged on the scope, not the flag
        if st == SUSPENDED or any(_flag_on(s, f) for f in flags):
            counts[st] += 1
    live = [st for st in counts if st in _RANK]
    best = max(live, key=_RANK.get) if live else CATALOGUED
    return {"state": best, "suspended": counts.get(SUSPENDED, 0) > 0, "by_state": dict(counts),
            "basis": "register scopes" if counts else "no register scope"}


def build(db: Session, country: Optional[str] = None) -> List[dict]:
    """The registry: one row per country, every capability, with its derived state. Catalogued unless the register says
    otherwise. `country` limits the result to one country code."""
    from app.modules.tax.certification_models import TaxCertificationScope

    wanted = country.upper() if country else None
    by_country: Dict[str, list] = {}
    for s in db.query(TaxCertificationScope).all():
        by_country.setdefault(_country(s.jurisdiction_code), []).append(s)
    codes = [wanted] if wanted else sorted(set(COUNTRIES) | set(by_country))
    out = []
    for code in codes:
        scopes = by_country.get(code, [])
        out.append({"country": code, "catalogued_country": code in COUNTRIES,
                    "subjurisdictions": sorted({x for x in (_sub(s.jurisdiction_code) for s in scopes) if x}),
                    "capabilities": {cap: _capability_view(scopes, flags) for cap, flags in CAPABILITIES.items()}})
    return out


def public_view(row: dict) -> dict:
    """What a tenant may see: states only, no scope counts, sellers or releases."""
    return {"country": row["country"],
            "capabilities": {cap: {"state": v["state"], "suspended": v["suspended"]}
                             for cap, v in row["capabilities"].items()}}
