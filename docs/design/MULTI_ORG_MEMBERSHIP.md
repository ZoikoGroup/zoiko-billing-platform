# One person in several organizations

Design note for the Tax Lead. **Decision needed after the pilot.** Nothing here is built: no code, no migration.

## Today

One email has at most one tenant account (`uq_users_tenant_email_lower`), and that account has one organization and one role
(`users.organization_id`, `users.role`). An accountant who works for two customers needs two emails. A Zoiko staff account is separate and
may share the email of a tenant account.

## Proposal

One account for each person, and one **membership** for each organization they work in.

| `organization_memberships` | |
|---|---|
| `user_id`, `organization_id` | unique together |
| `role` | the role in this organization only |
| `status` | invited, active, deactivated, revoked |
| `invited_by_id`, `invited_at`, `accepted_at` | who brought them in, and when |

Name, phone, password and second factor stay on the account. Zoiko staff roles stay as they are and never become memberships.

## Signing in and switching

- One organization: straight in, as today.
- Several: after the password, choose the organization. Only active memberships are listed, and only after the password is right.
- A switcher in the profile menu issues a new token for the chosen organization. The token names one organization, and the server checks
  that the membership is still active on every request. The page reloads, so nothing from the last organization stays on screen.
- An invite to an email that already has an account asks the person to sign in and accept. The Org Admin sees "Invitation sent" either way,
  so the invite form no longer has to refuse, and no longer hints that an email is known elsewhere.

## What stays per organization

- **Roles.** Org Admin in A gives nothing in B. Deactivating someone in A ends A only. An Org Admin can never change the person's account,
  password or other memberships.
- **Maker ≠ checker.** Still compared by person, not by membership, so nobody can approve their own request by switching. Independent
  approver counts are taken from the memberships of that organization.
- **Audit log.** Each entry keeps the organization it happened in, the person, and the role they held then. An Org Admin sees only their own
  organization's entries, never that the person works elsewhere.

## Migration plan

1. Add the table. Copy each tenant account's organization and role into one membership. Nothing reads it yet.
2. Write both places, and compare them nightly until there are no differences.
3. Read from the membership, behind a flag, one organization at a time. The code takes the organization from the signed-in user in about
   600 places, so the change belongs in the one function that loads the user, not in each place.
4. Add the chooser, the switcher and the new invite. Joining two existing accounts of one person is by their own request only, after
   signing in to both.
5. Stop writing the old columns, and remove them in a later release.

Steps 1 to 3 can be undone by turning the flag off. After step 4, someone with two memberships cannot be put back into the old columns.

## Risks

- One stolen password opens every organization the person works in. A second factor should be required from the second membership on.
- A query that forgets the organization would show one customer's data to another. The existing two-organization tests must run with one
  person who is a member of both.

## To decide

1. Do we want this, or is one email for each organization good enough? Recommended: decide on how many pilot customers ask for it.
2. If yes, is a second factor required from the second organization on? Recommended: yes.
3. May the same person hold a maker role in one organization and a checker role in another? Recommended: yes, as they are separate books.
