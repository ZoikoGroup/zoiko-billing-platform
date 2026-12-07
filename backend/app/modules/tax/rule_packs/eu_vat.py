"""
app/modules/tax/rule_packs/eu_vat.py
------------------------------------
EU cross-border VAT packs (P2-3). Both are cross-border only (seller and buyer in different Member
States); anything else is NOT_DETERMINED, never 0%, never a guess.

  EU-OSS-B2C-DIGITAL      B2C digital services: VAT of the BUYER's Member State (Union OSS destination
                          rule), standard rate read from the registry component "<CC>-VAT". The seller's
                          OSS enablement is the approved activation in the buyer's Member State.
                          Needs a resolved consumer (an unresolved buyer is refused: it might be a
                          business and then the reverse charge applies instead).
  EU-B2B-REVERSE-CHARGE   B2B services and digital services: reverse charge (tax 0.00, outcome
                          REVERSE_CHARGE) ONLY when the buyer has a tax ID with status VERIFIED by VIES
                          (method VIES, in validity, id country = the buyer's Member State). Without it,
                          or when VIES was unavailable, NOT_DETERMINED.

The packs hold no rate. The currency for OSS is EUR (other currencies need the statutory FX policy and are
outside this version). Thresholds (EUR 10,000 micro-business rule), goods, B2C non-digital services and
non-EU buyers are outside the packs.
"""
from decimal import Decimal
from typing import Optional

from app.modules.tax.engines import ROUTING_FACTS, ComponentResult, EngineRequest, LineResult, RulePack
from app.modules.tax.enums import RoundingMode, RoundingRule, SupplyCategory, TaxOutcome, TransactionClass
from app.modules.tax.registry_service import RegistryReadService
from app.modules.tax.rule_packs.domestic import OUTSIDE

EU_COUNTRIES = ("AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT",
                "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE")
VIES_METHOD = "VIES"


class _EuCrossBorder(RulePack):
    required_facts = ROUTING_FACTS
    rounding_rule = RoundingRule.PER_LINE
    rounding_mode = RoundingMode.HALF_UP
    unresolved_buyer_as_consumer = False       # an unresolved buyer may be a business: refuse, never assume
    source_refs = ()
    component_code = None                      # per-destination components; no single registry component
    route_by_class = True                      # the resolver picks this pack only for its transaction classes
    summary: str = ""
    supply_categories: frozenset = frozenset()
    transaction_classes: frozenset = frozenset()
    currencies: tuple = ()

    @classmethod
    def markets(cls) -> list:
        return [{"jurisdiction_code": c, "tax_type": "VAT"} for c in EU_COUNTRIES]

    @classmethod
    def coverage(cls) -> dict:
        return {"summary": cls.summary, "seller_country": "EU Member State", "buyer_country": "another EU Member State",
                "currencies": list(cls.currencies) or ["any"],
                "supply_categories": sorted(c.name for c in cls.supply_categories),
                "transaction_classes": sorted(c.name for c in cls.transaction_classes),
                "registry_product_scopes": ["GENERAL"], "registry_component": "<buyer country>-VAT",
                "registry_tax_code": "STANDARD", "outside_coverage": "NOT_DETERMINED"}

    @classmethod
    def declaration(cls) -> dict:
        return {"code": cls.code, "version": cls.version, "markets": cls.markets(),
                "rounding_rule": cls.rounding_rule.name, "rounding_mode": cls.rounding_mode.name,
                "required_facts": sorted(cls.required_facts), "coverage": cls.coverage(),
                "source_refs": list(cls.source_refs)}

    def _destination(self, request: EngineRequest) -> tuple:
        """(buyer country, reason when outside)."""
        facts = request.facts or {}
        seller = (facts.get("seller_entity") or {}).get("country_code")
        buyer = facts.get("buyer") or {}
        billing = ((buyer.get("addresses") or {}).get("BILLING") or {}).get("country_code")
        supply = ((buyer.get("place_of_supply") or {}).get("address") or {}).get("country_code") or billing
        line = request.line
        if seller not in EU_COUNTRIES:
            return None, "the seller entity is not established in an EU Member State"
        if billing not in EU_COUNTRIES or supply != billing:
            return None, "the buyer's billing and supply address are not both in one EU Member State"
        if billing == seller:
            return None, "seller and buyer are in the same Member State (a domestic supply)"
        if self.currencies and (request.currency or "").upper() not in self.currencies:
            return None, f"priced in {request.currency or 'no currency'}, not {'/'.join(self.currencies)}"
        if line.supply_category not in self.supply_categories:
            return None, "the line is not in the supply category the pack covers"
        if (line.registry_product_scope or "").upper() != "GENERAL":
            return None, f"tax code {line.tax_code} is not a standard general supply"
        if line.transaction_class not in self.transaction_classes:
            return None, "the transaction class is outside the pack"
        acts = request.activations
        if len(acts) != 1 or not acts[0].jurisdiction or acts[0].jurisdiction.code != billing \
                or not acts[0].tax_type or acts[0].tax_type.code != "VAT":
            return None, f"exactly one VAT activation for {billing} must apply to the line"
        return billing, None


