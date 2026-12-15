---
card_id: fiscal-year
title: "Fiscal Year"
aliases: ["financial year", "accounting year", "year start date", "create fiscal year"]
route: /app/fiscal-year
doctypes: [Fiscal Year]
required_role: Accounts Manager
---
Card: fiscal-year (fiscal year)
## When
Posting fails with 'date not in any Fiscal Year', or a new accounting year must be opened.

## Steps
1. Open `Fiscal Year`, New.
2. Set `year` (name, e.g. 2026-2027), `year_start_date`, `year_end_date` (a 12-month span unless `is_short_year`).
3. Save. Use `disabled` to retire an old year.

## Agent can apply
Create `Fiscal Year` with the three required fields when the user has permission. Confirm dates with the user before creating. Closing books (Period Closing Voucher) is UI-only.

## Verify
Create a draft transaction with a `posting_date` in the new range; no fiscal-year error.

## Pitfalls
- Years must not overlap.
- `year_end_date` must be one year after start unless `is_short_year` is checked.
- `year` is the document name; it cannot be renamed casually.
