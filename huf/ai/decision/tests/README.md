# Decision runtime tests

Two styles live side by side. Run each the way it expects, or it will look like it
passed (or skipped) without running.

## unittest / FrappeTestCase modules (most of them)

```bash
bench --site <site> run-tests --app huf --module huf.ai.decision.tests.test_api_setup
```

Prints a per-test list and an `OK` / `FAILED` summary.

## pytest-style modules

These use plain `test_*` functions, plain `Test*` classes, `pytest.mark.parametrize`
or `pytest.raises`, so `bench run-tests` imports them but runs no cases and prints no
summary (it still exits 0). Run them with pytest from the bench virtualenv:

```bash
# in the app repo root, with the bench virtualenv's python
HUF_TEST_SITE=<site> <bench>/env/bin/python -m pytest -q -rs \
    huf/ai/decision/tests/test_advice.py \
    huf/ai/decision/tests/test_persistence.py \
    huf/api/v1/tests/test_auth_device_unit.py \
    huf/api/v1/tests/test_identity_handshake.py \
    huf/api/v1/tests/test_openapi.py \
    huf/api/v1/tests/test_registry.py \
    huf/api/v1/tests/test_responses_and_ratelimit.py
```

(`test_registry` also exists under `huf/ai/decision/tests/`.)

Run from the repo root so `pyproject.toml` loads the site-context plugin.

### Why some cases skip

Without `HUF_TEST_SITE` no Frappe site is bound under plain pytest. Cases that need
one (`frappe.set_user`, `frappe.session`, `frappe.db`) are turned into skips with the
reason "needs a Frappe site context", for example 15 of 19 in
`test_responses_and_ratelimit` and 4 of 8 in `test_identity_handshake`. That is an
environment gap, not a product bug: with `HUF_TEST_SITE` set to a bench site
(`allow_tests` on, bench services up) all of them run and pass (27 passed, 0 skipped
for those two modules). Prefer a throwaway
site over one that holds data you care about.

## One command for everything

`run_suite.py` sorts every `test_*.py` in `huf/ai/decision/tests` and `huf/api/v1/tests`
by style (it reads each module's AST) and runs each with the runner it needs: `bench
run-tests` for FrappeTestCase / unittest modules, pytest for plain-function and plain-class
modules. A module that mixes both styles runs under both.

```bash
python huf/ai/decision/tests/run_suite.py --bench ~/frappe/benches/<bench> --site <site>
python huf/ai/decision/tests/run_suite.py --list     # show the split only
```

`bench` must be on `PATH`; pytest uses the bench virtualenv's python. The exit status is
non-zero when either runner fails.

## Live REST conformance script (optional)

`e2e/rest_conformance.py` is a stdlib-only script that drives `/api/v1/decisions/*` on a
running site with real API keys (see its docstring for the `HUF_KEY_*` variables). It is not
collected by any test runner. It creates calls and keys' usage on the target site, so point it
at a throwaway bench. Its run body uses the policy's declared input name (`state.request`).

## Test hygiene

`setup_deployment` and `test_deployment` commit, so rows they create survive
`FrappeTestCase`'s rollback. Tests that call them purge their own providers, AI Models
and deployments in `tearDownClass` / `tearDown` (see `_purge_provider` in
`test_api_setup.py`; `DecisionAPITestBase` purges its provider, model, deployment and users in
`tearDownClass`). Do the same in any new test that commits, and never assert on
site-wide state (for example catalog readiness across all AI Providers) without
scoping it to the rows the test created.

## Network

No test here may open a real connection. Transport tests inject an `opener`;
connection-time DNS checks patch `socket.getaddrinfo` and `socket.create_connection`.
