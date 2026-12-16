---
card_id: mode-of-payment
title: "Mode of Payment"
aliases: ["payment method", "cash bank account", "default payment account", "cheque", "card payment"]
route: /app/mode-of-payment
doctypes: [Mode of Payment, Mode of Payment Account]
required_role: Accounts Manager
---
Card: mode-of-payment (mode of payment)
## When
User wants payment methods (cash, bank transfer) with the right default ledger account.

## Steps
1. Open `Mode of Payment`, New.
2. Set `mode_of_payment`, `type` (`Cash`, `Bank`, `General`, `Phone`), `enabled`.
3. Add `accounts` rows: `company`, `default_account` (Bank/Cash account).

## Agent can apply
Create `Mode of Payment` with write permission. Confirm the account mapping.

## Verify
Create a draft Payment Entry: choosing the mode fills the paid-to/from account.

## Pitfalls
- No account row for a company means the user must pick the account manually.
- `default_account` must belong to that company.
- Use `enabled` off instead of deleting.
