---
card_id: payment-terms
title: "Payment Terms"
aliases: ["credit days", "net 30", "payment schedule", "due date", "installments", "early payment discount"]
route: /app/payment-terms-template
doctypes: [Payment Term, Payment Terms Template]
required_role: Accounts Manager
---
Card: payment-terms (payment terms)
## When
User wants invoices to get due dates or split payments (net 30, 50 percent advance).

## Steps
1. Optional: create `Payment Term` (`payment_term_name`, `invoice_portion`, `due_date_based_on`, `credit_days`).
2. Create `Payment Terms Template` (`template_name`) with `terms` rows: `payment_term`, `invoice_portion`, `due_date_based_on`, `credit_days`, optional `discount_type`, `discount`, `discount_validity`.
3. `invoice_portion` across rows must total 100.
4. Attach to Customer/Supplier or the Company `payment_terms` default.

## Agent can apply
Create terms and templates with write permission after confirming percentages and days.

## Verify
Create a draft Sales Invoice for a party using it: Payment Schedule rows split correctly with due dates.

## Pitfalls
- Portions not totaling 100 block saving.
- `allocate_payment_based_on_payment_terms` changes payment-entry allocation.
- Needs `automatically_fetch_payment_terms` in Accounts Settings for auto-pull.
