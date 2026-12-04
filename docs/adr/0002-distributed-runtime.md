# ADR 0002: Distributed Runtime (Pools, Runner, Isolation Tiers)

Status: Accepted
Date: 2026-12-01
Track: 01 (Distributed Runtime and Executor), sub-PR T01-PR0
Plan: `track-01-distributed-runtime-executor.md` (workspace planning notes)
Companion: [`docs/architecture/runtime-pools.md`](../architecture/runtime-pools.md)

This ADR is docs only. It changes no behaviour. It fixes vocabulary, the staged
architecture, the isolation tiers and five decisions (a)-(e) so that the
implementation PRs (T01-PR1 to T01-PR15) do not reopen them.

## Context

Huf runs every agent run, flow step and code-execution job inside Frappe RQ
workers that share the site's MariaDB and Redis. The source brief asked for
queue-first execution, dedicated worker pools, a remote runner, sandbox
providers and three isolation tiers. Several brief statements did not match
the code. They are corrected below so later PRs argue from the code.

### Corrections to the brief (verified against the code)

| Brief claim | Reality |
|---|---|
| #271 "staged scalability" is related work | Closed, draft, docs only. Nothing shipped. Its stage ideas are reused here. |
| Queue-first execution is to be built | Already the default (#362). `run_agent_sync()` in `huf/ai/agent/integration.py` persists an `Agent Run` as `Queued` and enqueues `_run_queued_agent` on `queue="default"`. Conversation queue lock, heartbeat, drain, guarded status transitions and the `sweep_stale_runs` / `sweep_dead_queued_runs` sweepers (`huf/ai/run_control.py`) exist. What is missing is queue *routing*. |
| #498 is a Docker sandbox | It is a thin `docker` CLI wrapper tool (`huf/ai/tools/docker_execution.py`, 264 lines). No Execution Profile, no tier, no image allowlist, no resource limits, no workspace. It is admin-level host control. |
| The Python sandbox is a container | `huf/ai/tools/execution_sandbox.py` is same-host, same-user process isolation (safe builtins, child process, rlimits, env allow-list, broker). It is classed Restricted, never Untrusted. |
| A dedicated code queue exists | Code execution enqueues on `code-execution` (`huf/ai/tools/code_execution.py`, `huf/ai/tools/ssh_execution.py`), but no Procfile, docker or doc config starts a worker for it. On a stock bench these jobs wait forever. T01-PR1 fixes this. |
| Snapshots exist | `snapshot_dir()` only hashes files to detect changed outputs. No archive, restore or versioning. |
| Execution Profile has tiers | Fields are `profile_name, is_builtin, disabled, approval_mode, filesystem_policy, network_policy, allowed_modules, max_wall_time_s, max_cpu_seconds, max_memory_mb, max_output_bytes, permissions`. No tier, provider, pool, capability or concurrency fields. The "Phase 2 dispatcher" mentioned in its `validate` does not exist. |
| Queues are configurable | 42 non-test `queue="default"` enqueues under `huf/ai/`. None read a per-agent, profile or site setting. |

### Related work and its relationship to this ADR

- **#869** (open draft, external intelligence / durable session bridge): a
  *user-operated connected agent* model. Huf does not run the model. Its
  idempotency, state and mailbox primitives are to be reused by T01-PR7 and
  later; T01-PR7+ is gated on the #869 decision. The Huf Runner here is a
  *Huf-managed* model loop, not the same thing.
- **#661** (closed draft, ACP federation): out of scope, except as the
  "external agent runtime" executor kind in T01-PR12.
- **#791** (open, subscription CLI provider): a provider that spawns vendor
  CLIs from the worker. It must later sit behind the sandbox/runner layer and is
  not merged into the runner design.
- **Desktop executor** (`huf/ai/desktop/executor.py`): Redis-held leases,
  device-key proof, per-run mutation ledger with replay guard, slots and
  cancel. It is the template for the runner protocol.

## Vocabulary

Names below are the names code must use.

- **Pool** (`Runtime Pool`, T01-PR3): a named set of workers bound to one RQ
  queue, with concurrency cap, priority, deadline, required capabilities,
  tenant quota and failure policy.
- **Executor**: anything that executes a run or a tool call for Huf: a Frappe
  pool worker, the desktop executor, a headless Huf Runner or an external agent
  runtime. Unified registry in T01-PR12.
- **Runner** (Huf Runner, T01-PR9): a headless Executor process with no DB or
  Redis access that talks to the Huf Runner API over HTTPS.
- **Provider** (sandbox provider, T01-PR10): the backend that isolates code:
  `local_python`, `ssh`, `docker_local`, `docker_remote`, `desktop`, later cloud.
- **Workspace** (T01-PR13): a persistent, bindable file area used by runs.
- **Lease**: a time-bounded, renewable claim by one executor on one run attempt
  (T01-PR4, T01-PR8). Lease expiry is the only liveness signal.
- **Attempt**: one execution try of an `Agent Run`. Retries create attempts,
  never new statuses.
- **Manifest** (T01-PR6): the frozen, signed, Frappe-free input of one attempt
  (agent config, profile snapshot, tools, credential refs). The loop reads only
  the manifest.

## Decision: staged architecture

```
Stage 1  (today)     web -> Redis/RQ[default] -> Frappe worker -> LLM / sandbox
Stage 1b (PR1-PR5)   web -> queue router -> RQ pool queues
                     (interactive / background / code / flow / knowledge / automation / housekeeping)
                     -> dedicated bench workers (optionally on other servers sharing DB + Redis)
Stage 2  (PR4, PR6)  pool workers hold a lease on an attempt; the manifest is the only loop input
Stage 3  (PR7-PR9)   Runner (no DB/Redis) <-HTTPS-> Huf Runner API
                     (register, claim, lease, heartbeat, events, cancel, privileged-op broker)
```

Each stage is additive and dark by default (`huf_*` site-config flags default
off). `Agent Run.status` gains no new values in any stage.

### Explicitly not built

- **Temporal** (or any external workflow engine): deferred. RQ plus leases and
  attempts covers the brief's durability needs. Reopen only if Stage 3 can not
  meet recovery requirements.
- **Autoscaling**: pools carry an informational `autoscaling_hint` only.
- **MicroVM provider**: built as an opt-in, Untrusted-only provider (see "Untrusted hardening: gVisor and microVM"); live execution on hardware is not yet verified.
- **New `Agent Run` statuses**: never. The frontend and sweepers key on them.

## Decision: isolation tiers

| Tier | Meaning | Allowed providers |
|---|---|---|
| Trusted | Admin-governed access to real hosts. Can damage the host by design. | `ssh`, existing Docker CLI tool, desktop executor |
| Restricted | Limits user mistakes, not adversaries. | same-host restricted Python (`local_python`), dedicated restricted container |
| Untrusted | Assumes hostile code. | hardened container provider (T01-PR10+), optionally under gVisor, or the `microvm` provider |

Two orderings apply. For running hostile code, isolation strength is
Untrusted-capable > Restricted > Trusted. Separately, host-control tools (SSH,
Docker CLI, desktop) require exactly Trusted, so a Restricted or Untrusted
profile never satisfies them. `satisfies(profile_tier, required)` (T01-PR2)
implements both rules from the table below.

### Minimum tier per tool kind

| Tool / capability | Required profile tier | Notes |
|---|---|---|
| Restricted Python (`code_execution`) | Restricted | cannot be declared Untrusted |
| Flow code node | Restricted | runs on `huf_flow_code_queue` |
| SSH execution | Trusted | admin host access |
| Docker CLI tool (#498 wrapper) | Trusted | `--privileged`, docker.sock, `-v /:/`, host namespaces rejected under `huf_enforce_isolation_tier` (T01-PR2) |
| Desktop workspace / local tools | Trusted | user's own machine, device-key proof |
| Hardened container provider | Untrusted allowed | T01-PR10; plain runc is a documented limitation |
| Runner-executed tools | tier of the runner's pool profile | T01-PR9 |

Enforcement ships warn-only behind `huf_enforce_isolation_tier` (default 0)
in T01-PR2 and becomes enforcing in a later release.

## Decision: Stage 3 runner trust model

- A runner never holds DB credentials, Redis access or LLM provider keys by
  default.
- Credentials are references in the manifest and resolved inside Huf.
- Privileged operations (Frappe document writes, provider calls when keys are
  not delegated) go through the privileged-op broker in the Runner API.
- Every runner call is authenticated, scoped to one pool and audited.

## Decisions (a)-(e)

### (a) Runner credential and manifest signing key

**Outcome: a dedicated `Runner Token`, not reuse of `Huf API Key`.**

- Key material: 256-bit random secret shown once at creation.
- Storage: only a salted hash (Frappe `Password`-style hashing is not used
  because the secret is never decrypted); lookup by a public token id prefix.
- Scope: exactly one Runtime Pool. A token can not claim jobs in another pool.
- Rotation: a pool may have two active tokens; old token gets an expiry
  (default 24 h overlap); revocation is immediate and kills open leases.
- Reason: `Huf API Key` is a user-scoped API credential with user permissions.
  A runner is a machine principal with pool scope; mixing them would let a
  runner act as a user.

**Manifest HMAC key (T01-PR6):** a per-site key derived with HKDF from the
site `encryption_key` and a stored key generation number. The manifest header
carries `kid` (the generation). Rotation increments the generation; verifiers
accept the current and previous `kid` for an overlap window (default 24 h,
site config `huf_manifest_key_overlap_s`).

### (b) Tenant definition for quotas, and priority queues

**Outcome: tenant = user by default; role is an optional cap.** Huf is
single-site Frappe, so the site is not a useful tenant. Pool `tenant_quota`
holds per-user caps with optional per-role caps; the stricter one wins.
Quotas are enforced server-side only.

Priority queue names (high/low suffixes) are generated only through the
T01-PR1 `resolve_queue`, so name validation and the queue doctor cover them.
RQ has no native priority; priority means separate queues and workers.

### (c) Credential model for runners

**Outcome: T01-PR8 ships a minimal per-run, revocable credential lease.** The
runner asks the Runner API for a short-lived credential scoped to one attempt;
it expires with the lease and is revoked on cancel. Runner-local provider keys
are an explicit per-pool opt-in, recorded as a deviation and audited.

### (d) Restricted / Untrusted deviations from the brief

**Outcome: recorded deviations.**

- The brief defined Restricted as a "dedicated restricted container". Huf
  relaxes this: same-host RestrictedPython (`execution_sandbox.py`) counts as
  Restricted. It does not count as Untrusted.
- Untrusted on plain runc Docker (T01-PR10) is a documented limitation unless
  the site sets `huf_docker_untrusted_runtime` to `runsc` (gVisor), see below.
- The microVM provider is available but opt-in and unverified on real hardware, see below.

### (e) Backfill of the built-in Trusted profile

**Outcome: by capability, not by name.** The T01-PR2 patch sets
`isolation_tier = Trusted` on any profile that unlocks SSH or Docker tool use
(the built-in Trusted Python profile included). Other built-ins: Restricted,
Flow Scratch and Blocked become Restricted; unknown legacy profiles become
Restricted. The patch writes a migration report listing every affected agent
and profile before `huf_enforce_isolation_tier` may be turned on.

## Consequences

- T01-PR1 to T01-PR6 can proceed in parallel lanes on fixed names.
- `huf/ai/agent/integration.py` is not grown; new code goes in a new
  `huf/ai/runtime/` package (Frappe-free `core/`, adapters beside it).
- Review: owners of #869 and of the desktop executor sign off on the
  vocabulary and runner model before T01-PR7.

## Untrusted hardening: gVisor and microVM

Both options are off by default and add a second isolation boundary under the
same hardened `docker run` argv (no network, read-only root, all capabilities
dropped, non-root, no mounts, no docker socket). Every argv is also passed
through the shared host-privilege policy (`reject_docker_args`) before it runs.

**gVisor (`runsc`) for `docker_local` and `docker_remote`.** Set the site config
`huf_docker_untrusted_runtime` to `runsc`. Every Untrusted run then uses
`--runtime runsc`. A profile may also set `provider_config` `{"runtime": "runsc"}`;
an Untrusted profile asking for any other runtime while the site requires `runsc`
is refused. If the daemon (local, or the remote host over SSH) does not list
`runsc`, the run fails closed with a clear error and a `Huf sandbox runtime`
entry in the Error Log. It never falls back to `runc`. Other tiers are unaffected.

**MicroVM provider (`microvm`).** The same container argv run with a Kata runtime
(`kata`, `kata-qemu`, `kata-clh`, `kata-fc`), so each run gets its own guest
kernel. It drives the local Docker CLI and needs no new daemon. Site config:
`huf_microvm_provider_enabled`, `huf_microvm_image_allowlist`,
`huf_microvm_default_image`, `huf_microvm_runtime` (default `kata`). On the
Execution Profile, choose provider `microvm`, tier Untrusted (any other tier is
rejected at save and refused at run), and optional `provider_config`:
`template` (image from the allowlist), `runtime`, `cpu` (1 to 8), `memory_mb`,
`idle_timeout_s` (caps how long one VM runs; VMs are not reused) and `network`
(only `none`). A Network Access Policy, broker capabilities and persistent
workspaces are refused, never ignored.

Capability probe: `MicroVMProvider().probe()` reports installed runtimes, whether
gVisor and Kata are registered, and whether `/dev/kvm` exists. The provider
refuses to run (and writes an audit event) when the Kata runtime is not
registered in Docker or `/dev/kvm` is missing.

What is verified: argv construction, the runtime allowlist, fail-closed paths
(provider disabled, runtime missing, no KVM, daemon down, tier mismatch, image
not allowlisted), the policy check, tier classification and profile validation,
all with a faked Docker CLI and, for profile validation, on a bench.

What is not verified: starting a real VM or a real `runsc` container. That needs
a host with Kata or gVisor installed and, for Kata, hardware virtualisation.
Performance, guest image compatibility and escape resistance are untested.
Treat the isolation claim as unproven until a hardware run is recorded.
