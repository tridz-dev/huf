# ADR 0004: Temporal evaluation as a durable execution layer

Status: Proposed
Date: 2026-12-03
Depends on: ADR 0002 (distributed runtime)

This ADR is a decision record only. It changes no behaviour. ADR 0002 listed
Temporal under "Explicitly not built" and said to reopen it only if Stage 3 can
not meet recovery requirements. This record does the deferred evaluation and
says what evidence would reopen the question.

Source note. Statements about HUF are checked against the code on
`github/pre-develop` at commit 08918fd50 and cite files. Statements about
Temporal come from its public documentation, cited by page name, and were not
re-verified against a running cluster in this evaluation, except where the
spike update below says otherwise. Where a number or
limit matters, the spike below must confirm it before anyone relies on it.

## Context

What HUF needs from a durable execution layer:

1. Run attempts: one run may be tried more than once, with a record of each try.
2. Leases: a worker holds a time-bound claim; expiry is the liveness signal.
3. Crash-safe retry: a lost worker never leaves a run stuck or silently dropped.
4. Idempotent tool-call replay: a retried run must not repeat a write or an
   external side effect.
5. Approvals as signals: a run can wait for a human decision and resume.
6. Long-running agent runs: minutes to hours, with a human or a timer in between.
7. Scheduling: due agents, automations, flows and evals.
8. Cancel: cooperative cancellation reaching a running loop.
9. Event streaming: ordered, resumable events to UIs and API clients.
10. Multi-tenant isolation: per-user quotas, per-pool scope, no cross-tenant access.
11. Self-hosted simplicity: a Frappe bench operator can run it without new
    infrastructure expertise (today: MariaDB, Redis, bench workers).

## What the runtime foundation already provides

| Need | Where | What it does |
|---|---|---|
| Attempts and leases | `huf/ai/runtime/leases.py` | `begin_attempt`, `renew`, `release`; lease owner and expiry on the Agent Run row; guarded single-statement UPDATEs so two workers or sweepers cannot both win. Dark unless `huf_run_leases` is set. |
| Crash-safe retry | `leases.py` (`select_expired`, `retry_decision`, `requeue_expired`, `fail_expired`, `recover_expired`) | An expired lease re-queues the run as attempt + 1 if the retry policy allows and no external effect is in an unknown state; otherwise it fails with an explicit message. Retry limit comes from the pool failure policy (`max_attempts_for`). |
| Idempotent tool-call replay | `huf/ai/runtime/idempotency.py`, `ledger.py` | Attempt-independent key `sha256(run, call_sig(tool, args), ordinal)`. On attempt > 1 a completed write or external call is answered from the stored result; reads re-execute. The ledger is the Agent Tool Call row. |
| Approvals | `huf/api/v1/endpoints/approvals.py`, `runs.py` (`handle_resume_run`) | Pending approvals are listed and decided through the API; resume is idempotent through an Idempotency-Key. Approval state lives in HUF doctypes, not in a waiting process. |
| Cancel | `huf/ai/run_control.py`; `POST /runs/{id}/cancel`; `dispatcher/claim.py` cancel poll | Cooperative, idempotent marker polled by the loop and by runners. |
| Event streaming | `huf/api/v1/endpoints/runs_events.py`; `dispatcher/events.py` | Ordered, replayable event log with `Last-Event-ID` resume, JSON or SSE; ordered event batches from runners. |
| Dispatch and routing | `huf/ai/runtime/queues.py`, `pools.py`, `admission.py` | Central queue router, Runtime Pools with concurrency cap, Redis-based admission (self-healing slots) and per-user tenant quota. |
| Remote execution | `huf/ai/runtime/dispatcher/` (`claim.py`, `core.py`, `broker.py`, `events.py`), `runners.py` | Runner protocol: pool-scoped runner identity, claim, signed per-claim lease token fencing stale attempts, checkpoints, privileged tool broker. Dark unless `huf_runner_api_enabled`. |
| Scheduling | `huf/hooks.py` `scheduler_events` | Frappe scheduler entries for scheduled agents, automations, flow schedules, evals. Cron-like, at-most-polling-interval granularity. |

