"""A fake ZoikoSuite endpoint for the accounting export (P1-7): no network, no credentials.
Stores entries by externalId (the export idempotency key) so a repeat is answered DUPLICATE, exactly
what the export-target contract requires of a real target."""
from app.modules.billing.services.accounting_export_contract import SinkUnavailable, ZoikoSuiteTransport


class FakeZoikoSuiteTransport(ZoikoSuiteTransport):
    def __init__(self):
        self.entries = {}              # externalId -> entry
        self.calls = []                # (batch_ref, [externalId...])
        self.down = False              # outage: every call fails, nothing stored
        self.reject_kinds = set()      # kinds refused with a code
        self.drop_replies_for = set()  # externalIds stored but never acknowledged (lost ack)

    def post_entries(self, batch_ref, entries):
        self.calls.append((batch_ref, [e["externalId"] for e in entries]))
        if self.down:
            raise SinkUnavailable("fake outage")
        out = []
        for e in entries:
            key = e["externalId"]
            if e["kind"] in self.reject_kinds:
                out.append({"idempotency_key": key, "status": "rejected", "code": "ACCOUNT_NOT_MAPPED"})
                continue
            status = "duplicate" if key in self.entries else "accepted"
            self.entries.setdefault(key, e)
            if key in self.drop_replies_for:
                continue
            out.append({"idempotency_key": key, "status": status, "ref": f"ZS-{len(self.entries):05d}"})
        return out
