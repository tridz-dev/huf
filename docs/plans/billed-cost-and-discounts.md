# Billed-cost reconciliation and negotiated discounts

Status: plan (phase 1 in this PR). Stacked on #1196 (`fix/llm-cost-accuracy`).

## 1. Goals

- Compare Huf's estimated cost with what the provider actually billed, per day and model, and show variance and coverage.
- Let an organization record negotiated discounts so the cost Huf stores is net of the agreement.
- Never change historical runs. Reconciliation is read-only with respect to runs.

## 2. Part A: negotiated discounts

### 2.1 Schema

AI Provider gets a "Pricing agreement" section:

| Field | Type | Notes |
|---|---|---|
| discount_type | Select | None (default) / Percent / Negotiated rates |
| discount_percent | Percent | used when type = Percent |
| valid_from, valid_to | Date | optional; empty = open ended |
| apply_discount_to_provider_reported | Check | default off (see 2.4) |
| committed_use_note | Small Text | informational only, never used in math |
| discounts | Table -> AI Pricing Discount | used when type = Negotiated rates (and optional overrides for Percent) |

Child doctype **AI Pricing Discount**: ai_model (Link, optional), discount_type (Percent / Negotiated rates), percent, input_per_1m, output_per_1m, cached_input_per_1m, cache_write_per_1m, valid_from, valid_to.

### 2.2 Precedence

Model-specific row > provider-wide row (ai_model empty) > header settings. Only rows valid on the run date match. First match wins; no stacking across levels.

### 2.3 Where it applies

Applied after the price source is chosen (custom, synced list, genai-prices, etc.). Steps:

1. Resolve list price via the existing resolution path.
2. Compute list_cost.
3. Resolve discount rule; compute net_cost (Percent: list * (1 - p); Negotiated rates: recompute tokens with the negotiated per-1M rates).
4. Stored `cost` is **net_cost**. List cost is kept in the snapshot.

Batch: the 50% batch factor is applied first, then the negotiated discount multiplicatively (list * 0.5 * (1 - p)). Negotiated rates are standard-tier rates: for batch jobs the batch factor applies on top (rates * 0.5), and a percent applies after the batch factor. This is stated in the AI Pricing Discount field descriptions.

Rule selection date: the rule is chosen by the date the work was priced. Realtime runs use today (UTC); batch jobs pass the job's creation date (`priced_on`), so a rule that expired between submission and polling still applies to that job.

Custom prices: a model whose price comes from the Custom price source is **never discounted**. The custom price is the net (negotiated) price; provider discounts are not applied on top (stated in the AI Model custom price field description). The batch factor still applies to custom prices.

### 2.4 Provider-reported cost

If the provider returns a cost in the response (for example OpenRouter), it is used as-is and no discount is applied, unless apply_discount_to_provider_reported is on. Default off to prevent double discounting, because provider-reported amounts usually already include the account's pricing.

### 2.5 Snapshot

Cost snapshot gains a `discount` block:
`{type, percent | rates, rule_ref, list_cost, net_cost}`; absent/`applied: false` when no rule matched. `rule_ref` is the AI Provider name plus child row name.

Run breakdown UI shows List -> Discount -> Net.

### 2.6 Old runs

Never re-priced. A rule edit only affects runs created afterwards.

## 3. Part B: billed-cost reconciliation

### 3.1 Providers

| Provider | Phase | Billed source | Usage source |
|---|---|---|---|
| OpenAI | 1 | `GET /v1/organization/costs` | `GET /v1/organization/usage/completions` |
| Anthropic | 1 | `GET /v1/organizations/cost_report` (amounts in cents) | `GET /v1/organizations/usage_report/messages` |
| OpenRouter | 2 | `GET /api/v1/generation`, `GET /api/v1/activity` | same |
| Google / Vertex | out of scope (needs BigQuery billing export) | | |
| Azure | out of scope (phase 2+ at earliest) | | |

See section 9 for the verification table; items that could not be verified are marked there and must be re-checked before coding.

### 3.2 Doctypes

