"""
app/modules/tax/rule_packs/treatments.py
----------------------------------------
Treatment categories for the UK and Australian native packs, version 2 (P2-4). The tax code's registry
product scope picks the treatment; the registry decides the rate. A treatment is applied ONLY when exactly
one published registry rate row exists for it on the tax date, so a missing row is NOT_DETERMINED and a
line never defaults to 0%:

  scope        registry tax_code  outcome      rate check
  GENERAL      STANDARD           STANDARD     published rate > 0
  REDUCED      REDUCED            REDUCED      published rate > 0            (UK)
  ZERO_RATED   ZERO_RATED         ZERO_RATED   a published row that states 0 (UK)
  EXEMPT       EXEMPT             EXEMPT       a published row that states 0 (UK)
  GST_FREE     GST_FREE           ZERO_RATED   a published row that states 0 (AU, reporting code GST_FREE)
  INPUT_TAXED  INPUT_TAXED        EXEMPT       a published row that states 0 (AU, reporting code INPUT_TAXED)

Zero, exempt, GST-free and input-taxed rows are published (sourced, two-person) registry facts with a rate
of 0 under the rate kind ZERO_RATED; the tax_code carries the legal category. Everything outside the pack's
coverage (currency, cross-border, goods, digital) stays NOT_DETERMINED exactly as in version 1.
"""
from decimal import Decimal

from app.modules.tax.engines import ComponentResult, EngineRequest, LineResult
from app.modules.tax.enums import TaxOutcome
from app.modules.tax.registry_service import RegistryReadService
from app.modules.tax.rule_packs.domestic import OUTSIDE, DomesticStandardRatedServicesPack


class TreatmentServicesPack(DomesticStandardRatedServicesPack):
    #: scope -> (registry tax_code, outcome, reporting code, rate must be positive)
    treatments: dict = {}

    @classmethod
    def coverage(cls) -> dict:
        data = super().coverage()
        data["registry_product_scopes"] = sorted(cls.treatments)
        data["registry_tax_code"] = [t[0] for _, t in sorted(cls.treatments.items())]
        data["treatments"] = {scope: {"registry_tax_code": t[0], "outcome": t[1].name, "reporting_code": t[2]}
                              for scope, t in sorted(cls.treatments.items())}
        return data

    def _outside(self, request: EngineRequest):
        self.product_scopes = frozenset(self.treatments)
        return super()._outside(request)

    def determine(self, request: EngineRequest) -> LineResult:
        reason = self._outside(request)
        if reason:
            return LineResult.not_determined(OUTSIDE, f"{self.code}: outside pack coverage: {reason}.")
        scope = (request.line.registry_product_scope or "").upper()
        tax_code, outcome, reporting, positive = self.treatments[scope]
        activation = request.activations[0]
        rates = getattr(request, "rate_lookup", None) or RegistryReadService(request.db).lookup_rates
        lookup = rates(jurisdiction_id=activation.jurisdiction_id, tax_code=tax_code, as_of=request.tax_date)
        matches = [i for i in lookup["items"]
                   if i["component_code"] == self.component_code and i["product_scope"] == scope]
        if len(matches) != 1:
            return LineResult.not_determined(
                "NO_APPROVED_RATE", f"{self.code}: no single published {tax_code} row for {self.component_code} on "
                                    f"{request.tax_date.isoformat()}; the treatment is never assumed.")
        row = matches[0]
        value = Decimal(row["rate_percent"])
        if (positive and value <= 0) or (not positive and value != 0):
            return LineResult.not_determined(
                "NO_APPROVED_RATE", f"{self.code}: the published {tax_code} row has rate {value}, which does not "
                                    f"fit the treatment.")
        component = ComponentResult(
            component_code=self.component_code, rate_percent=value, rate_source="REGISTRY",
            label=row.get("component_name"), jurisdiction_id=activation.jurisdiction_id,
            tax_type_id=activation.tax_type_id, rate_version_id=row["id"], activation_id=activation.id,
            reporting_code=reporting)
        code = outcome.name if outcome in (TaxOutcome.ZERO_RATED, TaxOutcome.EXEMPT) else None
        return LineResult(outcome=outcome, explanation_code=f"DOMESTIC_{reporting}_SERVICE", components=[component],
                          reason_code=code,
                          legal_reason=f"{self.code} {self.version}: {reporting.lower().replace('_', ' ')} service "
                                       f"({self.component_code} {tax_code} row {row['id']}).")
