"""
app/modules/tax/rule_packs/au_gst_v2.py
---------------------------------------
Australian GST on domestic services, version 2 (P2-4): taxable, GST-free and input-taxed treatments, each
backed by a published registry row (see treatments.py). GST-free reports as ZERO_RATED with reporting code
GST_FREE; input-taxed reports as EXEMPT with reporting code INPUT_TAXED. Version 1 stays in code.
"""
from app.modules.tax.enums import RoundingMode, RoundingRule, TaxOutcome
from app.modules.tax.rule_packs.treatments import TreatmentServicesPack


class AuGstDomesticServicesV2(TreatmentServicesPack):
    code = "AU-GST-DOMESTIC-SERVICES"
    version = "2"
    country = "AU"
    tax_type = "GST"
    component_code = "AU-GST"
    currency = "AUD"
    source_refs = ("S16",)
    summary = ("Australian GST on services supplied by an Australian seller entity to a buyer billed in Australia, "
               "priced in AUD: taxable, GST-free and input-taxed, each only where a published registry row exists.")
    rounding_rule = RoundingRule.PER_DOCUMENT
    rounding_mode = RoundingMode.HALF_UP
    treatments = {
        "GENERAL": ("STANDARD", TaxOutcome.STANDARD, "STANDARD", True),
        "GST_FREE": ("GST_FREE", TaxOutcome.ZERO_RATED, "GST_FREE", False),
        "INPUT_TAXED": ("INPUT_TAXED", TaxOutcome.EXEMPT, "INPUT_TAXED", False),
    }
