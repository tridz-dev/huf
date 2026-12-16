# Agent-turn POC: playbook vs raw docs

Run 2026-12-16 on bench pbk (supertester), real model `gpt-5.4-mini` through the OpenAI provider.
Same base instructions for both agents; only the attached skills differ.

- **A (playbook):** `erpnext_setup_playbook` only.
- **B (raw docs):** 7 raw doc skills (setup, configurations, selling, stock, accounting, manufacturing, customization).

5 setup questions (naming series, currency precision, pricing rule, BOM, assign role), each run twice per agent: 10 turns each, all succeeded.

| | A playbook | B raw docs |
|---|---|---|
| Cost, 10 turns | $0.0680 | $0.0769 (A is 12% cheaper) |
| Input tokens (cached) | 340.8k (305.8k) | 265.3k (208.1k) |
| Output tokens | 4.2k | 4.1k |
| Model rounds | 60 | 40 |
| Tool calls | 50 | 46 |
| Total latency | 96.5 s | 79.7 s |
| Cost spread per turn | $0.0060 to $0.0100 | $0.0054 to $0.0109 |

## Answer quality (manual check of run 1)

- **A** gave the exact Desk route (`/app/...`), DocType, fieldnames and role every time, and every answer was correct. That includes currency precision (System Settings `currency_precision`) and naming series (Document Naming Settings).
- **B** gave menu breadcrumbs instead of routes, with some fields hedged or guessed.
  - Currency precision was wrong: it said Currency DocType or Customize Form.
  - Pricing rule set `apply_on = Customer Group`, which is the wrong field.
- Playbook turns were steadier: always 5 tool calls and about 34k input. Raw turns ranged from 4 to 6 calls and 24.5k to 30.9k input.

## Findings

1. The playbook helps on correctness and determinism, and is modestly cheaper.
2. It spends rounds on the way to the answer: `list_skills`, then `load_skill`, then load the card, then 2 knowledge searches that repeat what the card already gave.
   - Dropping the searches after a card loads would cut about 2 of 6 rounds per turn. That is roughly a third of the input tokens, and should take A well below B on both cost and latency.
   - Next step: add "when a card matches, answer from it; search only if the card lacks the detail" to the playbook skill instructions, then re-measure.
3. The Studio build comparison (template vs full plan) was not measured in this run.

## Follow-up: "answer from the card" rule (bench only, not shipped)

The playbook skill's rule was changed on the bench to "get the card in one call, answer from it, search again only if a detail is missing". Rerun of A, 10 turns: $0.0608 (−11% vs A, −21% vs B), 312k input, 55 rounds, all succeeded.

The model still searches twice after loading the card, because it loads the card as a skill file and then searches as well. Most input per turn (about 25k of 34k) is the fixed agent prompt and tool list, not knowledge. Bigger savings need that base prompt cut, or knowledge search returning the card directly so the extra load_skill round goes away.

## Studio: template params vs full plan (real model)

The same model (`gpt-5.4-mini`, JSON mode) got 4 page requests, 2 runs each. The requests were an Item list, a Customer dashboard, a ToDo kanban and a Note entry form. Each prompt included the DocType's field list. Every output went through the real validator on pbk.

- **Template:** the model writes the small archetype params, then `build_plan` compiles the plan in code.
- **Full:** the model writes the whole typed v2 plan, given one complete example plan.

| | Template params | Full plan |
|---|---|---|
| Valid on first try | **7 / 8** | 2 / 8 |
| Output tokens per page | 35 to 56 (avg 46) | 181 to 207 (avg 191) |
| Input tokens per page | 194 to 484 | 328 to 618 |
| Latency | 1.0 to 1.6 s | 1.9 to 2.3 s |

- **Full-plan failures:**
  - wrong pattern names (`kanban_board`);
  - ids that break the naming rule;
  - unsupported filter operators (`is`) and `None` filter values.

  Each one costs at least another round trip.
- **The one template failure:** it named a ToDo status field that doesn't exist. The error lists the valid fields, so one retry fixes it.
- **What this means:** templates use about 4x fewer output tokens per page, are far more often right on the first try, and are deterministic once the params are valid. Full plans should stay the fallback for layouts no archetype covers.

## Wider run: 10 questions, two models

Five more questions were added: default warehouse, a 5% VAT sales tax template, a custom field on Customer, an Item Price, and a fiscal year. Each agent got all 10 questions once on each model.

Answers were graded automatically. An answer counts as correct only if it contains the right key route or fieldname, for example `/app/fiscal-year`, `currency_precision` or `applicable_for`.

| Agent / model | Correct | Cost (10 turns) | Model rounds | Tool calls |
|---|---|---|---|---|
| Playbook, gpt-5.4-mini | **10/10** | $0.0686 | 57 | 48 |
| Raw docs, gpt-5.4-mini | 2/10 | $0.0842 | 41 | 49 |
| Playbook, gpt-5.4-nano | 5/10 | $0.0082 | 14 | 4 |
| Raw docs, gpt-5.4-nano | 3/10 | $0.0141 | 25 | 15 |

- **Mini:** the playbook is right every time and 19% cheaper. The raw-docs agent mostly answers with menu paths, not routes, so it misses the exact route even when its steps are roughly right.
- **Nano:** it mostly skips the tools (4 tool calls in 10 turns with the playbook) and answers from memory, so the playbook can't help much. The playbook is still cheaper and more accurate than raw docs. Nano needs a stronger "load the card first" nudge, or a forced first knowledge call, before it is usable.
- **Caveat:** this is keyword grading, which favours the route-first format the playbook teaches. A spot check of run 1 by hand agreed with it (see above).

### Wider Studio run: 6 page types, 3 models

Two more page types were added: a ToDo calendar (schedule) and a Supplier browse with a detail panel. There were 6 page types with 2 runs each, so 12 attempts per cell.

| Model | Template valid | Template output tok | Full plan valid | Full plan output tok |
|---|---|---|---|---|
| gpt-5.5 | **12/12** | 112 | 2/12 | 591 |
| gpt-5.4-mini | **10/12** | 46 | 2/12 | 208 |
| gpt-5.4-nano | 3/12 | 76 | 0/12 | 441 |

On every model, template params beat a full plan on validity, by 5x or more, and on output tokens, by 4x to 6x. Full plans rarely pass the validator first time, even on the largest model. Nano is too weak for either path, so Studio authoring should use mini or larger.
