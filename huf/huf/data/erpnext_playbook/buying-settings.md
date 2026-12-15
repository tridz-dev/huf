---
card_id: buying-settings
title: "Buying Settings"
aliases: ["purchase settings", "supplier naming", "require purchase order", "default buying price list", "purchase receipt required"]
route: /app/buying-settings
doctypes: [Buying Settings]
required_role: Purchase Manager / System Manager
---
Card: buying-settings (buying settings)
## When
User wants to change defaults and rules for the purchasing cycle.

## Steps
1. Open `Buying Settings`.
2. Defaults: `supplier_group`, `buying_price_list`.
3. Naming: `supp_master_name` (`Supplier Name`, `Naming Series`, `Auto Name`).
4. Flow control: `po_required`, `pr_required`.
5. Rates: `maintain_same_rate`, `maintain_same_rate_action`, `allow_negative_rates_for_items`.
6. Receipts: `auto_create_purchase_receipt`, `over_order_allowance`.

## Agent can apply
Update named fields with write permission after confirmation (site-wide).

## Verify
Create a draft Supplier / Purchase Order to confirm the new default or rule.

## Pitfalls
- `po_required` and `pr_required` block downstream documents without a source.
- `supp_master_name` change affects only new suppliers.
- Subcontracting toggles live here only partly: check the form.
