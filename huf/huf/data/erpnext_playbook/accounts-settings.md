---
card_id: accounts-settings
title: "Accounts Settings"
aliases: ["accounting settings", "credit controller", "unlink payment", "frozen accounts", "accounting defaults"]
route: /app/accounts-settings
doctypes: [Accounts Settings]
required_role: Accounts Manager / System Manager
---
Card: accounts-settings (accounts settings)
## When
User wants to change site-wide accounting behavior.

## Steps
1. Open `Accounts Settings`.
2. Common fields: `check_supplier_invoice_uniqueness`, `make_payment_via_journal_entry`, `unlink_payment_on_cancellation_of_invoice`, `add_taxes_from_item_tax_template`, `automatically_fetch_payment_terms`, `show_payment_schedule_in_print`.
3. Control: `credit_controller` (Role), `role_allowed_to_over_bill`, `over_billing_allowance`.
4. Features: `enable_discounts_and_margin`, `enable_accounting_dimensions`, `enable_common_party_accounting`.

## Agent can apply
Update individual fields with write permission after naming the field and effect to the user. Never toggle several at once without confirmation.

## Verify
Reopen the page; create a draft doc that exercises the changed behavior.

## Pitfalls
- Settings are site-wide and affect posting logic.
- `enable_immutable_ledger` and similar integrity flags are hard to reverse: UI only.
- Some toggles hide or show fields on other forms (reload the desk).
