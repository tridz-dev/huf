# POC: agent-turn cost, playbook skill vs raw sections

Status: **blocked, no real model turns could be run.** The "HUF Inference" gateway reachable from these benches
(`https://gateway.node-sw.tridz.in`) answers every completion with a mock reply. Numbers below are what Huf's own
run records show for those mock turns; they say nothing about answer quality or tool-use cost.

## 1. Provider setup on bench pbk (done, left in place)
- AI Provider `HUF Inference` (brand `huf-inference`, mode API, base URL as on hinfui) and AI Models
  `anthropic/claude-haiku-5-5` and `anthropic/claude-sonnet-5-5` (copied from hinfui, custom prices: haiku 0.1075 / 0.5375,
  sonnet 2.15 / 10.75 USD per 1M in / out) now exist on `pbk.localhost`. The key was moved through a 0600 temp file and a
  bench python process, never printed; both temp files were shredded.
- pbk runs the feature branch, which has no HUF Inference runtime support (that lives on `feat/huf-inference-ui`).
  Local, uncommitted patch in the pbk worktree only: `ai_provider.py` (skip the one-word name check and API key check for the
  brand), `providers/litellm.py` (route `openai/<id>` and append `/v1`), plus a Property Setter adding `huf-inference` to the
  `provider_brand` options. Attribution headers were not ported.
- Smoke test: a completion goes end to end through `run_agent_sync_chat`; Agent Run records tokens and cost.

## 2. Why the knowledge POC is blocked
Direct request to the gateway: HTTP 200, `id: "msg_mock"`, content `"pong"`, 1 output token, for any prompt (also with a
1500-token system prompt). So the model never reads the skill preamble, never calls `load_skill` or `knowledge_search`, and never
answers. Tool calls = 0 and knowledge_search calls = 0 in all 14 runs, correctness not scoreable (all 14 would be 0).
Needed to finish: a gateway key or mode that proxies to the real upstream models (or another real provider key on pbk).

## 3. What the runs did measure (Huf Agent Run records, fresh conversation each)
Two agents, same base prompt, no extra tools: A attaches `erpnext_setup_playbook`; B attaches the 7 raw skills
(`erpnext_setup, erpnext_configurations, erpnext_selling, erpnext_stock, erpnext_accounting, erpnext_manufacturing,
frappe_customization`), all Optional.

| model | q | A in tok | B in tok | A cost USD | B cost USD | out tok | rounds | tool calls | latency A / B s |
|---|---|---|---|---|---|---|---|---|---|
| haiku | 1 naming series | 4218 | 4400 | 0.000454 | 0.000474 | 1 | 1 | 0 | 0.8 / 0.8 |
| haiku | 2 precision 3 dp | 4227 | 4409 | 0.000455 | 0.000475 | 1 | 1 | 0 | 0.2 / 0.3 |
| haiku | 3 pricing rule | 4223 | 4405 | 0.000455 | 0.000474 | 1 | 1 | 0 | 0.2 / 0.3 |
| haiku | 4 BOM | 4215 | 4397 | 0.000454 | 0.000473 | 1 | 1 | 0 | 0.2 / 0.3 |
| haiku | 5 Stock Manager role | 4218 | 4400 | 0.000454 | 0.000474 | 1 | 1 | 0 | 0.2 / 0.3 |
| sonnet | 1 | 4218 | 4400 | 0.009079 | 0.009471 | 1 | 1 | 0 | 0.8 / 0.9 |
| sonnet | 3 | 4223 | 4405 | 0.009090 | 0.009482 | 1 | 1 | 0 | 0.2 / 0.3 |

- Haiku totals (5 runs): A 21,101 in tokens, USD 0.002272; B 22,011 in tokens, USD 0.002369 (B +4.3% tokens, +4.3% cost).
- Sonnet totals (2 runs): A 8,441 in, USD 0.018169; B 8,805 in, USD 0.018953 (+4.3%).
- The only real difference is the first-round prompt: B's preamble lists 7 skills, A's lists 1 (182 tokens more, about 4.3% of a
  ~4.2k token prompt, most of which is Huf's base system prompt and tool schema of about 4.0k). It is a fixed per-round cost, so
  it multiplies with the number of rounds in a real turn.
- Latency is the mock gateway's, not model latency.

## 4. Retrieval payload estimate (not a run; from t6-bench-results.md)
Top-3 chunks for the natural question, chars/4: playbook 4,804 vs raw 8,577 est. tokens over the 5 questions (-44%). A
card_id query returns one card, about 300 to 380 tokens. This is the expected saving once real turns run; it is not confirmed
by an agent loop here. Retrieval quality caveats from T6/S11 still apply (four cards tie at score 0.0).

## 5. Studio POC
Skipped. The same mock gateway would not call `deskai_propose_studio_page` or the old app draft tool, so there would be no
tokens, rejections or outcomes to compare; the tool toggle was not wired for the same reason.

## Caveats
- All figures are Huf's own records but from a mock upstream; token counts for the first round are real (they count what Huf
  sent), outputs are not.
- Cost uses the custom prices copied from hinfui, not the gateway's `cost_usd` (the gateway reported its own, e.g. 0.000164 for
  1,512 prompt tokens).
- Scripts used: runner creates `poc-A-playbook` and `poc-B-raw` agents on pbk (still there) and calls `run_agent_sync_chat` with
  `create_new=True, now=True`; tool calls come from `Agent Tool Call`, tokens and cost from `Agent Run`.
