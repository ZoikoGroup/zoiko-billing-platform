# Server processes and database connections

For whoever runs the backend server. Settings go in `backend/.env`; restart `zoiko-billing-backend` and `zoiko-billing-tax-worker` after a change.

| Setting | Default | Meaning |
|---|---|---|
| `WEB_CONCURRENCY` | 1 in the app; the start script picks up to 4 when it is not set | Server processes. More than 1 needs `REDIS_URL`, otherwise rate limits count per process |
| `DB_POOL_SIZE` + `DB_MAX_OVERFLOW` | 5 + 5 | Most connections one process opens |
| `DB_POOL_TIMEOUT` | 10 | Seconds to wait for a connection |
| `DB_REQUEST_SLOTS` | 0 (automatic) | Requests one process handles at once. Automatic: all connections but at least 4 (10 gives 6, 15 gives 10) |
| `DB_REQUEST_QUEUE_SECONDS` | 15 | Seconds a request waits for its turn before the "busy" answer (503) |
| `SCHEDULER_START_DELAY_SECONDS` | 120 | How long after a start the recurring jobs wait; they are also spread out |

**Budget:** processes x (`DB_POOL_SIZE` + `DB_MAX_OVERFLOW`), plus the same once more for the tax worker, plus 5 spare, stays under 70% of the `max_connections` of Postgres.

**What a restart does:** the rollout switches are read before the first request and then every 10 seconds by one background thread; requests read them from memory. If they can't be read, the last known values stay for 5 minutes, then every switch takes its strict side.

**In the log**

| Line | Meaning |
|---|---|
| `Request queue: N at once per process` | The queue is on |
| `Request queue: no free place after 15 s` | Too many requests at once, or slow ones. More connections or a faster query is needed |
| `DB pool EXHAUSTED` | Every connection was taken for 10 seconds. With the queue this should not happen; look for a long job |
| `[ROLLOUT] could not read rollout_settings` | The switches could not be read; the text says which values are used |
