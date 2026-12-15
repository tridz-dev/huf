---
card_id: opening-stock
title: "Opening Stock"
aliases: ["initial stock", "starting inventory", "stock balance upload", "opening quantity", "stock reconciliation"]
route: /app/stock-reconciliation
doctypes: [Stock Reconciliation, Company]
required_role: Stock Manager
---
Card: opening-stock (opening stock)
## When
User is going live and needs to load existing stock quantities and values.

## Steps
1. Set the company `stock_adjustment_account`; use a Temporary Opening or expense account as `expense_account`.
2. Open `Stock Reconciliation`, New.
3. Set `purpose` = `Opening Stock`, `company`, `posting_date`, `posting_time`, `set_posting_time`.
4. Add `items` rows: `item_code`, `warehouse`, `qty`, `valuation_rate` (or import via Data Import).
5. Review `difference_amount`, then submit.

## Agent can apply
Create the draft `Stock Reconciliation` with write permission. SUBMIT only after explicit user confirmation (posts stock and GL). Cancelling needs confirmation too.

## Verify
Open Stock Ledger / Stock Balance for the item and warehouse: qty and value match the sheet.

## Pitfalls
- Backdated opening needs `set_posting_time` and a date before first transaction.
- `valuation_rate` is required for items with no prior stock.
- Serial/batch items need bundles per row.
