# Deploy diagnosis, 21 December 2026 (read-only)

Written for: the release owner, the repository admin (GitHub secrets) and the server admin (VM). Nothing was pushed, no workflow was changed, the VM and production were not touched, and no secret value was read. Sources: the public GitHub API (runs, jobs, annotations) and `.github/workflows/deploy.yml` on `origin/main`.

Note: `origin/main` is now `f6597ef` (PR #197), not `d9b0ad4`. The workflow on `f6597ef` already contains the SSH wait step and the completion marker; the workflow on `d9b0ad4` does not.

## 1. Last 10 runs of "Deploy Zoiko Billing Platform"

| Run id | Commit | Started (UTC) | Conclusion | What failed |
| --- | --- | --- | --- | --- |
| 50742256754 | `f6597ef` | **21 Dec 06:21 (today, push of PR #197)** | failure | job `deploy`, step **Wait for SSH on the server**, after 5 min 04 s: "Port 22 on the deploy host stayed unreachable". Preflight passed (CI green). |
| 49714322460 attempt 8 | `d9b0ad4` | **21 Dec 03:19 (today, a re-run after maintenance)** | failure | job `deploy`, step SSH and deploy backend + frontend, **after 31 s** (never got in) |
| 49714322460 attempt 7 | `d9b0ad4` | 16 Dec 11:47 | failure | same step, after 30 s |
| 49714322460 attempt 1 | `d9b0ad4` | 16 Dec 03:58 | failure | same step, after 31 s (the run that failed with `dial tcp ***:22: i/o timeout` during maintenance) |
| 49480818319 (attempt 3) | `0a8dfba` | 15 Dec 06:37 | failure | SSH step, ran 7 min 13 s (reached the server; stopped after the migration, `/ready` not 200 in time) |
| 49270953935 | `8a16ef8` | 14 Dec 11:00 | failure | job `preflight`, step "Pre-flight (secrets, one Alembic head, green CI)", 1 s |
| 49254124788 | `696fe67` | 14 Dec 09:26 | failure | SSH step, ran 8 min 04 s (reached the server) |
| 49236132739 | `7b8b489` | 14 Dec 07:32 | failure | SSH step, ran 9 min 10 s (reached the server) |
| 49212166862, 49210744969, 49210005264, 49209491323 | `f84f352`, `e94ee88`, `c83eb3c`, `0181400` | 14 Dec 04:02 to 04:25 | failure | no failed step is listed by the API (failed before the job steps ran, or were cancelled; not diagnosable from public data) |

Reading the history: **every run since the 16 Dec maintenance never reached the server.** Three attempts on `d9b0ad4` ended after about 30 s, which is the connection (dial) timeout of the SSH action (`appleboy/ssh-action@v1.0.3`, default 30 s). Today's run on `f6597ef` has the new wait step, and it failed there: port 22 never accepted a connection in 20 tries. Before the maintenance (14 and 15 Dec) the SSH connection worked and the failures were later (the `/ready` wait).

One detail worth knowing: the wait step allows 10 s per try plus 15 s sleep, so a port that silently drops packets would take about 8 minutes. It took 5 min 04 s, which is 20 x 15 s: each try **failed immediately** (connection refused, no route, or a host name that does not resolve or is empty), not by timing out. Attempt 8 and the 16 Dec attempts failed at about 30 s, which looks like silent drops. So the symptom may have changed between 03:19 and 06:21 today (for example the firewall now rejects instead of dropping, or sshd was started and stopped, or the secret changed). Only the server admin can say which.

## 2. What "SSH and deploy backend + frontend" does (deploy.yml on `f6597ef`)

Before it: job `preflight` (on the runner, server not contacted: tax keys present and valid, one Alembic head, CI green), then in job `deploy` the step "Wait for SSH on the server" (20 tries x 15 s on TCP port 22 of `GCP_SSH_HOST`).

The step itself uses `appleboy/ssh-action@v1.0.3` with:

| Setting | Value | Where it comes from |
| --- | --- | --- |
| Host | `GCP_SSH_HOST` | repository secret (an IP or name) |
| User | `GCP_SSH_USER` | repository secret |
| Private key | `GCP_SSH_KEY` | repository secret (never printed) |
| Port | not set, so **22** | the workflow has no `port:` input and no repository variable for it |
| Host fingerprint | **not set, not checked** | the workflow has no `fingerprint:` input, so a changed server host key does NOT stop the deploy |
| Connection timeout | `timeout: 60s` | workflow |
| Command timeout | `command_timeout: 20m` | workflow (covers the backend steps, the 4 minute `/ready` wait and the frontend build) |
| Passed to the server | `DEPLOY_RUN_MARKER`, `DEPLOY_GIT_TOKEN` (the run's read-only token), `DEPLOY_REPO`, `BACKEND_HEALTH_PORT`, the scheduler flag, the Stripe and tax key secrets | env |

The step has `continue-on-error: true`. When it fails, a "Wait for SSH before confirming" step and a "Confirm the deploy finished on the server" step check whether the server wrote this run's marker (`~/.zoiko-last-deploy`) as the last action. Marker present = the deploy is treated as successful (connection lost after the end). Marker missing = the job fails.

On the server (`set -euo pipefail`), in order:
1. Checks the two tax keys are provided. Saves the current commit as the rollback target. `PHASE` tracks progress.
2. Backend, `cd /var/www/zoiko-billing-backend/app`: logs drift, fetches `main` over HTTPS with the run token (retried once), `git reset --hard origin/main`, checks HEAD equals origin/main, then `cd backend`.
3. Writes the Stripe, scheduler and tax keys into `backend/.env` (`chmod 600`; refuses a third key generation), then unsets them from the environment.
4. `source venv/bin/activate`; `pip install -r requirements.txt` (retried once).
5. Key validity check (`validate_keys_at_startup`), then `alembic upgrade head` (one transaction on Postgres). Records the expected head.
6. Seeds (commercial plans, entitlement definitions, public knowledge: all idempotent).
7. Installs/updates the `zoiko-billing-tax-worker` unit with `sudo`, `systemctl enable`, writes `TAX_PROVIDER_RECONCILIATION_MODE=worker`, `sudo systemctl restart zoiko-billing-backend` (must be active), restarts the worker (must be active after 5 s).
8. Smoke test: finds the port (`scripts/backend_port.sh`), polls `http://127.0.0.1:<port>/ready` every 5 s for up to 240 s (each try max 30 s), checks `schema.current` equals the expected head, then an unauthenticated `POST /api/auth/login` must answer 4xx. If `/ready` never answers, it prints the last 80 journal lines.
9. Frontend, `cd /var/www/zoiko-billing-platform/app`: same git sync, `npm ci` and `npm run build` (each retried once), checks `dist/index.html`, stages `html.new` (keeps hashed assets from the last 14 days), swaps it into `html/` with `mv`, `chown www-data`, checks `html/index.html`.
10. Writes the marker and prints "Deploy complete."

Gunicorn: `backend/gunicorn.conf.py` sets `timeout` to `GUNICORN_TIMEOUT` or 120 s (PR #196), so workers are not killed during the 25 to 47 s route build. The deploy waits up to 240 s.

## 3. How the step can fail

Who fixes: **Repo admin** = GitHub secrets/variables. **Server admin** = VM, SSH, firewall, services. **Code** = engineering.

| # | Failure | Text you would see | Likely cause | Fix |
| --- | --- | --- | --- | --- |
| 1 | Port 22 not reachable (this is what the history shows) | `Port 22 on the deploy host stayed unreachable for ~8 minutes...` (new workflow); `dial tcp ***:22: i/o timeout` (old workflow, ~30 s) | VM stopped or rebooting; **external IP changed after maintenance (ephemeral IP) so `GCP_SSH_HOST` is stale**; GCP firewall / security rule no longer allows GitHub runner ranges on 22; sshd not running or listening on another port; `GCP_SSH_HOST` empty or misspelled | Server admin: VM running, IP, firewall rule, sshd. Repo admin: update `GCP_SSH_HOST` if the IP changed. If sshd now uses another port, code change (add `port:`) |
| 2 | SSH key refused | `ssh: handshake failed: ssh: unable to authenticate, attempted methods [none publickey], no supported methods remain` | Public key removed from the deploy user's `authorized_keys` (home rebuilt, user recreated, OS Login or metadata change); `GCP_SSH_KEY` secret replaced or has a wrong format (missing newline, passphrase); `GCP_SSH_USER` changed | Server admin: re-add the public key. Repo admin: re-set `GCP_SSH_KEY` / `GCP_SSH_USER` |
| 3 | Host fingerprint changed by maintenance | **No failure.** The workflow does not pin a fingerprint, so a new host key is accepted | (not applicable) | Nothing. Note for the security review: not pinning means the connection does not verify the server identity. Adding `fingerprint:` would be a code change, and then a changed host key WOULD fail with `ssh: handshake failed: ssh: host key mismatch` |
| 4 | Deploy user or path changed | `cd: /var/www/zoiko-billing-backend/app: No such file or directory`, or `fatal: not a git repository`, or `Permission denied`; `sudo: a password is required` at the restart | Folder moved or recreated by the maintenance, ownership changed, user no longer in sudoers for `systemctl` | Server admin: restore the path, ownership, sudo rule. Code only if the path is meant to change |
| 5 | Git sync fails | `fatal: unable to access 'https://github.com/...'` or `Could not resolve host: github.com`; `HEAD (...) does not match origin/main` | The VM has no outbound HTTPS or DNS (new firewall/NAT rules); old git; checkout drift | Server admin: outbound 443 and DNS. Deploy then restores the old commit; production keeps serving |
| 6 | pip fails | `ERROR: Could not find a version...`, `Command failed after 2 attempt(s): pip install -r requirements.txt` | No access to the package index, disk full, venv broken or Python upgraded by maintenance | Server admin: network, disk (`df -h`), `venv/bin/python --version`. Database unchanged |
| 7 | Missing or invalid env / secret | `TAX_IDENTIFIER_ENCRYPTION_KEY is not provided by GitHub Actions secrets`; `Tax identifier keys are missing or invalid`; `...secret differs and _PREVIOUS holds a 3rd key`; `...changed; old key kept as _PREVIOUS` (warning); `Smoke test cannot run: set the BACKEND_HEALTH_PORT repository variable` | Secret not set or changed; the port cannot be found from unit/.env/socket | Repo admin: secrets (names only; ask the Security lead before any key change), `BACKEND_HEALTH_PORT` if needed. Preflight already stops a missing tax key before the server is contacted |
| 8 | Migration fails | alembic traceback; `Deploy failed before the database migration committed (phase: premigrate). The database is unchanged.` | Database unreachable after maintenance, wrong DB credentials in `.env`, schema drift | Server admin: DB up, `.env` unchanged. Code if the migration itself is wrong. Safe: files restored, old process still running |
| 9 | Units | `zoiko-billing-backend unit not active after restart`; `zoiko-billing-tax-worker not active after restart` (journal printed) | Unit file or Python path changed, port in use, missing key, import error | Server admin: `journalctl`. Deploy failed AFTER the migration: do not re-run blindly (runbook section 5) |
| 10 | `/ready` still slow | `Waiting for backend /ready...` repeated, then `/ready never returned 200 (see diag)` plus the last 80 journal lines (this stopped six deploys on 9 to 15 Dec) | Routes build 25 to 47 s per worker; if gunicorn runs with its default 30 s timeout workers are killed (`WORKER TIMEOUT`); small VM (CPU/RAM) after maintenance; DB slow | Server admin: confirm `--timeout 120` is really in use (`ps -o args -C gunicorn`), `nproc`, `free -h`, journal. Code if the start-up takes more than the 240 s wait (we have not seen this since PR #196; it is untested by a real deploy) |
| 11 | Revision or login smoke test | `the app reports database revision 'X' but the new code expects 'Y'`; `an unauthenticated login call returned '500'` | Old process still serving, or app error | Server admin: `alembic current`, journal. Code if the app returns 5xx |
| 12 | Frontend build too slow | `The operation was canceled` / `command timed out` after 20 minutes; `Killed` (out of memory) during `npm run build`; `Command failed after 2 attempt(s): npm run build` | Small VM runs out of memory or CPU (the 8 Dec build is still live because the frontend step has not run since); registry unreachable; Node version changed | Server admin: RAM/swap (`free -h`), Node and npm versions, registry access. Code: split the build or build on the runner. The old frontend keeps serving (atomic swap). The 20 minute `command_timeout` also covers a slow `/ready` wait, so a slow backend leaves less time for the build |
| 13 | Connection lost after the script ended | step red, then the confirm step prints `::warning::... Treating the deploy as successful` | Transport drop at the end | None |
| 14 | Frontend swap | `Live html/index.html missing after swap` | disk full, permissions, `sudo` rule | Server admin |

## 4. deploy.yml compared with POST_MAINTENANCE_CHECKLIST.md and RELEASE_RUNBOOK.md

| # | Document | Says | deploy.yml on `f6597ef` | Needed change |
| --- | --- | --- | --- | --- |
| 1 | Checklist, "Why" and step 6 | The only run since PR #196 failed at SSH on 16 Dec; "Do not re-run old failed runs" | There are three failed attempts on the old commit (16 Dec twice, 21 Dec 03:19 an attempt 8 re-run) and a new run on `f6597ef` that failed at the SSH wait | Add the run ids above; say that a re-run uses the OLD workflow file (no wait step), so use "Run workflow" on `main` |
| 2 | Checklist and runbook | Do not mention the "Wait for SSH" step, the completion marker or the confirm step | Added by PR #197 (`50716080`): wait step (20 x 15 s), `continue-on-error`, `~/.zoiko-last-deploy` marker, confirm step | Describe them in runbook section 2 and checklist step 1/6; a green run can now show warning "connection lost ... Treating as successful" |
| 3 | Checklist step 1 | Failure text `dial tcp ***:22: i/o timeout` and "unable to authenticate" | New failure text is `Port 22 on the deploy host stayed unreachable for ~8 minutes` (the real wait is 5 to 8 minutes depending on how it fails) | Add the new text |
| 4 | Checklist step 1 | "If the key or host changed during the maintenance, update the secret first" | A changed host KEY is not detected (no fingerprint). Only a changed host address, a changed port or a removed public key matters | Say so; step 1 should also check sshd port (the workflow only uses 22) |
| 5 | Runbook section 2 | Does not state the `command_timeout` (20 min), the connection timeout (60 s), that port is fixed at 22, or that no fingerprint is used | As in section 2 above | Add the table of SSH settings |
| 6 | Checklist step 7 and "If /ready still fails" | The journal is printed only on failure; gunicorn waits 120 s | Matches (journal printed on failure, 80 lines, wait 240 s). Checklist says "the deploy waits up to 4 minutes": correct | None |
| 7 | Runbook section 2 | Smoke step 7 says the deploy fails only if all port sources are unavailable | Matches `backend_port.sh` (variable, unit, `.env`, socket) | None |
| 8 | Runbook and checklist | Backend path `/var/www/zoiko-billing-backend/app` | Matches. The script then does `cd backend`, so the Python project is `.../app/backend` | Clarify in the admin commands (this file does) |
| 9 | Checklist step 4 | Deploy user can `sudo systemctl restart` both units without a password | Matches. The script also runs `sudo install`, `sudo systemctl enable`, `daemon-reload`, `sudo rm`, `sudo mkdir`, `sudo cp`, `sudo mv`, `sudo chown`, `sudo journalctl` (frontend swap and unit install) | List the full sudo needs, not only the restart |
| 10 | Checklist "Why" | Says the production frontend is still the 8 Dec build and the deploy on 9 to 15 Dec stopped at `/ready` | Consistent with the run history above | Add: production backend commit unknown after 15 Dec; the three later attempts never connected |
| 11 | Checklist step 9 | Names the 34 rehearsal items | The release pack now has 42 (items 35 to 42 added on 18 and 21 Dec) | Update the number |
| 12 | Runbook | Says "CI does not run on pushes to main", judged by the PR head | Matches preflight; a direct push to main without a PR would fail preflight | None |

These are documentation mismatches only; none requires a code change. (Edits to the two documents were not made here; this file records them.)

## 5. What the server admin should run (read-only)

Run on the VM as the deploy user (or with `sudo` where shown). Do not change anything. Redact IP addresses and emails before pasting. Never paste `.env` contents, keys or tokens.

```bash
# 1. Is the VM healthy, and the services?
uptime; df -h /var/www; free -h; nproc
systemctl status zoiko-billing-backend --no-pager | head -25
systemctl status zoiko-billing-tax-worker --no-pager | head -25
sudo journalctl -u zoiko-billing-backend -n 200 --no-pager
sudo journalctl -u zoiko-billing-tax-worker -n 50 --no-pager

# 2. What is deployed
cd /var/www/zoiko-billing-backend/app && git log -1 --format='%H %cd %s' && git status --short | head
cd backend && source venv/bin/activate && alembic current && alembic heads; deactivate
ps -o args -C gunicorn | head -3          # shows --timeout and the number of workers
cat ~/.zoiko-last-deploy                  # last run marker (run id-attempt)

# 3. Paths, owners, sudo
ls -la /var/www/zoiko-billing-backend/app /var/www/zoiko-billing-backend/app/backend | head -40
ls -la /var/www/zoiko-billing-platform /var/www/zoiko-billing-platform/html | head -30
ls -la ~/.ssh/authorized_keys && wc -l ~/.ssh/authorized_keys   # count only; do not paste the keys
id; sudo -n -l | head -30                 # which commands the deploy user may run without a password
node --version; npm --version; /var/www/zoiko-billing-backend/app/backend/venv/bin/python --version

# 4. Is SSH listening, and what port
sudo ss -ltnp | grep -E ':22\b|sshd'
sudo systemctl status ssh --no-pager 2>/dev/null | head -12 || sudo systemctl status sshd --no-pager | head -12
sudo sshd -T 2>/dev/null | grep -E '^(port|passwordauthentication|pubkeyauthentication|authorizedkeysfile|allowusers|allowgroups) '

# 5. SSH log for GitHub's connection (today 03:15 to 06:35 UTC; adjust the unit name ssh or sshd)
sudo journalctl -u ssh -u sshd --since "2026-12-21 03:15" --until "2026-12-21 06:35" --no-pager | grep -E 'Accepted|Failed|Invalid user|refused|Connection (closed|reset)|Did not receive|no matching|banner' | tail -100
sudo grep -E 'sshd' /var/log/auth.log 2>/dev/null | grep '2026-12-21\|Dec 21' | tail -100   # Debian/Ubuntu if auth.log exists
# From the cloud console (read only): VM status and external IP, and the firewall rules for tcp:22
gcloud compute instances list --format="table(name,status,networkInterfaces[0].accessConfigs[0].natIP)"
gcloud compute firewall-rules list --format="table(name,direction,disabled,sourceRanges.list():label=SRC,allowed[].map().firewall_rule().list():label=ALLOW)" | head -30
```

Paste back: the outputs above with IPs replaced by `<ip>`; for the SSH log, the lines for 21 Dec 03:19 to 03:21 and 06:21 to 06:28 UTC (the two failed attempts). Also say, in words, whether the VM's current external IP is the same address as before the maintenance and whether it is a static or ephemeral address (do not post the address; the repo admin compares it with `GCP_SSH_HOST` privately).

## 6. Repo admin checks (names only)

Settings, Secrets and variables, Actions: `GCP_SSH_HOST`, `GCP_SSH_USER`, `GCP_SSH_KEY` exist and the "last updated" dates; whether any of them changed after 16 Dec. Never read or paste a value.
