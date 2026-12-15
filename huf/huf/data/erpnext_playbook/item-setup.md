---
card_id: item-setup
title: "Item Setup"
aliases: ["create item", "add product", "item master", "stock item", "item group", "item code"]
route: /app/item
doctypes: [Item, Item Group, Item Default]
required_role: Item Manager / Stock Manager
---
Card: item-setup (item setup)
## When
User wants to create or edit a sellable, purchasable or stocked product or service.

## Steps
1. Open `Item`, New.
2. Set `item_code`, `item_name`, `item_group`, `stock_uom`.
3. Tick `is_stock_item` for tracked goods; `is_sales_item`, `is_purchase_item` as applicable.
4. Set `valuation_method`, `has_batch_no`, `has_serial_no` before the first stock entry.
5. Add `item_defaults` rows (`company`, `default_warehouse`, `income_account`, `expense_account`).
6. For manufacturing set `include_item_in_manufacturing`, `default_bom`.

## Agent can apply
Create/update `Item` with write permission. Confirm before changing `stock_uom`, `has_serial_no`, `has_batch_no` or `is_stock_item` on an item with stock. Item Group tree edits are fine to apply.

## Verify
Open the Item; the Stock tab shows the right UOM and defaults, and it is selectable on a draft Sales Order.

## Pitfalls
- `stock_uom` cannot change after stock transactions.
- Naming depends on `item_naming_by` in Stock Settings.
- `opening_stock` on a new item posts a Stock Reconciliation: prefer opening-stock card.
