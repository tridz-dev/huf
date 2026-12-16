---
card_id: uom-and-conversion
title: "UOM and Conversion"
aliases: ["unit of measure", "uom conversion", "pack size", "box to piece", "purchase unit", "sales unit"]
route: /app/uom
doctypes: [UOM, Item, UOM Conversion Detail]
required_role: Item Manager / System Manager
---
Card: uom-and-conversion (uom and conversion)
## When
User wants a new unit, or an item sold or bought in a different unit than it is stocked.

## Steps
1. Create `UOM`: `uom_name`, `must_be_whole_number` as needed, `enabled`.
2. Open the `Item`; add rows to `uoms` (`UOM Conversion Detail`): `uom`, `conversion_factor` (stock units per this UOM).
3. Set `purchase_uom`, `sales_uom` if different from `stock_uom`.

## Agent can apply
Create `UOM` and update `Item.uoms` with write permission. Confirm the factor with the user; changing `stock_uom` is not allowed with stock.

## Verify
On a draft Sales Order, pick the alternate UOM; the stock qty shows qty x factor.

## Pitfalls
- Factor direction is a common error: 1 Box = 12 Nos means factor 12 on the Box row.
- `must_be_whole_number` blocks fractional quantities.
- `stock_uom` row always has factor 1.
