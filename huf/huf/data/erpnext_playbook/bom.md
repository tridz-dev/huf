---
card_id: bom
title: "Bill of Materials"
aliases: ["bom", "recipe", "product structure", "raw materials", "manufacturing formula"]
route: /app/bom
doctypes: [BOM, BOM Item, BOM Operation]
required_role: Manufacturing Manager
---
Card: bom (bom)
## When
User wants to define what raw materials (and operations) make a finished item.

## Steps
1. Open `BOM`, New. Set `item`, `quantity`, `uom`, `company`, `currency`.
2. Add `items` rows: `item_code`, `qty`, `uom`, `source_warehouse`, `rate`.
3. Choose `rm_cost_as_per` (`Valuation Rate`, `Last Purchase Rate`, `Price List`).
4. For routing: tick `with_operations` and add `operations` rows (`operation`, `workstation`, `time_in_mins`).
5. Tick `is_active` and `is_default`; submit.

## Agent can apply
Create the draft `BOM` with write permission. SUBMIT after explicit confirmation; cancel/amend needs confirmation. Update Cost is UI-only.

## Verify
Open the submitted BOM: total cost computed; item `default_bom` points to it.

## Pitfalls
- Submitted BOMs are immutable: amend or create a new one.
- Operations need `enable_operations_and_job_cards` context (see manufacturing-settings).
- Circular BOMs are rejected.
