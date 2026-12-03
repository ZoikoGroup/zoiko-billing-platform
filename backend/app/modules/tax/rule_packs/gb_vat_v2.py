"""
app/modules/tax/rule_packs/gb_vat_v2.py
---------------------------------------
UK VAT on domestic services, version 2 (P2-4): standard, reduced, zero-rated and exempt treatments, each
backed by a published registry row (see treatments.py). Version 1 stays in code and in force for its dates.
"""
from app.modules.tax.enums import RoundingMode, RoundingRule, TaxOutcome
from app.modules.tax.rule_packs.treatments import TreatmentServicesPack


class UkVatDomesticServicesV2(TreatmentServicesPack):
    code = "GB-VAT-DOMESTIC-SERVICES"
    version = "2"
    country = "GB"
    tax_type = "VAT"
    component_code = "GB-VAT"
    currency = "GBP"
    source_refs = ("S11",)
    summary = ("UK VAT on services supplied by a UK-established seller entity to a buyer billed in the UK, priced in "
               "GBP: standard, reduced, zero-rated and exempt, each only where a published registry row exists.")
    rounding_rule = RoundingRule.PER_LINE
    rounding_mode = RoundingMode.HALF_UP
    treatments = {
        "GENERAL": ("STANDARD", TaxOutcome.STANDARD, "STANDARD", True),
        "REDUCED": ("REDUCED", TaxOutcome.REDUCED, "REDUCED", True),
        "ZERO_RATED": ("ZERO_RATED", TaxOutcome.ZERO_RATED, "ZERO_RATED", False),
        "EXEMPT": ("EXEMPT", TaxOutcome.EXEMPT, "EXEMPT", False),
    }
