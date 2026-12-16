---
card_id: selling-settings
title: "Selling Settings"
aliases: ["sales settings", "customer naming", "require sales order", "default price list", "editable price list rate"]
route: /app/selling-settings
doctypes: [Selling Settings]
required_role: Sales Manager / System Manager
---
Card: selling-settings (selling settings)
## When
User wants to change defaults and rules for the selling cycle.

## Steps
1. Open `Selling Settings`.
2. Defaults: `customer_group`, `territory`, `selling_price_list`.
3. Naming: `cust_master_name` (`Customer Name`, `Naming Series`, `Auto Name`).
4. Flow control: `so_required`, `dn_required`.
5. Pricing: `editable_price_list_rate`, `maintain_same_sales_rate`, `maintain_same_rate_action`, `allow_negative_rates_for_items`, `validate_selling_price`.

## Agent can apply
Update named fields with write permission after confirmation (site-wide).

## Verify
Create a draft Customer / Sales Order to confirm the new default or rule.

## Pitfalls
- `so_required` blocks invoices without a Sales Order.
- `cust_master_name` change affects only new customers.
- Naming series for sales docs is in naming-series.
