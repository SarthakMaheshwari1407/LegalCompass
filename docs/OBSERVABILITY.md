# Observability

What the ingestion worker reports about itself, and how to look at it
locally.

## Structured logs

The worker logs one JSON object per line (`LOG_FORMAT=json`, the default;
`LOG_FORMAT=text` gives plain lines while developing). Every line logged
while a job runs (the pipeline, the AI client, the redaction checkpoints) automatically
carries the job's context:

| field | meaning |
|---|---|
| `job_id`, `stage`, `attempt` | which job, which stage, which try (1 = first) |
| `submission_id` / `post_id` | what it is working on |
| `worker_id` | `host:pid:random`, which process |

When a job ends, the worker logs one summary line with `outcome` and
`duration_ms`:

```json
{"ts": "2026-12-11T14:19:03.614+00:00", "level": "info", "logger": "app.worker.runner",
 "message": "job 4397 finished: succeeded", "job_id": 4397,
 "submission_id": "2e357748-…", "stage": "extract", "attempt": 1,
 "worker_id": "LAPTOP-…:68324:d84330", "outcome": "succeeded", "duration_ms": 652}
```

How it works: `run_job` stores the fields in a `contextvars` variable,
`asyncio` copies it into every task the job creates, and
`app/observability.py:JsonFormatter` adds it to each line. Code just calls
`log.info(...)` as usual.

Outcomes: `succeeded`, `waiting_review` (needs an admin), `retry` (will run
again after backoff), `dead` (gave up), `lost_lease` (another worker took
over), `released` (handed back on shutdown), `error` (the outcome couldn't
be recorded, e.g. the database was down; the lease expires and the job runs
again).

## Metrics

The worker serves Prometheus metrics on `http://localhost:9100/metrics`
(`WORKER_METRICS_PORT`, `0` to turn it off).

| metric | type | labels | what it answers |
|---|---|---|---|
| `jobs_processed_total` | counter | `stage`, `outcome` | how many jobs finished, and how |
| `job_duration_seconds` | histogram | `stage` | how long each stage takes (claim → recorded) |
| `queue_depth` | gauge | `stage` | how many jobs are waiting (sampled every 15 s) |
| `oldest_queued_job_age_seconds` | gauge | – | how long the longest-waiting *due* job has waited |
| `llm_calls_total` | counter | `outcome` | model calls: `ok`, `rate_limited`, `server_error`, `client_error`, `timeout`, `error` |

`llm_calls_total` is counted in `app/clients/ai_client.py`, so every call
is included whichever feature makes it. A Gemini fallback to the second
model counts as one call.

**The queue gauges are sampled, not counted.** Other workers and the web
app add jobs too, so each worker reads the queue from the database every
15 seconds. With several workers, every one reports the same number: use
`max()`, not `sum()`.

## Local Prometheus + Grafana

```powershell
docker compose -f observability/docker-compose.yml up -d
cd agent-service; .\.venv\Scripts\python -m app.worker     # serves :9100
```

- **Grafana:** http://localhost:3003, dashboard **Ingestion worker**, no
  login (anonymous admin, local only).
- **Prometheus:** http://localhost:9090. Targets → `ingestion-worker` should
  be **UP**.

Stop the stack with `docker compose -f observability/docker-compose.yml down`.

Everything is provisioned from files, so there is nothing to click:

| file | |
|---|---|
| `observability/prometheus.yml` | scrapes `host.docker.internal:9100` every 15 s |
| `observability/grafana/provisioning/` | the Prometheus datasource and dashboard loader |
| `observability/grafana/dashboards/ingestion-worker.json` | the dashboard |

The dashboard panels:
- stats: queued jobs, oldest due job (orange > 1 min, red > 5 min), dead
  jobs in the last hour, LLM errors in the last 15 minutes;
- graphs: jobs finished per minute by outcome, queue depth by stage, job
  duration p50/p95 by stage, LLM calls per minute by outcome.

Several worker processes: give each its own `WORKER_METRICS_PORT` and add the
ports to `prometheus.yml`.

## What to alert on (if this ran in production)

| alert | rule | why |
|---|---|---|
| Backlog growing | `max(oldest_queued_job_age_seconds) > 300` for 10 min | jobs are due and nobody is taking them: workers down or overloaded |
| Jobs dying | `increase(jobs_processed_total{outcome="dead"}[1h]) > 0` | someone needs to look at the admin queue's Dead tab |
| Provider trouble | `rate(llm_calls_total{outcome=~"rate_limited\|server_error"}[5m]) / rate(llm_calls_total[5m]) > 0.2` | retries will pile up; check quota and status |
| Leases being lost | `increase(jobs_processed_total{outcome="lost_lease"}[1h]) > 0` | jobs run longer than their lease, or a worker is stalling |

Queue depth alone is not a good alert: a big queue that is draining is
healthy. The age of the oldest due job is.

## Verified (2026-12-11)

With the stack up, the worker running on FakeLLM and three uploads through
the web app:
- the worker's `/metrics` showed 3 jobs succeeded per stage and
  `llm_calls_total{outcome="ok"} 6`;
- Prometheus reported the target **up** and returned the same counts;
- Grafana showed the provisioned datasource and dashboard, and all 9
  panel queries ran without errors;
- the worker's log lines were JSON with the job fields above.