class EuOssB2cDigitalServices(_EuCrossBorder):
    code = "EU-OSS-B2C-DIGITAL"
    version = "1"
    summary = ("EU B2C digital services supplied cross-border by an EU seller entity: VAT at the standard rate of "
               "the consumer's Member State (Union OSS destination rule), priced in EUR.")
    supply_categories = frozenset({SupplyCategory.DIGITAL})
    transaction_classes = frozenset({TransactionClass.B2C_DIGITAL})
    currencies = ("EUR",)
    # A buyer with no recorded tax ID at all is a consumer; a buyer WITH a tax ID that is not verified is
    # ambiguous (possibly a business, then the reverse charge applies) and is refused below.
    unresolved_buyer_as_consumer = True

    def determine(self, request: EngineRequest) -> LineResult:
        dest, reason = self._destination(request)
        if reason:
            return LineResult.not_determined(OUTSIDE, f"{self.code}: outside pack coverage: {reason}.")
        buyer = (request.facts or {}).get("buyer") or {}
        if buyer.get("business_status") != "BUSINESS" and buyer.get("tax_ids"):
            return LineResult.not_determined(
                "BUYER_STATUS_AMBIGUOUS",
                f"{self.code}: the buyer has a tax ID that is not verified (unavailable, not valid or unchecked): "
                "consumer or business cannot be established.")
        activation = request.activations[0]
        component_code = f"{dest}-VAT"
        rates = getattr(request, "rate_lookup", None) or RegistryReadService(request.db).lookup_rates
        lookup = rates(jurisdiction_id=activation.jurisdiction_id, tax_code="STANDARD", as_of=request.tax_date)
        matches = [i for i in lookup["items"] if i["component_code"] == component_code and i["product_scope"] == "GENERAL"]
        if len(matches) != 1 or Decimal(matches[0]["rate_percent"]) <= 0:
            return LineResult.not_determined(
                "NO_APPROVED_RATE", f"{self.code}: no single positive published {component_code} standard rate on "
                                    f"{request.tax_date.isoformat()}.")
        rate = matches[0]
        component = ComponentResult(
            component_code=component_code, rate_percent=Decimal(rate["rate_percent"]), rate_source="REGISTRY",
            label=rate.get("component_name"), jurisdiction_id=activation.jurisdiction_id,
            tax_type_id=activation.tax_type_id, rate_version_id=rate["id"], activation_id=activation.id,
            reporting_code="OSS_STANDARD")
        return LineResult(outcome=TaxOutcome.STANDARD, explanation_code="EU_OSS_B2C_DIGITAL", components=[component],
                          legal_reason=f"{self.code} {self.version}: {dest} VAT charged to a consumer in {dest} "
                                       f"(OSS, {component_code} rate version {rate['id']}).")


class EuB2bReverseCharge(_EuCrossBorder):
    code = "EU-B2B-REVERSE-CHARGE"
    version = "1"
    summary = ("EU B2B services and digital services supplied cross-border: reverse charge (no VAT charged by the "
               "seller) when the buyer's VAT ID is VERIFIED by VIES for the buyer's Member State; otherwise "
               "NOT_DETERMINED.")
    supply_categories = frozenset({SupplyCategory.SERVICES, SupplyCategory.DIGITAL})
    transaction_classes = frozenset({TransactionClass.B2B_SERVICES, TransactionClass.B2B_DIGITAL})
    currencies = ()

    @staticmethod
    def _vies_evidence(facts: dict, country: str) -> Optional[int]:
        buyer = facts.get("buyer") or {}
        usable = set(buyer.get("business_evidence_tax_id_ids") or [])     # VERIFIED and not expired
        for t in buyer.get("tax_ids") or []:
            if (t["id"] in usable and (t.get("verification_method") or "").upper() == VIES_METHOD
                    and (t.get("country_code") or "").upper() == country):
                return t["id"]
        return None

    def determine(self, request: EngineRequest) -> LineResult:
        dest, reason = self._destination(request)
        if reason:
            return LineResult.not_determined(OUTSIDE, f"{self.code}: outside pack coverage: {reason}.")
        evidence = self._vies_evidence(request.facts or {}, dest)
        if evidence is None:
            return LineResult.not_determined(
                "VIES_EVIDENCE_MISSING",
                f"{self.code}: no in-date {dest} VAT ID verified by VIES is on the buyer's evidence "
                "(missing, not verified, or VIES unavailable): the reverse charge cannot be applied.")
        activation = request.activations[0]
        component = ComponentResult(
            component_code=f"{dest}-VAT", rate_percent=Decimal(0), rate_source="REGISTRY",
            jurisdiction_id=activation.jurisdiction_id, tax_type_id=activation.tax_type_id,
            activation_id=activation.id, reporting_code="REVERSE_CHARGE", is_reverse_charge=True)
        return LineResult(outcome=TaxOutcome.REVERSE_CHARGE, explanation_code="EU_B2B_REVERSE_CHARGE",
                          components=[component], reason_code="REVERSE_CHARGE",
                          legal_reason=f"{self.code} {self.version}: cross-border B2B supply to {dest}; buyer "
                                       f"accounts for the VAT (VIES-verified VAT ID, tax ID {evidence}).")
