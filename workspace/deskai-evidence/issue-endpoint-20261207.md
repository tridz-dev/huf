# Lending issue endpoint recheck — 2026-12-07

## Result

The requested concurrent HTTP race run did not execute. The temporary actor setup failed in Frappe's User post-save path with `UnboundLocalError` in `frappe.locale.get_locale_value` (the local variable `value` is unbound). No issue or return endpoint requests were sent, so there are no race status codes or deadlock timings to report.

## Checks completed

- Target was the disposable `huf-dai-studio.localhost` site on local port 8360. Registry showed the `huf-dai-studio` bench running with no public host.
- HTTP ping to that site returned **200** with `{"message":"pong"}`.
- The bench-linked `huf/ai/deskai/studio_authoring/lending.py` compared byte-for-byte equal to `huf-deskai-integration/huf/ai/deskai/studio_authoring/lending.py` (`cmp` exit 0). This confirms the site imports the current integration snapshot for that module.
- The fixture registration was `benchmark_lending_v1`. Before and after the failed setup, counts remained 3 Books, 3 Borrowers, and 3 Loans. The loans were the existing benchmark fixtures; no temporary `RACE` loan remained. Neither attempted temporary actor account exists.
- Existing integration evidence directory contained the resume notes but no prior issue-endpoint report or reusable harness file was found in the expected `workspace/deskai-evidence` path.

## Coverage not obtained

No free-book race attempts ran, so the expected one-success/one-validation-conflict result, the single-active-loan invariant under concurrency, restricted-actor HTTP status, and return-control HTTP statuses remain unverified. No deadlock occurred during this attempt because it did not reach the endpoint race; deadlock behavior is therefore undetermined.

## Isolation and cleanup

No source files were changed. The failed console setup was checked afterward: registration was unchanged, fixture counts were unchanged, and no temporary actors or loans remained. No external URL was used or published. The temporary setup script and credential scratch file were kept under `/dev/shm`; no credential file was created by the failed setup.

## Safe next diagnostic

Repair or bypass the disposable site's language lookup issue in the test-actor setup, then rerun the HTTP harness with fresh fixture names and a `finally` cleanup. Capture each request's HTTP code and elapsed time; if a request times out, stop issuing further race traffic and collect the local bench/web/worker and MariaDB lock-wait diagnostics before cleanup.