**AI Billing Account**: provider (Link), billing_api (Select), admin_api_key (Password), enabled (Check), org_scope (Data: org / workspace / project id), lookback_days (Int, default 3), last_synced_at (Datetime), last_sync_status (Select), last_sync_error (Small Text). Permissions: System Manager only.

**AI Billed Cost**: one row per account / day (UTC) / model / scope / line item. Fields: billing_account, date, model (raw provider label), ai_model (Link, optional, from mapping), scope, line_item, amount, currency, input_tokens, output_tokens, cached_tokens, requests, fetched_at. Name = hash of (account, date, model, scope, line_item) so re-sync is an idempotent upsert.

### 3.3 Sync

Daily scheduler job behind Agent Settings flag `enable_billing_reconciliation` (default off). For each enabled account: fetch the last `lookback_days` days (default 3, re-fetched because providers revise late), page through results, upsert rows, record status/error. Inserts fall back to an update on a duplicate-name race, a per-account cache lock keeps two syncs of one account from overlapping, and after a successful fetch rows of that account dated inside the fetched range that the provider no longer returned are deleted (a failed fetch deletes nothing). Failures per account are isolated. The admin key is read via `get_password` only inside the sync function and never logged.

### 3.4 Reconcile API

`huf.ai.billing.api.get_billing_reconciliation(from_date, to_date, group_by)` (System Manager; payload frozen in section 10) returns per day/model:
estimated_net, estimated_list, billed, variance (billed - estimated_net), variance_pct, coverage (share of billed rows that map to a Huf model and of estimated runs that fall inside synced days), and a **display-only calibration suggestion** (for example "estimated is 8% under billed for gpt-4.1 over 14 days; check custom price or cache rates"). It never writes to runs, prices or settings.

### 3.5 UI

Analytics gets an "Estimated vs billed" card: totals, variance, coverage badge, per-model table, and an empty state explaining how to add an AI Billing Account. Hidden when the flag is off.

## 4. Phases

- **Phase 1 (this PR):** AI Provider pricing agreement + AI Pricing Discount; discount application, snapshot, run breakdown; AI Billing Account and AI Billed Cost; OpenAI and Anthropic sync behind the flag; reconcile API; Analytics card.
- **Phase 2:** OpenRouter reconciliation, alias mapping UI (provider label -> AI Model), variance alerts, CSV export, Azure.
- Out of scope: Google/Vertex BigQuery export.

## 5. Risks

- **Admin key sensitivity:** admin keys can manage org resources. Password field, System Manager only, never logged or returned by API, document that read-only/usage-scoped keys should be used where the provider allows, and show a warning on the form.
- **Shared org traffic inflates billed:** the account may serve other apps. Mitigate with project/workspace/api-key scope filters and by showing coverage; variance is labelled indicative.
- **API drift:** several endpoints are marked legacy (see section 9). Keep each provider client behind a small adapter with response validation and a clear error status; contract tests with recorded fixtures.
- **UTC buckets:** providers bucket by UTC day; Huf runs use site timezone. Convert run timestamps to UTC before comparing.
- **Double discounting:** provider-reported costs and billed amounts already include discounts. Default off flag, snapshot records whether a discount was applied, and reconciliation compares billed against net.
- **Currency/units:** Anthropic amounts are in cents; OpenAI unit is unconfirmed (see section 9). Normalize in the adapter and assert currency is USD, otherwise skip with a status.
- **Late revisions:** lookback re-fetch handles it.

## 6. Test plan

- Unit: discount precedence (model > provider > header), validity windows, Percent vs Negotiated rates, batch x negotiated multiplicative, provider-reported with flag on/off, snapshot block contents, old runs untouched.
- Unit: adapters against recorded OpenAI and Anthropic fixtures (cents conversion, pagination via `next_page`/`has_more`, empty buckets, 400 errors).
- Unit: idempotent upsert (run sync twice, row count unchanged; revised amount updates).
- Unit: reconcile math, coverage, calibration suggestion never mutates data.
- Permission tests: non-System Manager cannot read admin key, billed rows or reconcile API.
- Scheduler: flag off = no network calls; one account failing does not stop others.
- Frontend: run breakdown List -> Discount -> Net; Analytics card states (flag off, no data, data).
- Manual: live sync against a real OpenAI and Anthropic admin key on a test org.

