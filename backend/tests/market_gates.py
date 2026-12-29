"""Test helper: draft a market whose gate 07 names its own number (item 178), the way a Tax Reviewer does it: the number
exists only once the draft is saved, so gate 07 is filled in afterwards with Amend."""
GATE_07 = "AVAILABILITY_REGISTRY_UPDATED"


def draft_market(svc, *, actor_id, gates=None, **fields):
    row = svc.draft(actor_id=actor_id, gates=gates, **fields)
    if ((gates or {}).get(GATE_07) or {}).get("status") == "PASSED":
        svc.amend(actor_id=actor_id, version_id=row.id, changes={"gates": {GATE_07: {
            "status": "PASSED", "evidence_ref": f"Market availability #{row.id}"}}})
    return row
