---
card_id: taxes-and-tax-templates
title: "Taxes and Tax Templates"
aliases: ["sales tax", "vat", "gst", "tax template", "tax rule", "item tax"]
route: /app/sales-taxes-and-charges-template
doctypes: [Sales Taxes and Charges Template, Purchase Taxes and Charges Template, Item Tax Template, Tax Rule, Account]
required_role: Accounts Manager
---
Card: taxes-and-tax-templates (taxes and tax templates)
## When
User wants taxes added automatically on sales or purchase documents.

## Steps
1. Create a `Tax` type ledger in the chart (`account_type` = `Tax`) (see chart-of-accounts).
2. Create `Sales Taxes and Charges Template` (`title`, `company`, `is_default`); rows in `taxes`: `charge_type` (`On Net Total`, `Actual`, ...), `account_head`, `rate`, `description`.
3. Repeat for purchases at `/app/purchase-taxes-and-charges-template`.
4. Per-item rates: `Item Tax Template` (`title`, `company`, `taxes` rows `tax_type`, `tax_rate`) linked in Item `taxes`.
5. Auto-select by party/region: `Tax Rule` (`tax_type`, `sales_tax_template`, `priority`).

## Agent can apply
Create templates, Tax Rules and Item Tax Templates with write permission after confirming rates. Rates affect all new documents: confirm.

## Verify
Create a draft Sales Invoice; the template taxes load and totals match a manual calculation.

## Pitfalls
- `included_in_print_rate` changes how rates are shown, not stored.
- Tax Rules without `priority` can conflict.
- Row references (`On Previous Row Total`) need `row_id`.
