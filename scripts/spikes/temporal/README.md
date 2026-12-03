# Temporal spike (not part of the app)

Evidence for `docs/adr/0004-temporal-evaluation.md`. Nothing under `huf/` imports this directory.
It wraps one HUF agent run in a Temporal workflow using only the public v1 API
(`POST /responses`, `GET /runs/{id}`, `POST /runs/{id}/resume`, `POST /runs/{id}/cancel`).

Status: written but NOT executed (no Temporal server was started during the evaluation).
Run it as part of the one-day spike in the ADR.

    python -m venv .venv && . .venv/bin/activate
    pip install -r requirements.txt
    temporal server start-dev            # separate shell, Temporal CLI dev server
    export HUF_API_KEY=...  HUF_BASE_URL=http://127.0.0.1:8110  HUF_SITE=huf.localhost
    python worker.py                      # one shell
    python start.py <agent_id> "hello"    # another shell
    python start.py signal <workflow_id> approve

The `requires_action` status in `workflow.py` is an assumption: the v1 run shape does not map it
today (see `_to_public_shape` in `huf/api/v1/endpoints/runs.py`); the spike should use
`GET /runs/{id}/events` (`approval.required`) instead. This is one of the spike's questions.
