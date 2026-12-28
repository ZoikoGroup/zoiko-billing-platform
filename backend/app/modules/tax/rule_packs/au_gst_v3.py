"""
app/modules/tax/rule_packs/au_gst_v3.py
---------------------------------------
Australian GST on domestic services, version 3 (Australia pilot, 28 Dec 2026). DRAFT for the Tax Lead. Everything
version 2 decides, decided the same way, plus digital services (such as SaaS) sold within Australia:

  supply     registry product scope              result
  SERVICES   GENERAL / GST_FREE / INPUT_TAXED    as version 2 (a published registry row per treatment)
  DIGITAL    GENERAL                             the published STANDARD row (business or consumer buyer)
  DIGITAL    GST_FREE / INPUT_TAXED              NOT_DETERMINED (not reviewed for digital supplies)
  GOODS      any                                 NOT_DETERMINED

Coverage is domestic only: an Australian seller entity, a buyer billed in Australia, priced in AUD, one AU GST activation.
A GST-registered buyer is charged the same way as a consumer.

Rate: never in code. The published registry row rests on GST Act s 9-70 (AU-10, Vol 1 p.56): "The amount of GST on a
*taxable supply is 10% of the *value of the taxable supply."

Rounding: PER_DOCUMENT, HALF_UP. GST Act s 9-90(2)(a) (AU-10, Vol 1 p.59): "(i) working out the GST on each of the
supplies (without rounding the amounts to the nearest cent); and (ii) adding the amounts together and, if the total is an
amount that includes a fraction of a cent, rounding it to the nearest cent (rounding 0.5 cents upwards)". The ATO calls it
the total invoice rule (AU-06, file AU-03 p.3): "total and then round GST for each taxable sale to the nearest cent
(rounding 0.5 cents upwards)." The Act also allows a per-line method; which one is used is the supplier's choice
(s 9-90(3)), for the Tax Lead to confirm.

Location: GST applies in the indirect tax zone, which "does not include ... the external Territories" (s 195-1, AU-10,
Vol 2 p.210). The ATO names "Norfolk Island, Christmas Island and the Cocos (Keeling) Islands" as examples (AU-05 p.9). An
address there entered with country AU is held, never given 0%: whether such a sale is GST-free is not decided here. The
sources give no full list of territories and no postcodes: the postcodes below only recognise an address, come from the
postal service and not from a tax source, and are for the Tax Lead to confirm. Any buyer location recorded in another
country conflicts with the AU billing address and is held.

Versions 1 and 2 stay in code; this module overrides nothing in them. Holds no rate.
"""
from typing import Optional

from app.modules.tax.engines import EngineRequest
from app.modules.tax.enums import RoundingMode, RoundingRule, SupplyCategory, TaxOutcome, TransactionClass
from app.modules.tax.rule_packs.treatments import TreatmentServicesPack

#: External territories named by the source (AU-05 p.9), as they appear in the town or city of an address.
EXTERNAL_TERRITORY_NAMES = ("NORFOLK ISLAND", "CHRISTMAS ISLAND", "COCOS", "KEELING")
#: Their postcodes (address recognition only, not a tax value): Norfolk, Christmas, Cocos (Keeling).
EXTERNAL_TERRITORY_POSTCODES = frozenset({"2899", "6798", "6799"})


class AuGstDomesticServicesV3(TreatmentServicesPack):
    code = "AU-GST-DOMESTIC-SERVICES"
    version = "3"
    country = "AU"
    tax_type = "GST"
    component_code = "AU-GST"
    currency = "AUD"
    source_refs = ("S16", "AU-05", "AU-06", "AU-10")
    summary = ("Australian GST on services and digital services supplied by an Australian seller entity to a buyer billed "
               "in Australia (external territories excluded), priced in AUD. Services: taxable, GST-free and input-taxed, "
               "each only where a published registry row exists. Digital services: taxable only. Goods, buyers outside "
               "Australia, other currencies and conflicting location evidence are held.")
    rounding_rule = RoundingRule.PER_DOCUMENT
    rounding_mode = RoundingMode.HALF_UP
    supply_categories = frozenset({SupplyCategory.SERVICES, SupplyCategory.DIGITAL})
    transaction_classes = frozenset({TransactionClass.B2B_SERVICES, TransactionClass.B2C_SERVICES,
                                     TransactionClass.B2B_DIGITAL, TransactionClass.B2C_DIGITAL})
    treatments = {
        "GENERAL": ("STANDARD", TaxOutcome.STANDARD, "STANDARD", True),
        "GST_FREE": ("GST_FREE", TaxOutcome.ZERO_RATED, "GST_FREE", False),
        "INPUT_TAXED": ("INPUT_TAXED", TaxOutcome.EXEMPT, "INPUT_TAXED", False),
    }
    #: Registry product scopes a DIGITAL line may have.
    digital_scopes = frozenset({"GENERAL"})

    @classmethod
    def coverage(cls) -> dict:
        data = super().coverage()
        data["digital_registry_product_scopes"] = sorted(cls.digital_scopes)
        data["location"] = ("AU billing address inside the indirect tax zone; Norfolk Island, Christmas Island and Cocos "
                            "(Keeling) Islands addresses and any buyer location in another country are NOT_DETERMINED")
        return data

    def _outside(self, request: EngineRequest) -> Optional[str]:
        line = request.line
        if line.supply_category == SupplyCategory.GOODS:
            return "goods are not covered"
        reason = super()._outside(request)
        if reason:
            return reason
        scope = (line.registry_product_scope or "").upper()
        if line.supply_category == SupplyCategory.DIGITAL and scope not in self.digital_scopes:
            return (f"tax code {line.tax_code} is a {scope.lower().replace('_', '-') or 'unclassified'} digital "
                    f"service; only taxable digital services are covered")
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
            if country == self.country and self.is_external_territory(a):
                return (f"the buyer's {label} address is in an external territory (Norfolk Island, Christmas Island or the "
                        f"Cocos (Keeling) Islands), which is outside the indirect tax zone for GST (entered with country "
                        f"{self.country})")
        return None

    @staticmethod
    def is_external_territory(address: dict) -> bool:
        postcode = "".join(str(address.get("postal_code") or "").split())
        city = " ".join(str(address.get("city") or "").upper().split())
        return postcode in EXTERNAL_TERRITORY_POSTCODES or any(n in city for n in EXTERNAL_TERRITORY_NAMES)
