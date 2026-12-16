# Super Admin note: switching the Finance Approver flags on

All flags are OFF by default. Move one at a time: **off → audit → enforce**.

| Flag | Where | What it does |
| --- | --- | --- |
| `org_users.last_admin_guard` | `ROLE_ALIGNMENT_MODES` | Last Org Admin cannot be demoted or deactivated |
| `tax_registration.checker`, `tax_activation.checker` | `ROLE_ALIGNMENT_MODES` | Tenant FA checks registrations / activations |
| `debit_note.approval`, `tax_adjustment.approval`, `export_setup.approval` | `ROLE_ALIGNMENT_MODES` | Held until the FA approves |
| `TENANT_PERIOD_CLOSE` | env | Month close and reopen with approval |
| `APPROVAL_THRESHOLD_MODE` | env | Approval limits |

1. **Audit.** Nothing is blocked. Open Super Admin → Role alignment and read the would-refuse report for a week.
2. **Watch for:** tenants with no active Finance Approver (items would wait), people who approve their own requests, and the same record would-refuse repeatedly.
3. **Enforce** per tenant only after they have a Finance Approver. Enable the guard flags first, limits last.
4. **Switch back:** set the flag to `audit` or `off`. Held items stay visible in Approvals; no data is lost.
