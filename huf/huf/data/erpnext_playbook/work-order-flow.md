---
card_id: work-order-flow
title: "Work Order Flow"
aliases: ["production order", "make finished goods", "start production", "manufacture", "transfer raw materials"]
route: /app/work-order
doctypes: [Work Order, Stock Entry, Job Card]
required_role: Manufacturing User / Manufacturing Manager
---
Card: work-order-flow (work order flow)
## When
User wants to produce finished goods from a BOM and move stock accordingly.

## Steps
1. Open `Work Order`: `production_item`, `bom_no`, `qty`, `company`.
2. Set `wip_warehouse`, `fg_warehouse`, optional `source_warehouse`, `planned_start_date`. Save, then submit.
3. Transfer materials: Stock Entry with `purpose` `Material Transfer for Manufacture` and `work_order` set (or `skip_transfer` on the order).
4. Finish: Stock Entry `purpose` `Manufacture`, `fg_completed_qty`, linked `work_order`.
5. With operations, work via Job Cards.

## Agent can apply
Create the draft `Work Order` with write permission. SUBMIT, Stock Entries (they move stock/GL), stopping or cancelling all need explicit user confirmation.

## Verify
Work Order status moves to `Completed`; `produced_qty` equals `qty`; finished goods show in `fg_warehouse`.

## Pitfalls
- Submitting a work order with insufficient raw material is allowed; the transfer will fail.
- `from_wip_warehouse` changes where components are consumed.
- Cancel entries in reverse order.
