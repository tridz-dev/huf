# LLM cost tracking

How Huf prices each agent run, where prices come from, and how to override them.

## Resolution order (per model call)

1. **Provider-reported**: the amount the provider or gateway billed (for example OpenRouter `usage.cost`). This always wins.
2. **The effective *Price source*** (see the hierarchy below):
   - **Automatic** (the default): the genai-prices list when it knows the model and was synced within 14 days, otherwise LiteLLM's bundled list. A tiered model above its first tier threshold (for example more than 200k input tokens) falls through to LiteLLM.
   - **genai-prices list**: only the synced list, applying tier rates when stored.
   - **LiteLLM bundled list**: only the price list shipped with the installed LiteLLM version.
   - **Custom prices**: the prices entered on the AI Model.
3. **Local model**: self-hosted providers cost 0.
4. **Unpriced**: no source knows the model. The run is marked `unknown` / `unavailable`. It is never treated as free, and analytics reports it as an unpriced run.

Multi-round runs sum the rounds. The source is `mixed` when rounds used different sources. Partial pricing shows as `≥ $x (partial)`.

## Price source hierarchy

The price source is chosen at three levels. The most specific explicit choice wins:

1. **Global default**: *Agent Settings → Default price source* (Automatic, genai-prices, models.dev or LiteLLM; default Automatic). Custom is not allowed here.
2. **AI Provider → Price source**: *Use global default* (the default), or an explicit list choice that applies to every model of that provider that does not set its own.
3. **AI Model → Price source**: *Use provider default* (the default), an explicit list choice, or **Custom**.

Custom prices on a model short-circuit the other levels; provider and global settings are ignored and negotiated discounts are never applied on top of a custom price. A provider-reported amount still comes first and is recorded as level `provider_reported`; no price source is used for it.

Negotiated discounts apply after the list price whichever level chose the source.

The pricing agreement fields on AI Provider and the run `pricing_snapshot` are permlevel 1 (System Manager). Other roles read the snapshot through `huf.ai.cost_calculator.snapshot_access.get_run_pricing_snapshot`, which removes the discount rates, list and net cost. Run lists use the light `has_pricing_snapshot` flag.

The pricing snapshot records `price_source_level` (`model`, `provider`, `global` or `provider_reported`), `price_source_setting` (the choice, for example Automatic), `price_source_provider` and `price_source_resolved` (the concrete list, for example genai-prices). Snapshot `schema_version` is 2; older snapshots without these fields still render.

Changing a provider or the global default affects future runs only. Past runs keep their price. Cached price lookups (`huf_model_price_meta:*`, `huf_model_pricing:*` and provider discounts) are cleared after the change commits.

The Price checks page shows a *Price settings* card with the global default, the providers that override it and model counts. Changing the default asks for confirmation and is limited to System Managers.

### Upgrade note

Before this change every model defaulted to **Automatic**. The migration patch `ai_model_price_source_inherit` sets models whose price source is Automatic (or empty) and that do not use custom prices to **Use provider default**. Providers default to *Use global default* and the global default is Automatic, so no run is priced differently after the upgrade. Models with an explicit list choice or Custom keep it. The patch is safe to run more than once and logs how many models it converted.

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
