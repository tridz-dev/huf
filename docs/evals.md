# Evaluations

Feature flag: **Agent Settings > Enable Evaluations** (`huf_evals_enabled`, default off). With the flag off the
`huf.ai.evals.api` endpoints raise a permission error.

Capabilities: `evals.read`, `evals.write`, `evals.run` (Huf Admin and Huf Manager by default).

## Evaluation Dataset / Evaluation Case

A dataset holds cases for one target (Agent or Knowledge Source). `case_count` is maintained by the server.
A case has a stable `case_id` (slug, unique per dataset), `input_prompt`, optional expectations and a
`schema_version` (currently 1).

## CSV / JSON import and export

API: `huf.ai.evals.api.import_dataset`, `export_dataset`, `validate_case`.

Limits: 5000 rows, 5 MB. `import_dataset` is a dry run unless `dry_run=0`. Invalid rows are reported with their row number and
skipped; valid rows are written in batches. `mode=upsert` (default) is idempotent by `case_id`; `mode=append`
rejects existing ids.

CSV columns (all optional except `case_id` and `input_prompt`):

`case_id, input_prompt, input_context_json, expected_output, expected_tool_calls_json, forbidden_tool_calls_json,
expected_knowledge_json, max_latency_ms, max_cost_usd, rubric, tags, enabled, origin, origin_doctype, origin_name, provenance_json`

List/object columns are JSON strings in CSV and native JSON in `.json` files (`[...]` or `{"cases": [...]}`).

- `input_context_json`: object (`messages` list, `variables` object, `requester_role` advisory only).
- `expected_tool_calls_json`: `[{"tool": "name", "args_match": {...}}]`.
- `forbidden_tool_calls_json`: `["tool", {"tool": "other"}]`.
- `expected_knowledge_json`: object.

CSV export prefixes cells that start with `= + - @` (tab, CR) with `'` to prevent formula injection; the importer strips
that prefix, so export then import round-trips to semantically equal cases.
