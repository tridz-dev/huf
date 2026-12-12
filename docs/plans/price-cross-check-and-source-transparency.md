# Price cross-check and cost source transparency

Status: plan. Stacked on #1196 (`fix/llm-cost-accuracy`).

## 1. Goals

- Detect when the active price source for a model disagrees with other known price lists and tell System Managers once, without noise.
- Show on every cost display where the number came from and that it is an estimate.

## 2. Part A: price cross-check

### 2.1 Settings

Agent Settings, new "Price checks" section:

| Field | Default |
|---|---|
| price_check_enabled | 1 |
| tolerance_pct | 5 |
| tolerance_abs | 0.01 (USD per 1M tokens) |
| lookback_days | 30 |

### 2.2 Scope and rule

Models checked = enabled AI Models with runs in `lookback_days` plus models with an open discrepancy (so they can auto-resolve). For each price field (input, output, cached input, cache write) compare the active source's rate with each other source (synced lists, genai-prices, litellm, etc.). Custom prices are compared too.

Flag when `abs_diff > tolerance_abs AND diff_pct > tolerance_pct`. If the active rate is 0 or missing and the other rate exceeds `tolerance_abs`, flag it (diff_pct treated as infinite).

### 2.3 Doctype: AI Price Discrepancy

Fields: ai_model, field, active_source, active_rate, other_source, other_rate, diff_pct, first_seen, last_seen, status (Open / Acknowledged / Resolved), resolved_on, acknowledged_by. Name = hash(model|field|active|other), so repeated checks update the same row. Permissions: System Manager only.

### 2.4 Job

`huf/ai/price_sync/price_check.py` exposes `run_price_check()`; it runs after `sync_all_prices` inside try/except (a failure is logged and never breaks price sync).

- Existing row still flagged: update last_seen and rates; keep status (Acknowledged stays Acknowledged).
- No longer flagged: set Resolved, resolved_on.
- Previously Resolved and flagged again: reopen as Open.
- Disabled model or no runs in lookback: resolves unless open (kept so it can auto-resolve on the next pass).

### 2.5 Notification

One daily digest per System Manager as a Notification Log, plus a realtime event. Only newly Open rows (first_seen or reopened since the last digest) are included. The day is claimed atomically (cache `SET NX` on `huf:price_check:digest:<date>`, 2 day expiry) before anything is sent, and the selected rows are stamped `notified_on` immediately, so overlapping runs cannot double-send; the claim is released if nothing was sent. Copy per model:

"Price for {model} in your active list ({source}) differs from {other lists}. Review and set a custom price if needed."

### 2.6 Page

PriceChecksPage (frontend, System Manager only): table of discrepancies with filters by status, links to the model, and an Acknowledge action (sets status, acknowledged_by). Resolved rows hidden by default.

## 3. Part B: source transparency

### 3.1 Snapshot provenance

Cost snapshot gains: `price_list`, `price_list_synced_at`, `resolution_path` (for example "Automatic -> genai-prices (fresh)"), and `discount {applied, ...}` (shared with the discounts plan). Older runs lack these keys.

### 3.2 CostSourceNote component

Shared frontend component with variants inline, tooltip and badge, used on every cost display:
CostBreakdown, AgentRunDetailPage, Executions rows, ExecutionAnalyticsDashboard, HomePage, AnalyticsPage, AnalyticsEntityDetailPage, ConversationAnalyticsPane, Playground ResponsePanel, EffectivePricePanel.

Copy:

- Estimated: "Estimated from {list} (synced {date}). Not billed by the provider; may be inaccurate."
- Custom: "Custom price set in Huf. Not billed by the provider; may be inaccurate."
- Provider-reported: "Billed amount reported by {provider}."
- Mixed (aggregates containing several kinds): "Includes estimated and provider-reported costs."
- Older runs: "Price source not recorded"

Aggregate views derive the kind from the snapshots of the underlying runs via the API (a `cost_source` summary field in the analytics responses, added at the API freeze checkpoint).

## 4. Tests

- Rule: below/above pct and abs, both required; active 0/missing; custom vs lists; each field.
- Doc lifecycle: create, update last_seen, acknowledge persists, auto-resolve, reopen.
- Name hash stable; permission checks (non-System Manager denied).
- Job isolation: exception in price_check does not fail sync_all_prices; flag off = no-op.
- Digest: one Notification Log per System Manager; only new Open rows; second run same day sends nothing.
- Snapshot keys present for new runs; absent keys render "Price source not recorded".
- Frontend: CostSourceNote variants and copy for each source kind on each listed surface; PriceChecksPage acknowledge.

## 5. Acceptance criteria

1. With the flag on and a seeded discrepancy, one Open row appears and exactly one digest per System Manager is delivered per day.
2. Changing the active source or fixing the price auto-resolves the row; re-breaking reopens it.
3. Acknowledged rows are not re-notified.
4. A price check error never blocks price sync.
5. Every listed cost surface shows a source note with correct copy for custom, estimated, provider-reported, mixed and legacy runs.
6. Non-System Managers cannot see AI Price Discrepancy or PriceChecksPage.

## 6. Supervision checkpoints

- **0:** schema approval (doctype fields, Agent Settings fields, snapshot keys).
- **1:** backend A (price_check job, doctype, digest) reviewed.
- **2:** snapshot and API freeze (cost_source summary shape).
- **3:** shared CostSourceNote component before roll-out to all surfaces.
- **Final:** adversarial review plus a live check on a running site.

## 7. Frozen API for frontend

Whitelisted methods in `huf/ai/price_sync/price_check.py`; all System Manager only. Keys are fixed; adding keys is allowed, renaming or removing is not.

- `list_discrepancies(status=None, ai_model=None, include_resolved=0, limit=100, start=0)` (GET). Newest `last_seen` first; resolved rows hidden unless `status="Resolved"` or `include_resolved=1`; `limit` max 500. Returns a list of rows with exactly these fields:
  `name, ai_model, field, active_source, active_rate, other_source, other_rate, diff_pct, first_seen, last_seen, status, resolved_on, acknowledged_by, active_zero`.
  - `field` is `input`, `output`, `cache_read` or `cache_write`; `active_source` / `other_source` are `custom`, `genai_prices`, `litellm` or `models_dev`; `status` is `Open`, `Acknowledged` or `Resolved`.
  - `diff_pct` is capped at 99999. `active_zero` (boolean) is true when the active rate is 0 or missing: show "active price is 0" instead of the percentage.
- `get_model_discrepancies(ai_model)` (GET). Open and Acknowledged rows for one model, same fields, ordered by `field`.
- `acknowledge(name=None, names=None)` (POST). Returns `{acknowledged: [names]}`; Resolved rows are skipped.
