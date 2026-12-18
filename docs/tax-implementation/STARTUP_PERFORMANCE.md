# Why the first request took 25 to 47 seconds (analysis, 18 December 2026)

Written for: engineers and DevOps who decide whether to change how the backend starts. Analysis only: no code was changed. All numbers were measured on a developer machine (Windows, 8 cores, Python 3.11.9, FastAPI 0.141.1, Starlette 1.10.0, pydantic 2.14.2, the versions in `requirements.txt`) with the app's own start-up code and a throw-away SQLite file. The production VM was not touched, so its own numbers (25 to 47 s, from PR #196) are quoted, not measured.

## Summary

The time is not a bug in one route and not a duplicated router. It is FastAPI's own work, done **once per worker process, after the app is imported**: for each of the **1068 endpoints** FastAPI re-analyses the whole dependency tree (about 12 dependencies each) and builds pydantic validators for its request and response models. On this machine that costs **1.2 s**. The VM took 25 to 47 s, which is about 20 to 40 times slower; the likely reasons are a small, shared CPU and the backend, the tax worker and every gunicorn worker all starting at once (see "What I could not measure").

The fix already on main (PR #196: build the routes inside the worker's start-up, gunicorn timeout 120 s) removes the kills. The smallest further saving is to build the routes **once, before gunicorn forks its workers** (section 4).

## 1. Measurements

| What | Time or count | How |
| --- | --- | --- |
| `import app.main` (all modules, app object, 37 `include_router` calls, middleware) | **4.3 s** with a warm disk cache (11.2 s the very first, cold run) | `python -X importtime`; `time.perf_counter` |
| of which `app.main`'s own body (creating the app, 37 `include_router` calls, middleware) | **0.59 s** | importtime self time |
| `len(app.routes)` | **44** entries: 37 included routers, 4 plain routes, 3 API routes | |
| Real endpoints behind those 37 `include_router` calls | **1068** | walked after building |
| Duplicate (method, path) pairs | **0** | |
| Routers included more than once | **0** (37 calls, 37 different routers) | |
| `warm_up_routes()`, first call | **1.19 s** | `time.perf_counter` around the function in `app/core/warmup.py` |
| `warm_up_routes()`, second call | **0.004 s** (the result is cached) | |
| Four processes warming up at the same time (8 cores) | **1.6 to 1.8 s each** | four parallel runs |

The app creation and `include_router` calls are cheap in this FastAPI version because they are **lazy**: each `include_router` stores an `_IncludedRouter` (a pointer to the router and its prefix) and nothing else. The expensive part is the first time a request is matched against it: FastAPI then builds the "effective" route for every endpoint under it (`_IncludedRouter.effective_candidates()` -> `from_api_route`) and keeps the result on the router object. That first match was the 25 to 47 s the first request used to wait for (before PR #196 moved it into start-up).

## 2. Where the time goes (top 10 slowest items)

Total cold build, measured without a profiler: **1.15 s** (2.75 s with the profiler on; the shares below are from the profiler, the router times in the first table are without it).

**By router (cold build, no profiler):**

| # | Router (prefix) | Endpoints | Time |
| --- | --- | --- | --- |
| 1 | `/billing` (the billing router, with all its sub-routers) | 452 | **0.635 s** |
| 2 | `/api/v1/tax` | 160 | 0.165 s |
| 3 | `/super-admin` | 141 | 0.120 s |
| 4 | `/api/v1/super-admin/tax-registry` | 91 | 0.078 s |
| 5 | `/api/v1/super-admin/tax-certification` | 35 | 0.023 s |
| 6 | `/super-admin/commercial-billing` | 26 | 0.021 s |
| 7 | `/chatbot` | 17 | 0.014 s |
| 8 | `/organizations` | 17 | 0.012 s |
| 9 | `/auth` | 18 | 0.009 s |
| 10 | `/api/v1/approvals` | 11 | 0.008 s |

Cost is proportional to the number of endpoints (about 1.1 ms each here); nothing is an outlier.

**By function (profiler on, cumulative):**

| # | Function | Calls | Time |
| --- | --- | --- | --- |
| 1 | `fastapi.routing.from_api_route` / `_populate_api_route_state` (builds one effective route) | 1068 | 2.94 s |
| 2 | `_build_dependant_with_parameterless_dependencies` | 1068 | 2.24 s |
| 3 | `fastapi.dependencies.utils.get_dependant` (analyses one dependency) | **11,969** | 2.22 s |
| 4 | `fastapi.utils.create_model_field` (request/response field) | 2273 | 1.29 s |
| 5 | `analyze_param` | 14,158 | 1.16 s |
| 6 | `fastapi._compat.v2 __post_init__` (creates a pydantic `TypeAdapter`) | 2273 | 1.16 s |
| 7 | `pydantic.TypeAdapter.__init__` | 2273 | 0.93 s |
| 8 | `pydantic TypeAdapter._init_core_attrs` | 2273 | 0.89 s |
| 9 | `get_typed_signature` (`inspect.signature` of each dependency) | 11,969 | 0.78 s |
| 10 | pydantic `generate_schema` | 2955 | 0.62 s |

## 3. The cause

1. **No sharing between endpoints.** The 1068 endpoints have **11,969 dependency nodes** in total (average 11.2, at most 24 per endpoint). The same few callables are analysed again for every endpoint that uses them: `get_db` 4351 times, `get_current_user` 2255, its `OAuth2PasswordBearer` 2255, the subscription check 629, `get_current_super_admin` 366, `require_capability` 268, `get_current_billing_admin` 266, `get_organization_id` 188. FastAPI does not cache the analysis of a dependency across routes.
2. **A pydantic validator per request and response model.** 394 endpoints have a body field and 595 a response model; together with the parameter fields that is 2273 `TypeAdapter` objects built at this moment.
3. **It all happens in every worker.** `scripts/start_server.sh` starts gunicorn with up to 4 workers and no `preload_app`, so each worker imports the app (about 4.3 s) and builds the 1068 routes itself. On the VM they run at the same time, with the tax worker and the deploy's other work, on whatever CPU the VM has.
4. It is **not**: duplicate mounts (none), a router included many times (none), thousands of top-level routes (44), regex compilation (it does not show in the top of the profile), or a lazy import (the 4.3 s of imports is done before the build).

## 4. Smallest fix, and the expected gain

**Already done (PR #196):** the build runs inside start-up (`app/core/warmup.py`) and the gunicorn timeout is 120 s (`backend/gunicorn.conf.py`), so workers are no longer killed while building. The deploy waits up to 4 minutes for `/ready`. Not yet proven by a real deploy (see `POST_MAINTENANCE_CHECKLIST.md`). Headroom today: 120 s against 25 to 47 s, about 2.5 times.

**Proposed (not applied): build the routes once in the gunicorn master, before the workers fork.**

- In `backend/gunicorn.conf.py` set `preload_app = True`, and call `warm_up_routes(app)` once the app is imported in the master (for example in `app/main.py` right after the last `include_router`, guarded so that tests and `uvicorn` development still work, or in gunicorn's `on_starting`/`when_ready` hook). The built routes are kept on the `_IncludedRouter` objects, so the forked workers inherit them (copy on write) and their own `warm_up_routes` finishes in about 4 ms (the second-call figure above).
- **Expected gain:** per-worker start-up work drops by the route build (25 to 47 s on the VM) and by most of the import (about 4.3 s here); the build is paid once, by one process, with no competition from three other workers. On the VM a restart should go from "about 1 minute until all workers are ready" to roughly one build time (no more than the 25 to 47 s measured), and total CPU at restart falls by roughly the number of workers. Memory is also lower (shared pages).
- **Risks to test on staging (this Windows machine cannot fork, so I could not try it):** anything created at import time that must not be shared across a fork (database engine and connections, Redis or HTTP clients, background threads, the rate limiter's store, log handlers). The scheduler is started in the app's lifespan, which runs in each worker, so it is not affected. Reversible: set `preload_app = False` again.

**Considered and not recommended as the smallest step:**

| Idea | Why not now |
| --- | --- |
| Pin an older FastAPI that builds routes at `include_router` time | The same CPU work, only moved to import; a dependency downgrade across a large code base. |
| Reduce the dependencies per endpoint (put `get_db`, `get_current_user` once at router level, merge the auth chain) | The real cost driver, but it touches 1068 endpoints' security wiring; large and risky. |
| Cache dependency analysis across routes (patch FastAPI) | Patching a third-party library. |
| Lower `WEB_CONCURRENCY` | Halves start-up CPU on a small VM but also halves capacity; a deployment decision. |
| Make the worker timeout longer | Already 120 s; only hides the cost. |

## 5. What I could not measure

- **The production VM:** number of cores, memory, and the real `WEB_CONCURRENCY` and gunicorn arguments. The 20 to 40 times difference to this machine is therefore an inference (a small or shared-core VM, four workers plus the tax worker starting together), not a measurement.
- **A fork test of the proposal:** needs Linux. It can be done on staging or in a Linux container.

## 6. Decisions (18 December 2026)

1. **VM facts:** unknown until DevOps checks after the maintenance. Step 7a of `POST_MAINTENANCE_CHECKLIST.md` asks them to record `nproc`, `free -h`, the gunicorn arguments (timeout, workers) and the "Routes ready in X s" line. If there are fewer vCPUs than workers, lowering the worker count is the first thing to consider.
2. **Preload:** to be built **behind a switch, default OFF** (`GUNICORN_PRELOAD`), as a separate commit. Section 8 describes it.
3. **Release:** PR #196 is enough for the next release. Preload is a later improvement and is **not** part of what the release changes.

## 7. Questions (answered above)

1. What is the VM's `nproc`, memory, and the output of `ps -o args -C gunicorn`? Answer: unknown until DevOps checks (checklist step 7a).
2. Prepare the `preload_app` change? Answer: yes, behind a switch, default off.
3. Is 25 to 47 s per restart acceptable, or preload before the next release? Answer: PR #196 is enough for the next release; preload later.

## 8. The preload switch (`GUNICORN_PRELOAD`, built 18 December 2026, default OFF)

**What it is.** `backend/gunicorn.conf.py` reads `GUNICORN_PRELOAD` (`1`, `true`, `yes` or `on`; anything else, or unset, is off).

- **Off (the default):** the file defines only `timeout`, exactly as before. A test proves this (`tests/test_gunicorn_preload_switch.py`). Nothing else changes: no new module is imported by the app.
- **On:** `preload_app = True`; the master imports `app.main`, and the `on_starting` hook builds the routes once (`warm_up_routes`) and then closes any pooled database connection (`prepare_for_fork`) before the workers are forked. Each worker's `post_fork` hook calls `app/core/fork_safety.py: reset_after_fork()`.

**What `reset_after_fork()` resets** (the import-time objects I found, 18 Dec 2026):

| Object | What the import creates | Handling |
| --- | --- | --- |
| `app.database.engine` (SQLAlchemy engine and pool) | one engine; connections opened lazily | master: `dispose()` before the fork (nothing pooled is shared). Worker: `dispose(close=False)`, a new empty pool |
| `app.core.cache_service._redis` / `_redis_ok` (Redis client and its reachable probe) | created on first use, never at import | reset to "not probed" in the worker |
| `app.services.email_foundation.async_dispatcher._email_executor` (a `ThreadPoolExecutor`) | created at import; its threads start on first use | replaced by a new executor in the worker |
| `app.core.rate_limiter.limiter` (slowapi) | memory storage unless `REDIS_URL` is set | nothing: redis-py detects a fork and reconnects |
| httpx / requests clients | none at import (created per call) | nothing |
| Threads (scheduler, reconciliation runner) | started in the app's lifespan, which runs in each worker | nothing |

**Tests.** `tests/test_gunicorn_preload_switch.py`: switch off leaves the config unchanged; switch on adds `preload_app`, `on_starting` and `post_fork` and nothing else; `on_starting` builds the routes then empties the pool; `post_fork` calls the reset; the reset replaces the pool, leaves the master's own checked-out connection open, resets the Redis probe and the email executor; on Linux a **real `os.fork`** test: the master opens a connection and returns it to the pool, `prepare_for_fork` closes it, and the child gets a new pool and a new connection while the master keeps working. The fork test and the check that the hook names are real gunicorn settings need Linux; they are skipped on Windows and run in CI. They were not run on the machine that wrote them.

**How to try it on staging** (after the PR #196 deploy has been proven and checklist step 7a numbers are recorded):

1. **Baseline, switch off.** Restart the backend (`sudo systemctl restart zoiko-billing-backend`). Write down the seconds until `/ready` answers 200 and each worker's `Routes ready in <X>s` line from `journalctl -u zoiko-billing-backend --since "<restart time>"`.
2. **Switch on, on the server only** (not in GitHub secrets or workflows): `sudo systemctl edit zoiko-billing-backend`, add `[Service]` and `Environment=GUNICORN_PRELOAD=1`, then `sudo systemctl daemon-reload` and restart. If the unit starts gunicorn through `scripts/start_server.sh` nothing else is needed; gunicorn reads `gunicorn.conf.py` from `backend/`.
3. **Expect:** one `Routes ready in <X>s` from the master (about the same X as a single worker had before) and then near-zero values from the workers; `/ready` answers sooner than the baseline; `ps -o pid,ppid,args -C gunicorn` shows one master and N workers; no `WORKER TIMEOUT` and no `Booting worker` loop; `free -h` equal or lower.
4. **Check it works:** log in, open a few screens, create and save something (database writes), upload nothing sensitive. Kill one worker (`kill <worker pid>`): gunicorn forks a new one and requests still work. `systemctl status zoiko-billing-tax-worker` is unchanged (it is a separate unit, not affected).
5. **A boot failure is now earlier:** with preload an import error stops the master at once (`systemctl status` shows failed) instead of workers crash-looping.
6. **Roll back:** remove the `Environment=` line (or `sudo systemctl revert zoiko-billing-backend`), `daemon-reload`, restart. Nothing is stored; no migration.
7. Record both timings here before anyone decides to switch it on in production.
