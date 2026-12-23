"""
app/modules/tax/rule_packs/gb_vat_v3.py
---------------------------------------
UK VAT on domestic services, version 3 (UK Part B, B5 and B6). Everything version 2 decides, decided the same way,
plus digital services sold within the UK:

  supply     registry product scope                    result
  SERVICES   GENERAL / REDUCED / ZERO_RATED / EXEMPT   as version 2 (a published registry row per treatment)
  DIGITAL    GENERAL                                   the published STANDARD row (business or consumer buyer)
  DIGITAL    REDUCED / ZERO_RATED / EXEMPT             NOT_DETERMINED (not reviewed for digital supplies)
  GOODS      any                                       NOT_DETERMINED (Northern Ireland goods included)

Coverage stays domestic: a UK-established seller entity, a buyer billed in GB, priced in GBP, one GB VAT
activation. A buyer without a verified VAT number is treated as a consumer (domestic: charged the same way).

Location (B6, VAT Notice 741A para 2.5, source UK-06): the UK includes Northern Ireland, and the Northern Ireland
arrangements cover goods only, so services and digital services to a Northern Ireland buyer (BT postcode) are
treated like the rest of the UK. The Channel Islands (Jersey, Guernsey) and Gibraltar are outside the UK for VAT
(the Isle of Man is inside it): a GB-country address whose postcode starts with JE, GY or GX is held. Any recorded buyer location in another country (shipping, service location or place of
supply) conflicts with the GB billing address and is held: the pack never chooses between conflicting evidence.

Versions 1 and 2 stay in code and in force for their dates; this module overrides nothing in them. Holds no rate.
"""
from typing import Optional

from app.modules.tax.engines import EngineRequest
from app.modules.tax.enums import RoundingMode, RoundingRule, SupplyCategory, TaxOutcome, TransactionClass
from app.modules.tax.rule_packs.treatments import TreatmentServicesPack

#: Postcode areas sometimes entered with country GB that are outside the UK for VAT (Notice 741A para 2.5): Jersey,
#: Guernsey (Channel Islands) and Gibraltar. The Isle of Man (IM) is treated as part of the UK and is not listed.
NOT_UK_POSTCODE_AREAS = ("JE", "GY", "GX")


def _postcode_area(postal_code) -> str:
    return "".join(str(postal_code or "").split()).upper()


class UkVatDomesticServicesV3(TreatmentServicesPack):
    code = "GB-VAT-DOMESTIC-SERVICES"
    version = "3"
    country = "GB"
    tax_type = "VAT"
    component_code = "GB-VAT"
    currency = "GBP"
    source_refs = ("S11", "UK-04", "UK-06")
    summary = ("UK VAT on services and digital services supplied by a UK-established seller entity to a buyer "
               "billed in the UK (Northern Ireland and the Isle of Man included, the Channel Islands and Gibraltar excluded), priced in GBP. "
               "Services: standard, reduced, zero-rated and exempt, each only where a published registry row "
               "exists. Digital services: standard rate only. Goods and conflicting location evidence are held.")
    rounding_rule = RoundingRule.PER_LINE
    rounding_mode = RoundingMode.HALF_UP
    supply_categories = frozenset({SupplyCategory.SERVICES, SupplyCategory.DIGITAL})
    transaction_classes = frozenset({TransactionClass.B2B_SERVICES, TransactionClass.B2C_SERVICES,
                                     TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL})
    treatments = {
        "GENERAL": ("STANDARD", TaxOutcome.STANDARD, "STANDARD", True),
        "REDUCED": ("REDUCED", TaxOutcome.REDUCED, "REDUCED", True),
        "ZERO_RATED": ("ZERO_RATED", TaxOutcome.ZERO_RATED, "ZERO_RATED", False),
        "EXEMPT": ("EXEMPT", TaxOutcome.EXEMPT, "EXEMPT", False),
    }
    #: Registry product scopes a DIGITAL line may have.
    digital_scopes = frozenset({"GENERAL"})

    @classmethod
    def coverage(cls) -> dict:
        data = super().coverage()
        data["digital_registry_product_scopes"] = sorted(cls.digital_scopes)
        data["location"] = ("GB billing address; Northern Ireland included for services; JE/GY/GX postcodes and "
                            "any buyer location recorded in another country are NOT_DETERMINED")
        return data

    def _outside(self, request: EngineRequest) -> Optional[str]:
        line = request.line
        if line.supply_category == SupplyCategory.GOODS:
            return "goods are not covered (Northern Ireland goods follow separate rules and are never assumed)"
        reason = super()._outside(request)
        if reason:
            return reason
        scope = (line.registry_product_scope or "").upper()
        if line.supply_category == SupplyCategory.DIGITAL and scope not in self.digital_scopes:
            return (f"tax code {line.tax_code} is a {scope.lower().replace('_', '-') or 'unclassified'} digital "
                    f"service; only standard-rated digital services are covered")
        return self._location_conflict(request)

    def _location_conflict(self, request: EngineRequest) -> Optional[str]:
        buyer = (request.facts or {}).get("buyer") or {}
        addresses = buyer.get("addresses") or {}
        place = (buyer.get("place_of_supply") or {}).get("address")
        recorded = [(role, a) for role, a in addresses.items() if a] + ([("PLACE_OF_SUPPLY", place)] if place else [])
        for role, a in recorded:
            country = (a.get("country_code") or "").upper()
            label = role.lower().replace("_", " ")
            if country and country != self.country:
                return (f"the buyer's {label} address is in {country} but the billing address is in "
                        f"{self.country}: conflicting location evidence")
            if country == self.country and _postcode_area(a.get("postal_code")).startswith(NOT_UK_POSTCODE_AREAS):
                return (f"the buyer's {label} postcode is in the Channel Islands or Gibraltar, which are outside "
                        f"the UK for VAT (entered with country {self.country})")
        return None
