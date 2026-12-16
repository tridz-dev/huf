---
card_id: stock-settings-and-valuation
title: "Stock Settings and Valuation"
aliases: ["valuation method", "fifo", "moving average", "negative stock", "stock frozen", "perpetual inventory", "item naming"]
route: /app/stock-settings
doctypes: [Stock Settings, Company]
required_role: Stock Manager / System Manager
---
Card: stock-settings-and-valuation (stock settings and valuation)
## When
User wants to choose valuation method, allow negative stock, freeze stock, or set stock defaults.

## Steps
1. Open `Stock Settings`.
2. Set `valuation_method` (`FIFO`, `Moving Average`, `LIFO`, `Standard Cost`), `stock_uom`, `item_group` defaults.
3. Set `item_naming_by` (`Item Code` or `Naming Series`).
4. `allow_negative_stock` only if the business needs it.
5. `stock_frozen_upto` / `stock_frozen_upto_days` to lock old periods; `stock_auth_role` can edit frozen entries.
6. Perpetual inventory: `enable_perpetual_inventory` and stock accounts on the `Company`.

## Agent can apply
Update `Stock Settings` fields with write permission after confirmation (site-wide effect). Changing valuation method on live stock is a multi-step reposting job: UI only.

## Verify
Post a test Stock Entry in draft and check the Stock Ledger/GL preview; the valuation behavior matches.

## Pitfalls
- Switching valuation method after transactions needs Repost Item Valuation.
- Negative stock breaks valuation accuracy.
- `allow_negative_stock` is also settable per item.
