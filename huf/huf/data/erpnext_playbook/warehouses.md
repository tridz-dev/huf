---
card_id: warehouses
title: "Warehouses"
aliases: ["add warehouse", "storage location", "stock location", "warehouse tree", "transit warehouse", "rejected warehouse"]
route: /app/warehouse
doctypes: [Warehouse, Warehouse Type]
required_role: Stock Manager
---
Card: warehouses (warehouses)
## When
User wants to create a stock location or organise warehouses.

## Steps
1. Open `Warehouse`, New.
2. Set `warehouse_name`, `company`, optional `parent_warehouse`.
3. Tick `is_group` for a folder (cannot hold stock).
4. Set `warehouse_type`, `is_rejected_warehouse`, `default_in_transit_warehouse` if used.
5. With perpetual inventory, set `account` for a warehouse-specific stock account (else the company default applies).

## Agent can apply
Create/update `Warehouse` with write permission. Confirm before `disabled` on a warehouse holding stock.

## Verify
The warehouse shows in the tree under the company and is selectable in a draft Stock Entry.

## Pitfalls
- Group warehouses cannot receive stock.
- `company` cannot change once stock exists.
- Set the company `default_warehouse` and Item defaults to avoid blank warehouses.
