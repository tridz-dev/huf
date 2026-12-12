# LLM cost tracking

How Huf prices each agent run, where prices come from, and how to override them.

## Resolution order (per model call)

1. **Provider-reported**: the amount the provider or gateway billed (for example OpenRouter `usage.cost`). This always wins.
2. **The AI Model's *Price source***:
   - **Automatic** (the default): the genai-prices list when it knows the model and was synced within 14 days, otherwise LiteLLM's bundled list. A tiered model above its first tier threshold (for example more than 200k input tokens) falls through to LiteLLM.
   - **genai-prices list**: only the synced list, applying tier rates when stored.
   - **LiteLLM bundled list**: only the price list shipped with the installed LiteLLM version.
   - **Custom prices**: the prices entered on the AI Model.
3. **Local model**: self-hosted providers cost 0.
4. **Unpriced**: no source knows the model. The run is marked `unknown` / `unavailable`. It is never treated as free, and analytics reports it as an unpriced run.

Multi-round runs sum the rounds. The source is `mixed` when rounds used different sources. Partial pricing shows as `≥ $x (partial)`.

## genai-prices sync

- `huf.ai.price_sync.sync_genai_prices` runs daily (scheduler), or on demand with **Sync now** on the model dialog (System Manager only, POST).
- It downloads `pydantic/genai-prices` `prices/new_data/v2/data.json` with a 10s timeout and a 5 MB cap.
- It validates the feed: at least 50 models, and unsafe or invalid regex rules are dropped and counted.
- The compact result is stored in the *AI Price Sync* single DocType. On any failure the last good copy is kept and only the status is updated.
- Nothing is fetched while a run is being priced.

### Community price lists

genai-prices and models.dev are community-maintained lists. Prices for brand-new models can lag or be missing; use Custom prices for negotiated rates or if a price looks wrong. Huf does not re-price past runs when lists change; each run keeps the rate it was priced at.

## Cache tokens

Cached reads and cache writes are subsets of the input tokens. Fresh input is billed at the input rate, cache reads at the cache-read rate, and cache writes at the cache-write rate.

On the AI Model, a blank **or 0** cache rate bills those tokens at the input rate. Frappe stores an empty Float as 0, so 0 cannot reliably mean "free".

## What is stored per run

On Agent Run:

- `cost`
- `cost_source` (`provider_reported`, `custom`, `litellm`, `local_no_pricing`, `mixed`, `unknown`)
- `cost_calculation_status`
- `pricing_snapshot`, which holds the rates, token split, price-list version (for example `litellm==1.83.0`), priced-at time and per-round sources

Past runs can therefore be explained after prices change.

## Where to see it

- **Run detail**: the source badge and "How this cost was calculated" (tokens × rate = subtotal, plus a total).
- **Models → Configure**: the *Effective price* panel shows the rates that apply now and their source. When an override is on, LiteLLM's list is shown alongside for comparison.
- **Analytics, Home and Executions**: totals show "· N unpriced" when some runs could not be priced.

## Sources considered (December 2026)

- **models.dev**, used by opencode: broadest coverage, community-maintained. A candidate cross-check source.
- **pydantic/genai-prices**: curated, MIT licence, price history and tiers. Chosen as the synced list.
- **LiteLLM cost map**: bundled with the pinned version, and refreshed only at process start when the remote map is enabled.
- **OpenRouter**: `/api/v1/models` lists prices, and responses include `usage.cost` when usage accounting is on. Used as provider-reported cost.
- **Portkey, Helicone, Langfuse**: viable but redundant with genai-prices.
- **t3code**: does not track cost.
- **OpenAI, Anthropic, Google**: publish no machine-readable list prices. Their admin cost APIs suit monthly reconciliation, not per-run pricing.