## 7. Acceptance criteria

1. With discount_type None, costs and snapshots are byte-identical to before (apart from the new discount block marked not applied).
2. A Percent rule of 20% on a model yields net = 0.8 x list, stored cost = net, snapshot has list_cost and net_cost.
3. Batch + 20% yields list x 0.5 x 0.8.
4. Precedence and validity windows behave as in 2.2.
5. Existing runs are never modified by discount or reconciliation code (verified by test).
6. With the flag off, no billing request is made and the Analytics card is hidden.
7. Sync is idempotent and isolated per account; the key never appears in logs, API output or errors.
8. Reconcile output matches fixtures to the cent and flags unmapped models in coverage.

## 8. Open questions

- Resolved: negotiated-rate rows are standard-tier; the batch factor applies on top.
- Which Anthropic key type is required (see section 9).

## 9. Endpoint verification

See the "Verified on 2026-12-12" table below.

### Verified on 2026-12-12

Checked against the official pages by fetching them. "UNVERIFIED" means the page did not state it; confirm with a live call before relying on it.

| Endpoint | Method and path | Auth | Key params | Units / shape | Source |
|---|---|---|---|---|---|
| OpenAI costs | `GET https://api.openai.com/v1/organization/costs` | `Authorization: Bearer <admin key>` | `start_time` (unix s, required), `end_time`, `bucket_width` (only `1d`), `group_by[]` (project_id, user_id, line_item, api_key_id, api_source, completion_window), `limit` (1-180, default 7), `page`, filters `api_key_ids`, `project_ids`, `line_items` | `data[]` buckets, `has_more`, `next_page`; result `amount.value` (number) + `amount.currency` ("usd"), `line_item`, `project_id`. **Dollars vs cents UNVERIFIED** (example 0.06 suggests dollars) | https://platform.openai.com/docs/api-reference/usage/costs (redirects to https://developers.openai.com/api/reference/resources/organization/subresources/audit_logs/subresources/usage) |
| OpenAI completions usage | `GET /v1/organization/usage/completions` | same admin key | `start_time` (required), `end_time`, `bucket_width` (1m/1h/1d; 1d default, limit max 31), `limit`, `page`, `group_by[]` (project_id, user_id, api_key_id, model, batch, service_tier, api_source, completion_window), `batch`, filters `models`, `project_ids`, `api_key_ids`, `user_ids` | tokens only: `input_tokens`, `output_tokens`, `num_model_requests`, plus cached / uncached / cache-write breakdowns; no money | https://platform.openai.com/docs/api-reference/usage/completions (same redirect target as above) |
| Anthropic cost report | `GET https://api.anthropic.com/v1/organizations/cost_report` | `Authorization: Bearer` in docs example; **admin key requirement UNVERIFIED on the page text** (Anthropic admin keys are the expected type; confirm live) | `starting_at` (RFC 3339, required), `ending_at`, `bucket_width` (only `1d`), `group_by[]` (description, workspace_id), `limit` (1-31, default 7), `page` | `data[]` buckets, `has_more`, `next_page`; `amount` is a **decimal string in lowest currency units (cents)**, `currency` "USD", plus description, model, token_type, cost_type, service_tier, workspace_id. Header `anthropic-version` optional. Page is marked **[Legacy]**; replacement `GET /v1/organizations/analytics/cost` | https://docs.anthropic.com/en/api/admin-api/usage-cost/get-cost-report (redirects to https://platform.claude.com/docs/en/api/beta/organization/cost_report/retrieve) |
| Anthropic messages usage | `GET /v1/organizations/usage_report/messages` | as above (admin key UNVERIFIED) | `starting_at` (required), `ending_at`, `bucket_width` (1d/1h/1m), `limit`, `page`, filters (models, workspace_ids, api_key_ids, service_tiers, ...), `group_by[]` (model, workspace_id, api_key_id, service_tier, context_window, inference_geo, speed, ...) | tokens: `uncached_input_tokens`, `cache_read_input_tokens`, `cache_creation.{ephemeral_5m,ephemeral_1h}_input_tokens`, `output_tokens`, `server_tool_use.web_search_requests`; no money. Page is marked **[Legacy]**; replacement `GET /v1/organizations/analytics/usage` | https://docs.anthropic.com/en/api/admin-api/usage-cost/get-messages-usage-report (redirects to https://platform.claude.com/docs/en/api/beta/organization/usage_report/retrieve_messages) |
| OpenRouter generation | `GET https://openrouter.ai/api/v1/generation?id=gen-...` | `Authorization: Bearer <key>`; key type UNVERIFIED | `id` (required, `^gen-[0-9A-Za-z-]+$`, max 128) | `data.total_cost` / `usage` in USD, `upstream_inference_cost` (BYOK), token counts, `cache_discount` (unit UNVERIFIED) | https://openrouter.ai/docs/api-reference/get-a-generation |
| OpenRouter activity | `GET https://openrouter.ai/api/v1/activity` | **management key required** (other keys get 403) | optional `date` (UTC YYYY-MM-DD, last 30 days), `api_key_hash`, `user_id`, `group_by=workspace`, `workspace_id` | `data[]` daily rows: date, model, endpoint_id, provider_name, `usage` (USD), `byok_usage_inference` (USD), requests, token counts. Daily UTC buckets | https://openrouter.ai/docs/api/api-reference/analytics/get-user-activity (the shorter `/docs/api-reference/analytics/get-user-activity` returned 404) |

