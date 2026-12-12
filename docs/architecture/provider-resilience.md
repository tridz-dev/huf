# LLM provider resilience

How `huf/ai/providers/litellm.py` handles provider failures, and the knobs in `huf/ai/providers/resilience.py`.

## What happens on a failed model request

Only the model request is retried. Tools run after a response arrives and are never re-executed.

| Failure | Behaviour |
| --- | --- |
| Connection reset / broken pipe | 2 retries, 0.5s then 1s |
| Provider read timeout | repeated once |
| 429 or 5xx | up to 5 attempts, capped exponential backoff (1, 2, 4 ... 60s), `Retry-After` honoured (seconds or HTTP date, never undercut), jittered |
| Anything else | raised as `ProviderUnavailableError` with a curated `public_message` |

The streaming path (`run_stream`) does not retry 429/5xx; it surfaces the failure at once.

Worst case wall time per round is multiplicative (timeout repeat x transient retries x backoff attempts, each up to the provider timeout), so lower `huf_llm_retry_max_attempts` for latency-sensitive sites.

## Site config

| Key | Default | Meaning |
| --- | --- | --- |
| `huf_llm_retry_jitter` | `1` | Equal jitter on 429/5xx sleeps (`d/2 + rand*d/2`); with `Retry-After` the wait is the header plus at most 1s extra. `0` restores fixed delays. |
| `huf_llm_retry_max_attempts` | `5` | Attempts for 429/5xx (1..8). |
| `huf_llm_breaker_enabled` | `0` | Opt-in circuit breaker, per AI Provider record and model. |
| `huf_llm_breaker_threshold` | `5` | Consecutive final failures that open it (1..100). |
| `huf_llm_breaker_cooldown_seconds` | `60` | How long it stays open (5..3600). |

## Circuit breaker

Off by default. When enabled, a run's final failure of kind `rate_limited`, `server_error` or `timeout` (after retries are exhausted) counts. Auth, bad request, model-not-found, quota and context errors never count. A success resets the streak. After the threshold is reached, new runs fail immediately, before any provider call, with `ProviderUnavailableError(kind="circuit_open")` and a message like "The AI provider ... has been failing repeatedly ... try again in about N seconds". Gateways deliver it through the usual failure notice (`gateway_core/failure_notice.py`), so a gateway's `error_reply_text` or `suppress_error_reply` still applies.

After the cooldown one caller wins an atomic probe token and proceeds (half-open); others stay refused. A failed probe re-opens at once, a success closes the circuit. State lives in the site cache (Redis); any cache error fails open. Streak counting is not atomic across workers, so a few extra failures may be needed to trip it. Mid-stream failures (after the first chunk) are not counted. Summaries, titles, OCR and runner proxy calls are neither gated nor counted.
