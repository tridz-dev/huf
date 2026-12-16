---
card_id: opening-balances
title: "Opening Balances"
aliases: ["opening entry", "migrate balances", "outstanding invoices", "trial balance opening", "go live balances"]
route: /app/journal-entry
doctypes: [Journal Entry, Opening Invoice Creation Tool, Account]
required_role: Accounts Manager
---
Card: opening-balances (opening balances)
## When
User is going live and needs to load account balances and outstanding invoices.

## Steps
1. Customers/suppliers: open `Opening Invoice Creation Tool`; set `company`, `invoice_type`, add `invoices` rows (`party_type`, `party`, `outstanding_amount`, `posting_date`, `due_date`, `temporary_opening_account`); run.
2. Other balances: `Journal Entry` with `voucher_type` = `Opening Entry`, `is_opening` = `Yes`, `posting_date` the day before go-live.
3. `accounts` rows: `account`, `debit_in_account_currency`, `credit_in_account_currency` (party rows need `party_type`, `party`).
4. Debits must equal credits (`difference` = 0); offset in a Temporary Opening account.
5. Stock balances: see opening-stock.

## Agent can apply
Create the draft Journal Entry with write permission. SUBMIT only after the user confirms totals. UI only: bulk invoice creation tool run.

## Verify
Trial Balance at the opening date shows expected balances; Temporary Opening nets to zero.

## Pitfalls
- Never post stock or receivable accounts without matching entries or ledgers diverge.
- Period must be inside an open Fiscal Year.
- Cancelling after later transactions needs care.
