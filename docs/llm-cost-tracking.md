# LLM cost tracking

How Huf prices each agent run, where prices come from, and how to override them.

## Resolution order (per model call)

1. **Provider-reported**: the amount the provider or gateway billed. Used when the response carries `usage.cost` (for example OpenRouter usage accounting).
2. **Custom price**: the prices on the AI Model, when *Enable custom pricing* is on.
3. **LiteLLM price table**: the price list bundled with the installed LiteLLM version, using cache-read and cache-write rates when the model has them.
4. **Local model**: self-hosted providers (`is_local_llm`, `ollama/*`) cost 0.
5. **Unpriced**: no source knows the model. The run is marked `unknown` / `unavailable`. It is **not** treated as free, and analytics reports it as an unpriced run.

Multi-round runs sum the rounds. The source is `mixed` when rounds used different sources. If any round is unpriced, the status is `unavailable` and the UI shows `≥ $x (partial)`.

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

## Why there is no external price feed yet

The research (December 2026) compared models.dev (used by opencode), pydantic/genai-prices, the LiteLLM cost map, OpenRouter `/api/v1/models`, Portkey, Helicone and Langfuse. t3code does not track cost. OpenAI, Anthropic and Google publish no machine-readable price list.

Most of the inaccuracies we found were in how costs were labelled and calculated, not in stale prices. So this change fixes the pipeline and records which price list was used.

**Planned follow-up**: a daily scheduled sync of genai-prices (curated, MIT, price history and tiers), cross-checked against models.dev. It would slot in after custom prices, with `price_synced_at` shown in the Effective price panel. The snapshot format already carries `pricing_version`, so old runs stay explainable.