Implications for the plan:

- Anthropic cost and usage report pages are flagged legacy with replacement `/v1/organizations/analytics/cost` and `/analytics/usage`. Phase 1 should implement the adapter against the documented legacy paths, isolate the paths/params in one module, and verify the replacements with a live key before merge.
- OpenAI amount unit must be confirmed with a live call; adapter asserts `currency == "usd"` and treats `value` as dollars only after that check.
- Anthropic `anthropic-version` value shown in the docs example is `2026-10-21`; the adapter must make it configurable rather than hard-coding.

## 10. Frozen API for frontend

Whitelisted methods in `huf/ai/billing/api.py`; all System Manager only. Keys below are fixed; adding keys is allowed, renaming or removing is not.

- `get_billing_reconciliation(from_date=None, to_date=None, group_by="day_model")` (GET). Defaults: last 30 days to today. `group_by` is `day_model`, `model` or `day`.
  - Flag off: `{enabled: false, accounts}` and nothing else.
  - Flag on: `{enabled: true, accounts, rows, totals, coverage, calibration, from_date, to_date, group_by, truncated}`.
  - `accounts[]`: `name, provider, billing_api, enabled, last_synced_at, last_sync_status, last_sync_error` (never the admin key).
  - `rows[]`: `date` (UTC YYYY-MM-DD, null when grouped by model), `model` (null when grouped by day), `estimated_net, estimated_list, billed, runs, mapped, variance, variance_pct` (variance = billed - estimated_net; variance_pct is relative to billed, null when billed is 0).
  - `totals`: `estimated_net, estimated_list, billed, variance, variance_pct`.
  - `coverage`: `billed_mapped_share, estimated_in_synced_days_share` (0..1 or null), `synced_days`, `unmapped_models[]` of `{model, billed}`.
  - `calibration[]`: `model, percent, direction` ("under" or "over"), `days, message`. Display only.
  - `truncated`: true when the range exceeded 366 days and only the latest 366 days were estimated.
- `sync_billing_now(account=None)` (POST). Requires the flag. Returns `{accounts: [{account, ok, error?, skipped, inserted, updated, unchanged, deleted}]}`.
- `test_billing_account(account)` (POST). Works with the flag off. Returns `{ok: true, rows, skipped}` or `{ok: false, error}`; saves nothing.
