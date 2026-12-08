# Vendor readiness kits

One file per external vendor (Task 5). Each says what to request, which secret names to create (names only), the switch, the contract run, the scenarios to record and the go-live checks. Stripe is owned by someone else and has no kit here.

| Vendor | File | Contract suite today runs against |
| --- | --- | --- |
| AvaTax | AVATAX.md | tests/fixtures/avatax_fake_transport.py |
| Vertex | VERTEX.md | tests/fixtures/vertex_fake_transport.py |
| India IRP provider | IRP.md | tests/fixtures/irp_fake_gateway.py |
| HMRC VAT API | HMRC.md | tests/fixtures/verification/ (fake transport) |
| ABN Lookup | ABN.md | tests/fixtures/verification/ (fake transport) |
| EU VIES | VIES.md | tests/fixtures/verification/ (fake transport) |
| ZoikoSuite | ZOIKOSUITE.md | tests/fixtures/zoikosuite_fake_sink.py |

How a sandbox run works: set `VENDOR_SANDBOX=1`, the vendor's settings (names in its file) and `VENDOR_FACTORY_<VENDOR>=package.module:function`; then `pytest tests/test_vendor_contracts.py`. Without them the sandbox case is skipped. Recording: add `VENDOR_RECORD=1`. No test calls a network by itself and no real credential is ever stored in the repo.