Known limits of the foundation (stated so the gap table is honest):

- Recovery is bounded by the lease TTL (`LEASE_TTL_S` = 3 x 180 s heartbeat), so
  a crash is detected in minutes, not seconds.
- Retry restarts the run from a snapshot of the conversation and replays through
  the idempotency ledger. It does not resume mid-model-call; a half-streamed LLM
  response is lost and regenerated (and billed again).
- State lives in MariaDB and Redis. Redis loss loses admission and cancel markers
  (admission self-heals; the cancel marker is short-lived by design).
- Approvals hold no process; resuming re-enqueues. This is robust but means a
  long wait costs nothing and also that there is no timer or escalation
  primitive beyond the scheduler.
- Scheduling granularity and exactly-once firing are those of the Frappe
  scheduler, not a dedicated scheduler service.

## The Temporal model, briefly

From the Temporal documentation (pages: "Temporal Workflow", "Temporal Activity",
"Workers in production", "Task Queues", "Signals, Queries, & Updates",
"Retry Policies", "Schedules", "Event History", "Versioning", "Temporal
Service self-hosted guide", "Temporal Cloud pricing"):

- A Workflow is durable code. Its progress is persisted as an event history; after
  a crash it is rebuilt by replaying that history on a worker.
- Therefore workflow code must be deterministic. Network calls, clocks,
  randomness and LLM calls belong in Activities, whose results are recorded in
  the history. Activities are at-least-once and should be idempotent.
- Activities carry retry policies and timeouts (start-to-close, heartbeat). A
  heartbeat timeout detects a lost activity worker.
- Signals deliver external input (such as an approval) to a running workflow.
  Queries read state. Updates are request/response with validation.
- Workers poll Task Queues; the service does not call out to workers. A
  workflow or activity is routed by queue name.
- Event history has size limits per execution; long executions use
  Continue-As-New to reset it.
- Changing workflow code while executions are open requires versioning (patching
  or worker versioning).
- Schedules are a server-side primitive for periodic starts.
- Namespaces provide logical isolation inside a cluster.
- Operations: a self-hosted Temporal Service is a set of services (frontend,
  history, matching, worker) backed by a persistence store (Cassandra, MySQL or
  PostgreSQL) and, for visibility, either that database or Elasticsearch/OpenSearch.
  The Temporal Cloud alternative is usage-priced (actions and storage); consult
  its pricing page for current figures rather than relying on any number here.
  A local dev server exists (`temporal server start-dev`) and is not a production setup.

## Fit and gap

| Need | Runtime foundation | Temporal | Gap or note |
|---|---|---|---|
| Run attempts | Attempt counter on the row, per-attempt ledger fields | Activity attempt numbers and full history | Temporal richer; HUF's is already visible in the existing UI and API. |
| Leases | Lease owner and expiry, guarded UPDATEs, fenced tokens | Task timeouts and activity heartbeats | Equivalent in function. Temporal detects loss faster when heartbeat timeouts are short. |
| Crash-safe retry | Lease expiry recovery, retry policy per pool | Automatic activity retry with backoff; workflow replay | Temporal stronger for multi-step orchestration; HUF is adequate for single-run retry. |
| Idempotent tool replay | Ledger keyed on call signature, answers from stored result | Activity results are recorded and not re-executed on replay | Tool-level idempotency is still HUF's job under Temporal (activities are at-least-once). The ledger stays needed. |
| Approvals | API decision then resume re-enqueues | Signal to a waiting workflow, optionally with timeout | Temporal is a natural fit and gives timers and escalation. HUF's is simpler and has no always-on waiting process. |
| Long-running runs | Resume re-queues; each leg bounded by lease TTL and job timeout | Native; Continue-As-New for long loops | Temporal better when a single run spans hours with waits. |
| Scheduling | Frappe scheduler `scheduler_events` | Schedules (catch-up, overlap policies, backfill) | Temporal better semantics; HUF's is sufficient for current features. |
| Cancel | Cooperative marker, polled | Native cancellation delivered to workflow and activities | Equivalent; Temporal propagates cancel to activities with heartbeats. |
| Event streaming | Replayable event log from DB, SSE | Not a streaming bus; history is for replay, not live token streams | Streaming to UIs stays HUF's job either way. |
| Multi-tenant isolation | Per-user quota, pool-scoped runner tokens, Frappe permissions | Namespaces and task-queue separation | Isolation of data and permissions would still be enforced in HUF; Temporal adds a second place tenancy must be modelled. |
| Self-hosted simplicity | Uses the bench's MariaDB and Redis | Adds a cluster and its own database (and often a search store) | Largest gap against Temporal. |
| Observability of workflow state | Agent Run and Agent Tool Call doctypes, existing UI | Temporal Web UI and history | Two sources of truth unless one is made canonical. |

## Options

### A. Keep the RQ-based runtime (status quo plus the merged foundation)

Pros: no new infrastructure, one source of truth, already merged and tested,
dark-by-default flags exist, works on every self-hosted bench. Cons: retry
restarts at run granularity; scheduling and approval waits have only
scheduler-level semantics; each new durability feature is HUF's to build and
maintain.

### B. Temporal as an optional executor behind the dispatcher

The dispatcher/runner protocol already separates "who executes a run" from "what
a run is". A Temporal executor would be one more Executor kind (see
`huf/ai/runtime/executors.py`): HUF keeps `Agent Run` and `Agent Tool Call` as
the canonical records and enqueues a workflow instead of an RQ job for pools
that opt in. Workflows hold orchestration only; every HUF side effect stays an
activity calling the HUF API with the existing idempotency key. Pros: opt-in,
no change for self-hosters, a path for hosted or large deployments, reuses
approvals and the ledger. Cons: two execution backends to test and support;
status must be mirrored from Temporal into `Agent Run`; the Temporal client and
cluster become an optional dependency.

