---
card_id: pricing-rules-and-discounts
title: "Pricing Rules and Discounts"
aliases: ["discount rule", "automatic discount", "buy one get one", "margin", "promotional price", "customer discount"]
route: /app/pricing-rule
doctypes: [Pricing Rule, Accounts Settings]
required_role: Sales Master Manager / Accounts Manager
---
Card: pricing-rules-and-discounts (pricing rules and discounts)
## When
User wants an automatic discount, margin or free-item rule on items, groups or customers.

## Steps
1. Enable `enable_discounts_and_margin` in Accounts Settings if needed.
2. Open `Pricing Rule`, New: `title`, `apply_on` (`Item Code`, `Item Group`, `Brand`, `Transaction`), `price_or_product_discount` (`Price` or `Product`).
3. Tick `selling` and/or `buying`; narrow by `applicable_for` and the matching link (`customer`, `customer_group`, `territory`).
4. For price rules set `rate_or_discount` plus `discount_percentage`, `discount_amount` or `rate`; or `margin_type` and `margin_rate_or_amount`.
5. Set `min_qty`/`max_qty`, `valid_from`/`valid_upto`, `priority`, `company`, `currency`.

## Agent can apply
Create `Pricing Rule` with write permission after confirming scope and percentage. Never apply broad rules (no customer or item filter) without explicit confirmation.

## Verify
Create a draft Sales Order for a matching customer and item; the discount or rate is applied automatically.

## Pitfalls
- Conflicting rules are resolved by `priority`; set it deliberately.
- Quantity and date filters silently skip the rule when unmet.
- Use `disable` rather than deleting.
