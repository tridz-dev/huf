# T6 bench results

Bench `pbk` on host supertester (site `pbk.localhost`, web 127.0.0.1:8790, tmux session `fb-pbk`, bench dir
`~/rts/frappe/benches/pbk`, huf linked to `~/rts/wt/pbk/huf`). Frappe 16.65.0, ERPNext 16.63.0, branch
feat/erpnext-setup-playbook (not pushed). Left running.

## Migrate, seed, ingestion
- `bench migrate` run 6 times in total, rc=0, no tracebacks, each time idempotent: 11 Knowledge Sources, 420 Knowledge
  Inputs (playbook 32), no duplicates; inputs stay `Indexed`.
- **Bug found and fixed (Track-Item: T6):** every seeded Skill was deleted again on each migrate. The seed created them as
  `source_type = "App Provided"`, and `huf.ai.skills.hooks.sync_app_skills` (runs after the seed in `after_migrate`)
  removes every App Provided skill no app hook declares. The 7 original ERPNext section skills had the same problem
  (pre-existing); after migrate there were 0 `erpnext_*` skills. Fix: seed with `source_type = "Local"`. Afterwards
  all 11 skills (`erpnext_setup`, `erpnext_data_model`, `erpnext_configurations`, `erpnext_buying`, `erpnext_selling`,
  `erpnext_stock`, `erpnext_website`, `erpnext_manufacturing`, `erpnext_accounting`, `frappe_customization`,
  `erpnext_setup_playbook`) exist, all `auto_load = 0`, each linked to its source via Skill Knowledge, and survive
  repeated migrates.
- Ingestion drains with the default single worker (about 1 job/s; 420 inputs take roughly 7 min): Pending 395 -> 0, all
  Indexed, no errors.

## knowledge_search by card_id (source `erpnext-setup-playbook`, top_k 3)
Requested 5 (naming-series, currency-and-float-precision, pricing-rules-and-discounts, bom, users-and-roles): the card is
rank 1 for all 5 (users-and-roles with score 0.0, tied with role-permissions / user-permissions).
Full sweep of all 32 card_ids: rank 1 for 29. chart-of-accounts, company-setup and opening-stock rank **2** (behind
company-setup, item-setup and stock-settings-and-valuation respectively); 5 cards score 0.0 (accounts-settings,
role-permissions, system-settings, user-permissions, users-and-roles) because the id words appear in most cards, so rank
is by tie. Not fixed (retrieval tuning, outside the card scope); suggest adding the card_id and title to the indexed
body or searching with `card_id` plus title words.

## Edit round trip
Appended a line with a marker to `naming-series.md` (bench copy only), migrate: same Knowledge Input, `source_hash`
changed, `character_count` 1479 -> 1531, still 1 chunk with a new chunk id (old chunk gone), marker searchable, input
count still 32, status Indexed immediately. Reverted the edit and migrated: hash and count back to the original.

## Unit test
`python3 huf/huf/test_erpnext_knowledge_seed.py`: 10 tests OK (run after the seed change).

## POC: top-3 chunks for the natural question, characters and est. tokens (chars/4)
Playbook = source `erpnext-setup-playbook`; raw = all 10 other `erpnext-*` / customization sources searched together, no LLM.

| question | playbook chars (~tok) | raw chars (~tok) | playbook top 3 | raw top 3 |
|---|---|---|---|---|
| naming series for invoices | 4014 (1003) | 8477 (2119) | selling-settings, taxes, **naming-series** | accounting x2, selling "Pasted Text" |
| currency precision 3 decimals | 3900 (975) | 7056 (1764) | **currency-and-float-precision**, system-settings, manufacturing-settings | customization, data-model, setup |
| pricing rule 10% for customer group | 3833 (958) | 7610 (1902) | **pricing-rules-and-discounts**, item-price, selling-settings | stock x3 |
| create BOM | 3789 (947) | 6208 (1552) | work-order-flow, **bom**, manufacturing-settings | selling x3 |
| give user Stock Manager role | 3682 (920) | 4959 (1239) | **users-and-roles**, frappe-studio, manufacturing-settings | stock, manufacturing, accounting |
| **total** | **19218 (4804)** | **34310 (8577)** | | |

Playbook retrieval is ~44% smaller (4.8k vs 8.6k est. tokens) and the right card is in the top 3 for all 5 (rank 1 for 3,
rank 2 for BOM, rank 3 for naming). Raw results are titled "Pasted Text" and the raw top 3 for pricing, BOM and role did
not clearly contain the answer card for ERPNext setup (stock docs for pricing, selling docs for BOM). With the index in the
skill instructions the agent uses the card_id query (about 1.2-1.5k chars per card, one chunk), so the real cost is lower
still than these natural-question numbers; a single card_id query is 1.1-1.5 KB (~300-380 tokens) for rank 1.

## Agent turn comparison
Skipped: no AI Provider on the bench has an API key configured (and no key in site config), so no LLM turns were run.