### C. Temporal only

Pros: one durability model, strongest semantics. Cons: every self-hosted
install must run a Temporal Service, the existing leases, recovery sweepers and
queue router would be retired or rewritten, large migration risk, and
the Frappe-native scheduler and doctype-centric UI would need re-plumbing. This
contradicts the self-hosted simplicity need and ADR 0002's staged, additive approach.

## Risks

- Operational burden: a self-hosted Temporal Service is a multi-service system
  with its own database, upgrades, retention settings and monitoring. For a
  product most users install with `bench get-app`, this is the dominant cost.
- Determinism with LLM calls: model calls, tool calls and any time or randomness
  must be activities. Agent loops with dynamic tool choice are workflows whose
  structure is decided at runtime; that is allowed (the history records each
  decision) but code review must keep non-deterministic calls out of workflow
  code. Streaming tokens are not a good fit for activity results; large payloads
  need references, not inline history entries.
- Event history size: long agent conversations with many tool calls need
  Continue-As-New and payload discipline. Observed: polling a run every 2 s from the workflow
  costs about 8 history events per second.
- Versioning: changing workflow code while runs are open needs patching or
  worker versioning discipline on every release, which a bench `migrate` flow
  does not currently model.
- Two sources of truth: Temporal history and HUF doctypes can disagree after
  partial failures unless HUF is declared canonical and Temporal state is
  derived.
- Cost and lock-in: Temporal Cloud is usage-priced; self-hosting trades that for
  operations staff time.
- Security: workers and the Temporal Service would see run payloads; a codec
  or encryption plan is needed, and tenancy would have to be enforced in both systems.

## Decision

Recommend Option A now, with Option B kept as a designed-for extension. Do not
adopt Option C.

