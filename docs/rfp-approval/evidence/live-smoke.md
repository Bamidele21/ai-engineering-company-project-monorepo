# Part 3 live smoke evidence (2026-12-08)

## Environment

- `inventory-api` and `celery-worker` rebuilt with
  `langgraph-checkpoint-postgres==3.2.1`, `psycopg==3.3.9`,
  `psycopg-binary`, and `psycopg-pool`.
- `docker compose up -d --no-deps celery-worker inventory-api`.
- Both containers report `running`; the API root returns
  `{"status":"ok","service":"inventory"}`.

## Routes registered

`GET /openapi.json` includes:

```text
/rfp/tickets
/rfp/tickets/{ticket_id}
/rfp/tickets/{ticket_id}/approval
/rfp/tickets/{ticket_id}/approvals/{department_id}
/rfp/tickets/{ticket_id}/final-document
/rfp/tickets/{ticket_id}/response
```

`GET /rfp/tickets` without a bearer token returns `401`, as expected.

## Postgres checkpointer

The first worker restart exposed a real prefork race: two Celery children ran
`PostgresSaver.setup()` concurrently and one hit
`duplicate key value violates unique constraint "checkpoint_migrations_pkey"`.
`services/rfp/checkpointer.py` now wraps `setup()` in a Postgres advisory lock.

After the fix, both prefork children log:

```text
ForkPoolWorker-1: RFP approval Postgres checkpointer ready
ForkPoolWorker-2: RFP approval Postgres checkpointer ready
```

The Supabase checkpoint tables now exist. A pre-existing, unrelated
`task_queue.dead_letter_tasks` permission warning is still emitted by the
worker; it is not part of the approval path.

## What was not run live

No live business ticket was mutated during this smoke. The complete Parts 1→3
acceptance path was exercised reproducibly offline by
`scripts/run_rfp_approval_e2e.py`; its output is in
[e2e-output.txt](./e2e-output.txt). The live UI/API approval flow uses the same
runner and endpoints and is documented in
[docs/rfp-approval/design.md](../design.md).
