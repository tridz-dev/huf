---
card_id: currency-and-float-precision
title: "Currency and Float Precision"
aliases: ["decimal places", "rounding", "number format", "precision", "rounding method"]
route: /app/system-settings
doctypes: [System Settings, Currency, Customize Form]
required_role: System Manager
---
Card: currency-and-float-precision (currency and float precision)
## When
Amounts, rates or quantities show or round to the wrong number of decimals.

## Steps
1. Open `System Settings`.
2. Set `float_precision` (quantities, factors) and `currency_precision` (amounts).
3. Set `rounding_method` (`Banker's Rounding`, `Banker's Rounding (legacy)`, `Commercial Rounding`) and `number_format`.
4. For one field only, use Customize Form (`/app/customize-form`): pick `doc_type`, edit that field's Precision.

## Agent can apply
Update `System Settings` fields with write permission after the user confirms (site-wide effect). Per-field precision: create/update via Customize Form/Property Setter only if the user asks.

## Verify
Reload the browser, open a draft transaction; verify rate, amount and totals decimals; check a posted GL entry for the stored value.

## Pitfalls
- Setting precision does not rewrite existing stored values.
- Change `rounding_method` only before go-live; it alters totals.
- Currency fields also follow the `Currency` doc `number_format` when `use_number_format_from_currency` is on.
