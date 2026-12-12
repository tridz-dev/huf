# Local CI gate (`scripts/ci_local/`)

## Purpose

Runs the same gate as the GitHub Actions workflows (`server-tests.yml` backend shards, plus the static job:
repo layout, guard tests, standards, frontend `npm ci`, typecheck, vitest, build) on a remote test server through the
`rts` CLI. Use it when GitHub Actions is unavailable, or for heavy runs that do not fit on the local machine. It never
pushes to GitHub: the commit goes to a bare repo on the test server via `rts sync`.

## Usage

```
scripts/ci_local/ci_local.sh <sha|ref> [benches]     # benches = parallel backend lanes, 1..10, default 3
scripts/ci_local/ci_local.sh --dry-run <sha|ref> [benches]
scripts/ci_local/test_dry_run.sh                      # offline test of argument parsing and the dry-run path
```

`ci_local.sh` syncs the commit, starts one fresh bench per lane (each lane runs a share of the 10 backend shards of
`.github/scripts/shard_backend_tests.py`) plus the static job in parallel, fetches the evidence, classifies failing
modules, prints one summary table and tears everything down (benches, redis daemons, containers, remote run dir),
also on failure. `--dry-run` (or `DRY_RUN=1`) resolves the commits and prints the plan without touching any remote.

Environment variables: `BASELINE_REF` (default: merge-base with `BASE_BRANCH_REF`, default `github/pre-develop`, or
`<sha>^` when they coincide), `RTS_SERVER` (key in `~/.config/rts/servers.yaml`, default the first one), `CLASSIFY=0`,
`STRICT_FLAKY=1`, `KEEP_RUN=1`, `NO_STATIC=1`, `HUF_REPO`, `EVIDENCE_ROOT` (default `~/.local/state/huf-ci-local`).
`lane.sh` also accepts `RERUN_FILE` (run only the listed modules), `REUSE_BENCH`, `FRESH_SITE`, `KEEP_BENCH`,
`MODULE_TIMEOUT`.

## Exit codes

- `0`: clean pass relative to baseline (no static failure, all 10 shards reported, every failing module is KNOWN,
  PRE-EXISTING or FLAKY).
- `1`: a REAL failure, an unclassified failure, a static failure, a missing shard result or an infrastructure problem.
- `2`: usage error, unknown commit, or a missing required tool.
- `4`: the test server is unreachable.

## Classification

Every failing module that is not in `KNOWN_FAILURES` is rerun on a baseline bench (the baseline ref) and on a second
fresh site of the same commit:

- PRE-EXISTING: fails on the baseline and on the fresh site. Not fatal; add it to `KNOWN_FAILURES` or fix it.
- FLAKY: passes on rerun. A warning only (fatal with `STRICT_FLAKY=1`).
- REAL: passes on the baseline but fails on the fresh site of this commit (also modules new in this commit that fail
  again). Fatal.

## KNOWN_FAILURES

One module per line, `<module>  # why, with proof it fails on the baseline`. Listed modules are reported as KNOWN, are
not classified and are not fatal. Keep it short and delete entries when the cause is fixed.

## Requirements

- the `rts` CLI configured for a remote test server (`~/.config/rts/servers.yaml`), with passwordless `ssh` to it
- `git`, `jq`, `ssh`, `scp` locally
- on the server: `uv`, `tmux`, MariaDB, redis, node, and the `fbench` wrapper under `~/rts/bin`

## Environment notes

These mirror the GitHub workflow and each one fixed a false failure when run on a bench:

- Only redis runs. No web server, socketio, workers or scheduler: background workers writing to the site cause 1020
  "Record has changed" errors.
- Every shard gets a fresh site, as in CI. A lane runs several shards, so the site is recreated between them.
- Redis is flushed per shard. Nothing consumes the RQ queue, so enqueued jobs pile up and the "too many queued
  background jobs" guard starts failing later shards.
- `host_name` and `developer_mode` are stripped from `site_config.json`. `fbench` adds them for dev benches; a CI site
  has neither, and they change public URL resolution and doctype caching.
- `pytest` is installed in the bench env and in a throwaway venv for the guard tests.
- `frappe_whatsapp` is pinned to the same commit as the workflow, and each module runs with a 900 s timeout.
