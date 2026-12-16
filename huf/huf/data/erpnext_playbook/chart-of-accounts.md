---
card_id: chart-of-accounts
title: "Chart of Accounts"
aliases: ["add account", "account tree", "ledger account", "group account", "account type"]
route: /app/account
doctypes: [Account]
required_role: Accounts Manager
---
Card: chart-of-accounts (chart of accounts)
## When
User wants to add or restructure ledger accounts, or an account type is missing for a default.

## Steps
1. Use the tree view at `/app/account/view/tree`, or New in the list.
2. Set `account_name`, optional `account_number`, `company`, `parent_account`.
3. Set `is_group` for a folder; leave off for a ledger.
4. On ledgers set `account_type` where needed (Bank, Cash, Receivable, Payable, Tax, Stock, Round Off, Cost of Goods Sold).
5. `root_type` and `report_type` inherit from the parent; set `account_currency` only for foreign-currency accounts.

## Agent can apply
Create/update `Account` with write permission. Confirm before disabling (`disabled`) or `freeze_account`. Renaming/merging accounts is UI-only (it rewrites ledger entries).

## Verify
The account shows under the intended parent in the tree; `account_type` matches its role (a Tax account for tax templates).

## Pitfalls
- Cannot post to a group account (`is_group`).
- Wrong `parent_account` changes balance sheet vs P&L placement.
- Accounts with ledger entries cannot be converted to a group.
