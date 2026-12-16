---
card_id: naming-series
title: "Naming Series"
aliases: ["invoice numbering", "document prefix", "document numbering", "series counter", "change series", "reset numbering"]
route: /app/document-naming-settings
doctypes: [Document Naming Settings]
required_role: System Manager
---
Card: naming-series (naming series)
## When
User wants a different prefix, a new series, a required series choice, or to reset/continue a counter.

## Steps
1. Open `Document Naming Settings`.
2. Set `transaction_type` to the DocType; current options appear in `naming_series_options`.
3. Edit `naming_series_options`: one series per line, first is default (e.g. `INV-.YYYY.-.####`). Click `update`.
4. To force a choice, tick `user_must_always_select`.
5. To change the counter: enter `prefix`, then `current_value`, click `update_series_start`.
6. Use `try_naming_series` and `series_preview` to test a pattern.

## Agent can apply
Setting the field values is UI-driven (buttons run the update). The agent can give exact values to enter. Confirm with the user before any counter reset.

## Verify
Create a new draft of that DocType; `naming_series` offers the new prefix and the preview number is as expected.

## Pitfalls
- Lowering `current_value` below existing numbers causes duplicate-name errors.
- Series are per DocType; amended docs follow `default_amend_naming`.
- Reload the desk after changes so new options show.
- Some masters (Customer, Supplier, Item) are named by setting in Selling/Buying/Stock Settings first.
