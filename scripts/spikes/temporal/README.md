# Temporal spike (not part of the app)

Evidence for `docs/adr/0004-temporal-evaluation.md`. Nothing under `huf/` imports this directory.
It wraps one HUF agent run in a Temporal workflow using only the public v1 API
(`POST /responses`, `GET /runs/{id}`, `POST /runs/{id}/resume`, `POST /runs/{id}/cancel`).

Status: executed against a Temporal dev server and the stub API `fake_huf_api.py` (see "Verified run" below).
It has not been run against a real HUF site.

    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    temporal server start-dev            # separate shell, Temporal CLI dev server
    export HUF_API_KEY=...  HUF_BASE_URL=http://127.0.0.1:8110  HUF_SITE=huf.localhost
    python worker.py                      # one shell
    python start.py <agent_id> "hello"    # another shell
    python start.py signal <workflow_id> approve

The v1 run status never becomes `requires_action` (see `_to_public_shape` in `huf/api/v1/endpoints/runs.py`), so the
workflow reads the `approval.required` event from `GET /runs/{id}/events` instead (`pending_approvals` activity).

Without a HUF site, use the stub (stdlib only, no LLM):

    python fake_huf_api.py 18110 &       # scripted run: approval.required after 2 s, "noapproval" and "slow" variants
    HUF_BASE_URL=http://127.0.0.1:18110 HUF_API_KEY=x python worker.py

`verify.sh <work-dir>` starts the dev server, the stub and a worker, and runs every scenario below.

## Verified run

What was run: `bash verify.sh` on a remote Linux x86_64 test server, everything on 127.0.0.1, with the stub API
(no real HUF site, no LLM). Date 2026-12-04.

Versions: Temporal CLI 1.10.1 (dev server 1.32.2, SHA-256 checked against the release `checksums.txt`),
`temporalio==1.8.0` on CPython 3.14.10. PyPI has 1.8.0 (abi3 wheel, `requires_python >=3.8,<4.0`, released 2024-10-10);
the latest release at the time was 1.37.0. 1.8.0 installs and imports on 3.14 and ran every scenario, so the pin
stays. No other Python was needed.

| Scenario | Result |
|---|---|
| A. run without approval | start, poll, completion; 4.6 s end to end with a 2 s poll interval |
| B. approval signal after `approval.required` | signal relayed to `/resume` once (`resume_effective` 1); done 3.5 s after the signal |
| B2. signal sent before the approval exists | held by the workflow and relayed when the event appeared; one resume |
| B3. deny | relayed as `deny`; run ended `failed` |
| C. cancel a slow run | workflow cancel reached `/cancel` once; workflow ended cancelled about 1 s later; stub run `cancelled` |
| D. `kill -9` of the worker mid-run, signal sent while no worker was up, restart | workflow resumed from history; 1 run created, 1 resume; completed 5 s after the restart (including the 2 s start-up wait) |
| E. lost reply on `POST /responses` | the run was created, the workflow failed (single attempt), the run is orphaned |
| F. 40 s run | 323 history events (about 8 per second at a 2 s poll) |

Footprint of the dev server while idle to light use: about 110 MB at start and 163 MB at the end, 868 KB SQLite file;
the worker about 60 MB.

Findings fixed in the spike:

- `poll_run` read `response`; the v1 run shape names it `output`.
- `POST /responses` does not honour `Idempotency-Key` (only `/runs/{id}/resume` does), so `start_run` now has a single
  attempt. A retry after a lost reply would otherwise start a second run (scenario E shows the orphan).
- `requires_action` never occurs; approvals are detected from `approval.required`. That event is listed only while the
  approval is pending and event ids are positions in the log, so the activity reads the whole log rather than keeping a cursor.
- `resume` now passes `approval_id` and keys the Idempotency-Key on it.
- Polling inside the workflow is expensive in history (3 activity/timer round trips per poll). A long run needs
  Continue-As-New, a longer interval, or one long-lived activity that heartbeats.

Not verified: behaviour against a real HUF site, the history size of a 30-tool-call run, comparison with
`leases.recover_expired`, multi-worker or production deployment footprint.
