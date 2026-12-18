# Assistant (chatbot) action routes: who may do what (16 Dec 2026)

Rule: the assistant uses the same checks as the screen or API it stands in for (role, organization, maker != checker) and never approves, issues, finalizes, posts or releases money for anyone. It prepares a DRAFT; a person does the rest on the screen.

| Route | Check before | Result of the review |
| --- | --- | --- |
| `POST /chatbot/actions/draft` | Signed in, active organization, subscription; **role must hold `billing:draft` (Org Admin, Billing Admin)** | Gap fixed: any role could draft. Finance Approver, Auditor and Super Admin are now refused (403, `assistant_role_not_permitted`). The direct route used to return 500 (the draft table needs a conversation); it now creates its own conversation for the caller, or answers a clear 400 when the user has no assistant context. |
| `POST /chatbot/actions/{uid}/preview` | Draft belongs to this user and organization | Already scoped; no change. |
| `POST /chatbot/actions/{uid}/confirm` | Same, plus preview hash binding | Already scoped; no change. |
| `POST /chatbot/actions/{uid}/approval-request` | Same (own draft) | Already scoped; no change. |
| `POST /chatbot/actions/{uid}/approve` | **Request must belong to the caller's organization (else 404); caller must be Org Admin or Finance Approver and the role the request names; never the requester** | Gaps fixed: any user, including another organization's, could decide a request. Maker != checker was already there. |
| `POST /chatbot/actions/{uid}/execute` | **Role re-checked at execution**; confirmation bound to the preview; approval when R3/R4; idempotent | Gaps fixed: no role check; credit note / refund / payment allocation drafts are now refused outright (403, `assistant_cannot_move_money`); an invoice action **no longer issues** the invoice (it used to set it SENT on the legacy path): it leaves a DRAFT for a person to issue on the invoice screen. |
| `POST /chatbot/actions/{uid}/cancel` | Own draft in own organization | No change. |
| `GET/DELETE /chatbot/sessions...`, `POST .../messages`, stream | Conversation belongs to this user and organization | Read and explain only (M0/M1); no change. |
| `GET /chatbot/capabilities`, `/metrics`, `/health` | Signed in | Read only. |
| `/public/assistant/*` | Public, no tenant data | No money or tenant action. |

Tests: `backend/tests/test_chatbot_action_permissions.py` (per role: Org Admin, Billing Admin, Finance Approver, Auditor; other organization; maker = checker; no issue/finalize/approve code path in the engine; route list pinned).
