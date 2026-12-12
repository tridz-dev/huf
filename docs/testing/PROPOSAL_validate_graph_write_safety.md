# Proposal: write-safety check for `tool.call` nodes in `validate_graph`

Status: proposal only. Publish behaviour of `validate_graph` (huf/ai/graph/validator.py) is unchanged.

## Observation
`validate_graph` accepts a `tool.call` node that invokes a write tool with no recovery path and no
idempotency key. If the run is retried (worker restart, queue redelivery, user re-run), the write can happen twice.

## Proposal
1. Classify a `tool.call` as writing when its tool is in the computed permission envelope `write` set
   (the same set already used by the `contract.permission_envelope.write` check).
2. For a writing node, add a **warning** (not an error) when it has neither
   - an `idempotency_key` in its config (derived from run id + node id by default), nor
   - an `on_error` / recovery edge.
3. Ship as a warning for one release, then promote to an error in the strict validation profile only.
4. Runtime: have the executor pass a default key of `<run_id>:<node_id>` so most graphs need no change.

## Tests to add with the change
- writing node without key or recovery: one warning with a stable code.
- same node with a key, or with a recovery edge: no warning.
- read-only tool node: no warning.
