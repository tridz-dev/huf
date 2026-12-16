# Goal: ERPNext setup playbook knowledge (small, deterministic, cheap)

## Problem
Huf seeds ~1.6 MB of rewritten ERPNext docs (setup, data-model, configurations, buying,
selling, stock, website) as opt-in FTS skills (`huf/huf/erpnext_knowledge_seed.py`).
Gaps: no manufacturing, accounting, pricing rules/discounts, roles & permissions, naming
series, Frappe Studio. And raw-doc RAG is costly and non-deterministic: the agent runs 2-3
keyword searches, pulls long narrative chunks, then improvises steps.

## Strategy
1. **Playbook cards** (new, the core of the cost cut): one short card (<= ~2.5 KB) per setup
   task under `huf/huf/data/erpnext_playbook/<topic>.md`, fixed format:
   - `card_id`, title, aliases (user phrasings, so FTS hits on the first query)
   - Desk route (`/app/<doctype-slug>` or `/app/<doctype>/<name>`) the agent can hand the user
   - DocType + exact fieldnames to set; prerequisites / order of operations
   - Required role (who can do it); `can_agent_apply`: set via tools when the user has the
     permission, otherwise give the route + steps
   - Verify step, common pitfalls
2. **Index in the skill instructions**: the playbook skill lists every `card_id` + one-line
   scope, so the agent searches by exact card_id (one FTS query, one short chunk) instead of
   exploring. Instructions state the decision rule: user has write permission -> apply with
   tools, confirm before submit/irreversible; else -> link the route and give steps.
3. **Gap sections** of full docs (fallback depth): scrape `manufacturing`, `accounting`
   from docs.frappe.io/erpnext and Frappe framework docs for `customization`
   (roles/permissions, naming, customize form, Studio) into `huf/huf/data/erpnext_docs/`,
   same front-matter format, seeded as new opt-in sections.
4. Existing sections: refresh only where links/pages are stale; no rewrite.

## Card set (v1)
company-setup, fiscal-year, chart-of-accounts, currency-and-exchange-rates,
currency-and-float-precision, naming-series, users-and-roles, role-permissions,
user-permissions, customize-form-and-custom-fields, frappe-studio, item-setup,
item-price-and-price-lists, pricing-rules-and-discounts, uom-and-conversion, warehouses,
stock-settings-and-valuation, opening-stock, taxes-and-tax-templates, accounts-settings,
payment-terms, mode-of-payment, opening-balances, bom, workstation-and-operations,
manufacturing-settings, work-order-flow, selling-settings, buying-settings, print-and-letterhead,
email-account, system-settings.

## Tasks (swarm graph)
| id | task | scope | model | deps |
|---|---|---|---|---|
| T1 | Scrape gap sections (manufacturing, accounting, customization+Studio) | `huf/huf/data/erpnext_docs/{manufacturing,accounting,customization}` | sonnet (haiku for fetch loops) | - |
| T2 | Write playbook cards + `INDEX.md` | `huf/huf/data/erpnext_playbook/` | sonnet | - (reads existing docs) |
| T3 | Seed code: new sections + playbook skill with card index in instructions | `huf/huf/erpnext_knowledge_seed.py`, tests | sonnet | T1,T2 file names |
| T4 | Card QA: route/fieldname check against ERPNext/Frappe doctype JSON in a bench | cards only | sonnet | T2 |
| T5 | Opus review of diff + plan conformance | read-only | opus | T3,T4 |
| T6 | Bench test: migrate, ingestion drains, card_id query returns 1 card, agent POC (tokens/turn playbook vs raw docs) | bench | sonnet | T5 |

T1 and T2 run in parallel (disjoint dirs). Commits tagged `Track-Item: Tn`.

## Acceptance
- Every card <= 2.5 KB, follows the template, has a valid route and real fieldnames (T4).
- `bench migrate` idempotent; new sources/skills seeded opt-in; ingestion drains.
- `knowledge_search("naming-series")` on the playbook source returns that card first.
- POC: playbook answer for 5 setup questions uses fewer input tokens than raw-doc sections.