Reasoning: the merged foundation already covers needs 1 to 4, 8, 9 and 10 in a
way that works on a stock bench, and needs 5 to 7 are adequate for current
features. The remaining benefit of Temporal (finer-grained replay, native timers
and signals, better scheduling) does not yet justify imposing a cluster on every
self-hoster.

Decision criteria to move to Option B (all should hold):

1. A concrete feature needs durable waits or multi-step orchestration beyond
   lease-bound re-queue, for example runs that wait days for approval with
   escalation, or multi-agent workflows with partial retry.
2. Measured recovery time or duplicate-side-effect incidents on the lease
   runtime exceed an agreed target on a real deployment.
3. At least one deployment is willing to operate Temporal (self-hosted or Cloud)
   and accept it as an optional dependency.
4. The spike below shows the executor can stay behind the dispatcher with HUF
   doctypes canonical and no new permission surface.

## One-day spike plan

A runnable skeleton exists in `scripts/spikes/temporal/` (pinned
`temporalio==1.8.0` in its own `requirements.txt`; not imported by the app). It
wraps one agent run through the public v1 API with an approval signal and cancel.
Update 2026-12-04: it was run against a Temporal dev server (CLI 1.10.1, Python
3.14.10) and a stub of the v1 API, not a real HUF site; results are in the
spike README under "Verified run". Steps 1 to 4 below were exercised with the
stub; steps 3 (recovery compared with leases) and 5 are only partly done. Spike day, in order:

1. (1 h) Start the Temporal dev server, run the worker, run an agent that needs
   no approval; confirm start, poll and completion. Corrected: `POST /responses`
   does not honour `Idempotency-Key` (only `POST /runs/{id}/resume` does), so an
   activity retry after a lost reply can start a second run. The spike gives
   `start_run` a single attempt; real protection needs server-side idempotency on
   `/responses`.
2. (1 h) Approval path: the spike originally assumed a `requires_action` run
   status, which `runs.py` does not map. Done: it now reads the
   `approval.required` event from `GET /runs/{id}/events` (listed only while
   pending), delivers the decision as a signal and relays it to
   `POST /runs/{id}/resume`. Verified with the stub, including a signal sent
   before the approval existed and one sent while no worker was running.
3. (1 h) Kill the worker mid-run and mid-activity; record recovery time versus
   lease recovery (`leases.recover_expired`), and confirm no duplicate write via
   the ledger. Partly done: after `kill -9` of the worker the workflow completed
   5 s after the restart with one run and one resume. Recovery was not compared
   with `leases.recover_expired`, and the ledger was not involved (stub).
4. (1 h) Cancel: cancel the workflow and confirm the HUF run ends as cancelled. Done with the stub: the cancel reached `/cancel` once and the run ended cancelled.
5. (2 h) Measure: history size for a 30-tool-call run (not measured; a 40 s run
   polled every 2 s produced 323 events, so in-workflow polling needs
   Continue-As-New or a heartbeating activity); behaviour when a signal
   arrives while no worker is up; operational footprint of the dev server
   versus a minimal production deployment (processes, database, memory).
6. (2 h) Write up numbers and answer the four criteria above.

Pass: criteria 1 to 4 can be answered with data, and Option B needs no change
to HUF permissions or doctype shape beyond an executor kind.

## What would change this decision

- Toward B or C: a product requirement for days-long waits with timers, strong
  need for sub-run replay (avoiding repeated LLM spend on retry), or a hosted
  offering where HUF operates the cluster itself.
- Toward staying on A: spike shows the operational footprint is large, the
  mirrored status is fragile, or lease recovery proves sufficient in production.
- Against B regardless: if tenancy or approval authority would have to be
  enforced in Temporal rather than in HUF.

## Consequences

- No code in the app changes. Nothing imports `scripts/spikes/temporal/`.
- ADR 0002's "Temporal deferred" line stands, now with explicit reopen criteria.
- Follow-up if criteria are met: an ADR for a Temporal Executor kind, extending
  `huf/ai/runtime/executors.py`, keeping `Agent Run` canonical.
