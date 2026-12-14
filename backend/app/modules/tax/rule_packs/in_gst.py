"""
app/modules/tax/rule_packs/in_gst.py
------------------------------------
India GST on domestic supplies of services (P1-4). Its own module so its code hash changes only
when this pack, or the shared domestic logic it builds on, changes.

Coverage (everything else is NOT_DETERMINED, never 0%):
  * seller entity established in India, buyer place of supply in India, INR, a standard-rated service;
  * the line carries a well-formed SAC (6 digits starting 99): without it, NOT_DETERMINED;
  * seller and place-of-supply states both known: same state = CGST + SGST (UTGST for a union territory
    without a legislature), different states = IGST.
Export, SEZ and OIDAR are refused with INDIA_EXPORT_/SEZ_/OIDAR_RULES_NOT_APPROVED (no rules approved yet; evidence slots in india_evidence.py).
Goods, composition and RCM are outside the pack (they need evidence the engine does not hold).

The pack holds no rate: it reads the published STANDARD rates of the components IN-CGST, IN-SGST, IN-UTGST
and IN-IGST from the registry. Fixture: INR 1,000.00 at 9% + 9% = 90.00 + 90.00, or IGST 18% = 180.00.
Place of supply is the recorded supply address (service location, else billing); using the buyer GSTIN
state for registered recipients (IGST Act s.12) is left for the Tax Lead's review.
"""
from decimal import Decimal

from app.modules.tax.engines import ComponentResult, EngineRequest, LineResult
from app.modules.tax.enums import RoundingMode, RoundingRule, TaxOutcome
from app.modules.tax.india_gst import check_hsn_sac, is_union_territory_without_legislature, state_code
from app.modules.tax.registry_service import RegistryReadService
from app.modules.tax.rule_packs.domestic import OUTSIDE, DomesticStandardRatedServicesPack


class IndiaGstDomesticServices(DomesticStandardRatedServicesPack):
    code = "IN-GST-DOMESTIC-SERVICES"
    version = "1"
    country = "IN"
    tax_type = "GST"
    component_code = "IN-IGST"            # unused directly; the split components are chosen per line
    currency = "INR"
    source_refs = ()
    summary = ("India GST on standard-rated services supplied by an Indian seller entity to a place of supply in "
               "India, priced in INR: CGST + SGST/UTGST within a state, IGST between states. Needs a SAC on the line.")
    rounding_rule = RoundingRule.PER_LINE
    rounding_mode = RoundingMode.HALF_UP

    @classmethod
    def coverage(cls) -> dict:
        data = super().coverage()
        data["registry_component"] = ["IN-CGST", "IN-SGST", "IN-UTGST", "IN-IGST"]
        data["requires"] = ["SAC on every line", "seller state", "place-of-supply state"]
        return data

    @staticmethod
    def _split(components: dict, seller: str, pos: str):
        """(component codes, label) for the supply."""
        if seller != pos:
            return ["IN-IGST"], "inter-state (IGST)"
        second = "IN-UTGST" if is_union_territory_without_legislature(seller) else "IN-SGST"
        return ["IN-CGST", second], f"intra-state (CGST + {second[3:]})"

    #: Supplies whose treatment the Tax Lead has not approved. They are refused with their own reason code so the
    #: Exceptions page can say why, instead of a generic "outside coverage". Never 0%, never IGST as a guess.
    SEZ, OIDAR, EXPORT = ("INDIA_SEZ_RULES_NOT_APPROVED", "INDIA_OIDAR_RULES_NOT_APPROVED",
                          "INDIA_EXPORT_RULES_NOT_APPROVED")

    @classmethod
    def _unapproved_supply(cls, request: EngineRequest):
        facts = request.facts or {}
        buyer = facts.get("buyer") or {}
        seller_country = (facts.get("seller_entity") or {}).get("country_code")
        billing = ((buyer.get("addresses") or {}).get("BILLING") or {}).get("country_code")
        supply = ((buyer.get("place_of_supply") or {}).get("address") or {}).get("country_code")
        buyer_countries = {c for c in (billing, supply) if c}
        evidence = {e.get("kind") for e in buyer.get("india_supply_evidence") or []}
        if "SEZ_AUTHORISATION" in evidence or "SEZ_BUYER_FLAG" in evidence:
            return cls.SEZ, "the buyer is recorded as a SEZ unit; SEZ supply rules are not approved"
        b2c = str(getattr(request.line.transaction_class, "value", request.line.transaction_class) or "").startswith("b2c")
        if seller_country and seller_country != "IN" and "IN" in buyer_countries and (b2c or "OIDAR_BUYER_STATUS" in evidence):
            return cls.OIDAR, "a foreign seller supplying a consumer in India (OIDAR); the rules are not approved"
        if seller_country == "IN" and buyer_countries and buyer_countries != {"IN"}:
            return cls.EXPORT, "an Indian seller supplying a buyer or place of supply outside India (export); the rules are not approved"
        return None

    def determine(self, request: EngineRequest) -> LineResult:
        unapproved = self._unapproved_supply(request)
        if unapproved:
            return LineResult.not_determined(unapproved[0], f"{self.code}: {unapproved[1]}. Nothing is calculated until the Tax Lead approves the rules.")
        reason = self._outside(request)
        if reason:
            return LineResult.not_determined(OUTSIDE, f"{self.code}: outside pack coverage: {reason}.")
        facts = request.facts or {}
        entry = next((l for l in facts.get("lines") or [] if l.get("line_id") == request.line.line_id), {}) or {}
        problem = check_hsn_sac(entry.get("hsn_sac"), True)
        if problem:
            return LineResult.not_determined(problem, f"{self.code}: the line needs a valid SAC ({problem}).")
        seller = state_code((facts.get("seller_entity") or {}).get("subdivision_code"))
        supply = (((facts.get("buyer") or {}).get("place_of_supply") or {}).get("address") or {})
        pos = state_code(supply.get("subdivision_code"))
        if seller is None or pos is None:
            return LineResult.not_determined(
                "STATE_UNRESOLVED", f"{self.code}: the seller state or the place-of-supply state is missing or unknown.")
        codes, label = self._split({}, seller, pos)
        activation = request.activations[0]
        rates = getattr(request, "rate_lookup", None) or RegistryReadService(request.db).lookup_rates
        lookup = rates(jurisdiction_id=activation.jurisdiction_id, tax_code=self.REGISTRY_TAX_CODE, as_of=request.tax_date)
        components = []
        for comp in codes:
            matches = [i for i in lookup["items"] if i["component_code"] == comp and i["product_scope"] in self.product_scopes]
            if len(matches) != 1 or Decimal(matches[0]["rate_percent"]) <= 0:
                return LineResult.not_determined(
                    "NO_APPROVED_RATE", f"{self.code}: no single positive published {comp} standard rate on "
                                        f"{request.tax_date.isoformat()}.")
            rate = matches[0]
            components.append(ComponentResult(
                component_code=comp, rate_percent=Decimal(rate["rate_percent"]), rate_source="REGISTRY",
                label=rate.get("component_name"), jurisdiction_id=activation.jurisdiction_id,
                tax_type_id=activation.tax_type_id, rate_version_id=rate["id"], activation_id=activation.id,
                reporting_code="STANDARD"))
        return LineResult(outcome=TaxOutcome.STANDARD, explanation_code="IN_GST_STANDARD_RATED_SERVICE",
                          components=components,
                          legal_reason=f"{self.code} {self.version}: {label}, SAC {entry.get('hsn_sac')}.")
